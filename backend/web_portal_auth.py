"""BT Projects work-account sign-in and server-side sessions."""

import hashlib
import json
import os
import re
import secrets
import time
from functools import lru_cache
from uuid import UUID
from urllib.parse import parse_qsl

import msal
import requests
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.concurrency import run_in_threadpool

from backend.security import decrypt_text, encrypt_text
from backend.web_portal_storage import connection, first, write

router = APIRouter()
DOMAIN = "btprojects.co.in"
TENANT = "765be47a-e6c4-4831-bad8-00fb245ce971"
AUTHORITY = f"https://login.microsoftonline.com/{TENANT}"
DEFAULT_ORIGIN = "https://attendance-tracker-v4sa.onrender.com"
SESSION_COOKIE = "__Secure-bt_portal_session"
FLOW_COOKIE = "__Secure-bt_portal_browser"
FLOW_TTL = 600
SESSION_TTL = 28800
SCOPES = ["https://graph.microsoft.com/User.Read"]
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{40,64}")


def company_email(value):
    if not isinstance(value, str):
        return ""
    value = value.strip().lower()
    if len(value) <= 254 and re.fullmatch(r"[a-z0-9][a-z0-9._+\-]*@" + re.escape(DOMAIN), value):
        return value
    return ""


def origin():
    return os.environ.get("PORTAL_ORIGIN", DEFAULT_ORIGIN).strip().rstrip("/")


def configured():
    client_id = os.environ.get("PORTAL_ENTRA_CLIENT_ID", "").strip()
    try:
        UUID(client_id)
    except ValueError:
        return False
    return bool(os.environ.get("PORTAL_ENTRA_CLIENT_SECRET", "").strip())


def hr_email():
    return company_email(os.environ.get("PORTAL_HR_EMAIL", "intern@btprojects.co.in"))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@lru_cache(maxsize=1)
def microsoft_app(client_id, client_secret):
    return msal.ConfidentialClientApplication(
        client_id, authority=AUTHORITY, client_credential=client_secret, timeout=8,
        exclude_scopes=["offline_access"],
    )


def app():
    return microsoft_app(
        os.environ["PORTAL_ENTRA_CLIENT_ID"].strip(),
        os.environ["PORTAL_ENTRA_CLIENT_SECRET"].strip(),
    )


def verified_profile(result):
    claims = result.get("id_token_claims", {})
    if (
        claims.get("tid") != TENANT
        or claims.get("iss") != AUTHORITY + "/v2.0"
        or claims.get("aud") != os.environ["PORTAL_ENTRA_CLIENT_ID"].strip()
        or not result.get("access_token")
    ):
        return None
    try:
        directory_id = str(UUID(claims.get("oid", "")))
    except (TypeError, ValueError, AttributeError):
        return None

    response = requests.get(
        "https://graph.microsoft.com/v1.0/me",
        params={"$select": "id,mail,userType"},
        headers={"Authorization": "Bearer " + result["access_token"]},
        timeout=8,
        allow_redirects=False,
    )
    if response.status_code != 200:
        return None
    me = response.json()
    email = company_email(me.get("mail"))
    if me.get("id") == directory_id and me.get("userType") == "Member" and email:
        return directory_id, email
    return None


def set_cookie(response, name, value, ttl, samesite="lax"):
    response.set_cookie(name, value, max_age=ttl, path="/portal", secure=True, httponly=True, samesite=samesite)


def current_identity(request):
    token = request.cookies.get(SESSION_COOKIE, "")
    if not configured() or not TOKEN_PATTERN.fullmatch(token):
        return None
    identity = first(
        "SELECT directory_id,email FROM portal_sessions WHERE session_hash=? AND expires>?",
        digest(token), int(time.time()),
    )
    return identity if identity and company_email(identity["email"]) else None


def revoke_session(request):
    token = request.cookies.get(SESSION_COOKIE, "")
    if TOKEN_PATTERN.fullmatch(token):
        write("DELETE FROM portal_sessions WHERE session_hash=?", digest(token))


def clear_session(request, response):
    revoke_session(request)
    response.delete_cookie(SESSION_COOKIE, path="/portal", secure=True, httponly=True, samesite="lax")


@router.get("/login", include_in_schema=False)
def login(request: Request):
    if not configured():
        return RedirectResponse("/portal/?signin=setup")
    browser = request.cookies.get(FLOW_COOKIE, "")
    if not TOKEN_PATTERN.fullmatch(browser):
        browser = secrets.token_urlsafe(32)
    try:
        flow = app().initiate_auth_code_flow(
            SCOPES, redirect_uri=origin() + "/portal/auth/callback",
            response_mode="form_post", prompt="select_account",
        )
        now = int(time.time())
        with connection() as conn:
            conn.execute("DELETE FROM portal_auth_flows WHERE expires<=?", (now,))
            conn.execute("DELETE FROM portal_sessions WHERE expires<=?", (now,))
            conn.execute(
                "INSERT INTO portal_auth_flows VALUES (?, ?, ?, ?)",
                (digest(browser), digest(flow["state"]), encrypt_text(json.dumps(flow)), now + FLOW_TTL),
            )
    except (ValueError, KeyError, requests.RequestException):
        return RedirectResponse("/portal/?signin=failed")
    response = RedirectResponse(flow["auth_uri"])
    set_cookie(response, FLOW_COOKIE, browser, FLOW_TTL, samesite="none")
    return response


@router.post("/auth/callback", include_in_schema=False)
async def callback(request: Request):
    if not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        return RedirectResponse("/portal/?signin=failed", status_code=303)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 12000:
            return RedirectResponse("/portal/?signin=failed", status_code=303)
        raw.extend(chunk)
    try:
        params = dict(parse_qsl(raw.decode(), max_num_fields=12))
    except (UnicodeError, ValueError):
        return RedirectResponse("/portal/?signin=failed", status_code=303)
    return await run_in_threadpool(complete_sign_in, request, params)


def complete_sign_in(request, params):
    browser = request.cookies.get(FLOW_COOKIE, "")
    state = params.get("state", "")
    if not configured() or not TOKEN_PATTERN.fullmatch(browser) or not 1 <= len(state) <= 256:
        return RedirectResponse("/portal/?signin=failed", status_code=303)
    stored = first(
        "DELETE FROM portal_auth_flows WHERE browser_hash=? AND state_hash=? AND expires>? RETURNING flow",
        digest(browser), digest(state), int(time.time()),
    )
    if not stored:
        return RedirectResponse("/portal/?signin=failed", status_code=303)
    try:
        flow = json.loads(decrypt_text(stored["flow"]))
        identity = verified_profile(app().acquire_token_by_auth_code_flow(flow, params))
    except (ValueError, requests.RequestException):
        return RedirectResponse("/portal/?signin=failed", status_code=303)
    if not identity:
        return RedirectResponse("/portal/?signin=company", status_code=303)
    directory_id, email = identity
    session = secrets.token_urlsafe(32)
    response = RedirectResponse("/portal/", status_code=303)
    revoke_session(request)
    write(
        "INSERT INTO portal_sessions VALUES (?, ?, ?, ?)",
        digest(session), directory_id, email, int(time.time()) + SESSION_TTL,
    )
    set_cookie(response, SESSION_COOKIE, session, SESSION_TTL)
    response.delete_cookie(FLOW_COOKIE, path="/portal", secure=True, httponly=True, samesite="none")
    return response
