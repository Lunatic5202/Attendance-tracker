"""Same-origin employee portal routes backed by the existing attendance store."""

import json
import re
import secrets
import time
from datetime import date
from pathlib import Path
from sqlite3 import IntegrityError
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from psycopg.errors import UniqueViolation

from backend import attendance
from backend.security import decrypt_text, encrypt_text
from backend.store import store
from backend.web_portal_auth import (
    clear_session, company_email, configured, current_identity, digest, hr_email, origin,
    router as auth_router,
)
from backend.web_portal_storage import audit_write, first, query, write

router = APIRouter(prefix="/portal", include_in_schema=False)
router.include_router(auth_router)
ASSETS = Path(__file__).with_name("portal_web")
STATUSES = ("To do", "In progress", "Done")
PRIORITIES = ("Low", "Normal", "High")
LINK_CATEGORIES = ("Forms", "Policies", "Projects", "Microsoft 365", "Other")
EMPLOYEE_ID = re.compile(r"[A-Za-z0-9_-]{1,60}")


def required(value, status, message):
    if not value:
        raise HTTPException(status, message)


def text(body, field, limit):
    value = body.get(field)
    return value.strip()[:limit] if isinstance(value, str) else ""


def tracker_profile(row):
    return {
        "employee_id": row["id"],
        "name": decrypt_text(row.get("name")) or "",
        "dept": decrypt_text(row.get("department")) or "",
        "category": attendance.normalise_category(row.get("category")),
    }


def own_details(profile, email):
    """What the tracker holds about the signed-in person. The phone number also works at the
    kiosk as a check-in fallback, so only its last digits are shown."""
    row = store.get_active_employee(profile["employee_id"]) or {}
    phone = re.sub(r"\D", "", decrypt_text(row.get("phone")) or "")
    return {**profile, "role": decrypt_text(row.get("role")) or "", "email": email, "phone_ending": phone[-4:]}


def people():
    """Company directory: work details only. Phone numbers and tracker email addresses are
    left out, and a work email appears only once its owner has signed in with it."""
    emails = {
        row["employee_id"]: row["email"]
        for row in query("SELECT employee_id,email FROM portal_accounts WHERE directory_id IS NOT NULL AND suspended=0")
    }
    entries = [
        {
            "name": decrypt_text(row.get("name")) or "",
            "dept": decrypt_text(row.get("department")) or "",
            "role": decrypt_text(row.get("role")) or "",
            "email": emails.get(row["id"], ""),
        }
        for row in store.employees() if row["is_active"]
    ]
    return sorted(entries, key=lambda item: item["name"].lower())


def announcements():
    records = query("""SELECT id,title,body,pinned,created_at FROM portal_announcements
        ORDER BY pinned DESC,created_at DESC,id LIMIT 50""")
    for item in records:
        item["title"] = decrypt_text(item["title"])
        item["body"] = decrypt_text(item["body"])
    return records


def links():
    records = query("SELECT id,title,category,url,quick FROM portal_links ORDER BY created_at DESC,id LIMIT 250")
    for item in records:
        item["title"] = decrypt_text(item["title"])
        item["url"] = decrypt_text(item["url"])
    return sorted(records, key=lambda item: (LINK_CATEGORIES.index(item["category"]), item["title"].lower()))


def safe_link(value):
    """Return an https address with a plain host name, or an empty string."""
    if not value or len(value) > 1000 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        return ""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        parts.port
    except ValueError:
        return ""
    return value if parts.scheme == "https" and "." in host and "@" not in parts.netloc else ""


SHARED_PAGES = {"announcements": announcements, "links": links, "people": people}


def tracker_history(employee_id):
    office = []
    for row in attendance.get_by_employee(employee_id):
        entry = {key: row.get(key) for key in ("date", "status", "check_in", "check_out", "hours",
                                              "missing_checkout", "provisional_hours", "credited_hours", "credit_basis")}
        entry["sessions"] = [
            {key: session.get(key) for key in ("check_in", "check_out", "hours")}
            for session in row["sessions"]
        ]
        office.append(entry)
    visits = [
        {key: row.get(key) for key in ("date", "visited_at", "source")}
        for row in attendance.get_visits_by_employee(employee_id)
    ]
    return {"office": office, "visits": visits}


@router.get("")
def portal_redirect():
    return RedirectResponse("/portal/", status_code=308)


@router.get("/")
def homepage():
    return FileResponse(ASSETS / "index.html")


@router.get("/app.js")
def app_script():
    return FileResponse(ASSETS / "app.js", media_type="text/javascript")


@router.get("/style.css")
def stylesheet():
    return FileResponse(ASSETS / "style.css", media_type="text/css")


@router.get("/status")
def status():
    first("SELECT employee_id FROM portal_accounts LIMIT 1")
    return {"status": "ok", "company_sign_in": "configured" if configured() else "awaiting_app_registration"}


def account_state(identity):
    account = first("SELECT * FROM portal_accounts WHERE directory_id=?", identity["directory_id"])
    if not account:
        return None, False
    row = store.get_active_employee(account["employee_id"])
    if account["suspended"] or account["email"] != identity["email"] or not row:
        return None, True
    return tracker_profile(row), False


def invite(identity, body):
    employee_id = text(body, "employee_id", 61)
    email = company_email(body.get("email"))
    required(EMPLOYEE_ID.fullmatch(employee_id) and email, 400, "Enter an employee ID and a @btprojects.co.in email.")
    required(store.get_active_employee(employee_id), 404, "Active employee ID not found.")
    other = first("SELECT employee_id FROM portal_accounts WHERE email=? AND employee_id<>?", email, employee_id)
    required(not other, 409, "That company email is already assigned to an employee.")
    code = secrets.token_hex(24)
    try:
        result = audit_write(
            identity, "invite_issued", employee_id,
            """INSERT INTO portal_accounts (employee_id,email,invite_hash,invite_expires)
                VALUES (?,?,?,?) ON CONFLICT(employee_id) DO UPDATE SET email=excluded.email,
                invite_hash=excluded.invite_hash,invite_expires=excluded.invite_expires
                WHERE portal_accounts.directory_id IS NULL AND portal_accounts.suspended=0""",
            employee_id, email, digest(code), int(time.time()) + 604800,
        )
    except (IntegrityError, UniqueViolation) as error:
        raise HTTPException(409, "That company email is already assigned to an employee.") from error
    required(result, 409, "This employee is already linked or their access is suspended.")
    return {"code": code}


def activate(identity, body):
    code = text(body, "code", 49).lower()
    required(re.fullmatch(r"[a-f0-9]{48}", code), 400, "Enter a valid invitation code.")
    key = digest(code)
    now = int(time.time())
    invite_row = first(
        """SELECT employee_id FROM portal_accounts
            WHERE invite_hash=? AND email=? AND invite_expires>? AND suspended=0 AND directory_id IS NULL""",
        key, identity["email"], now,
    )
    required(invite_row and store.get_active_employee(invite_row["employee_id"]),
             400, "The invitation has expired or belongs to a different account.")
    linked = write(
        """UPDATE portal_accounts SET directory_id=?,invite_hash=NULL,invite_expires=NULL
            WHERE employee_id=? AND invite_hash=? AND email=? AND invite_expires>?
            AND suspended=0 AND directory_id IS NULL
            AND NOT EXISTS (SELECT 1 FROM portal_accounts WHERE directory_id=?)""",
        identity["directory_id"], invite_row["employee_id"], key, identity["email"], now,
        identity["directory_id"],
    )
    required(linked, 409, "This invitation or account has already been linked.")
    return {"ok": True}


def tasks(employee_id=None):
    columns = "id,employee_id,title,description,due,priority,status"
    if employee_id:
        records = query(f"SELECT {columns} FROM portal_tasks WHERE employee_id=? ORDER BY due,created_at DESC LIMIT 250", employee_id)
    else:
        records = query(f"SELECT {columns} FROM portal_tasks ORDER BY due,created_at DESC LIMIT 250")
    for item in records:
        item["title"] = decrypt_text(item["title"])
        item["description"] = decrypt_text(item["description"])
    return records


def publish_slip(identity, employee_id, body, now):
    period = text(body, "period", 8)
    earnings, deductions = body.get("earnings"), body.get("deductions")
    required(
        re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", period)
        and type(earnings) is int and type(deductions) is int and 0 <= deductions <= earnings <= 10**11,
        400, "Check the pay period and amounts.",
    )
    payroll = encrypt_text(json.dumps({"earnings": earnings, "deductions": deductions, "notes": text(body, "notes", 2000)}))
    created = audit_write(
        identity, "slip_published", employee_id,
        """INSERT INTO portal_slips VALUES (?,?,?,?) ON CONFLICT(employee_id,period) DO NOTHING""",
        employee_id, period, payroll, now,
    )
    required(created, 409, "A salary slip already exists for that month.")
    return {"ok": True}


def shared_admin_api(identity, path, method, body):
    """HR publishes or removes what every member of staff can see."""
    kind, _, item_id = path.partition("/")
    now = int(time.time())
    if method == "DELETE" and item_id:
        table, action = (("portal_announcements", "notice_removed") if kind == "announcements"
                         else ("portal_links", "link_removed"))
        removed = audit_write(identity, action, "", f"DELETE FROM {table} WHERE id=?", item_id)
        required(removed, 404, "That item has already been removed.")
        return {"ok": True}
    required(method == "POST" and not item_id, 404, "Page not found.")
    title = text(body, "title", 120)
    if kind == "announcements":
        message = text(body, "body", 2000)
        required(title and message, 400, "Enter a title and a message.")
        audit_write(
            identity, "notice_posted", "", "INSERT INTO portal_announcements VALUES (?,?,?,?,?,?)",
            str(uuid4()), encrypt_text(title), encrypt_text(message), int(body.get("pinned") is True),
            identity["email"], now,
        )
        return {"ok": True}
    url = safe_link(text(body, "url", 1001))
    required(title and body.get("category") in LINK_CATEGORIES, 400, "Enter a name and choose a type.")
    required(url, 400, "Paste the full link. It must start with https://")
    audit_write(
        identity, "link_added", "", "INSERT INTO portal_links VALUES (?,?,?,?,?,?)",
        str(uuid4()), encrypt_text(title), body["category"], encrypt_text(url), int(body.get("quick") is True), now,
    )
    return {"ok": True}


def admin_api(identity, path, method, body):
    if (path, method) == ("audit", "GET"):
        return query("""SELECT actor_email,action,employee_id,occurred_at FROM portal_audit
            ORDER BY occurred_at DESC,id DESC LIMIT 50""")
    if (path, method) == ("employees", "GET"):
        roster = query("SELECT employee_id, directory_id IS NOT NULL AS linked, suspended FROM portal_accounts ORDER BY employee_id")
        latest = {row["employee_id"]: row["period"] for row in query(
            "SELECT employee_id,MAX(period) AS period FROM portal_slips GROUP BY employee_id")}
        for item in roster:
            row = store.get_employee(item["employee_id"])
            item["name"] = tracker_profile(row)["name"] if row else item["employee_id"]
            item["last_slip"] = latest.get(item["employee_id"], "")
        return roster
    if (path, method) == ("candidates", "GET"):
        joined = {row["employee_id"] for row in query(
            "SELECT employee_id FROM portal_accounts WHERE directory_id IS NOT NULL OR suspended<>0")}
        waiting = [tracker_profile(row) for row in store.employees() if row["is_active"] and row["id"] not in joined]
        return sorted(({key: item[key] for key in ("employee_id", "name")} for item in waiting),
                      key=lambda item: item["name"].lower())
    if path.split("/")[0] in ("announcements", "links"):
        return shared_admin_api(identity, path, method, body)
    if (path, method) == ("invite", "POST"):
        return invite(identity, body)
    if (path, method) == ("tasks", "GET"):
        entries = tasks()
        names = {}
        for item in entries:
            employee_id = item["employee_id"]
            if employee_id not in names:
                row = store.get_employee(employee_id)
                names[employee_id] = tracker_profile(row)["name"] if row else employee_id
            item["assignee"] = names[employee_id]
        return entries
    if (path, method) not in (("access", "PATCH"), ("tasks", "POST"), ("slips", "POST")):
        raise HTTPException(404, "Page not found.")
    employee_id = text(body, "employee_id", 61)
    required(EMPLOYEE_ID.fullmatch(employee_id), 400, "Choose an employee.")
    required(first("SELECT employee_id FROM portal_accounts WHERE employee_id=?", employee_id), 404, "Employee has not been added to the portal.")
    if path == "access":
        suspended = body.get("suspended")
        required(isinstance(suspended, bool), 400, "Choose an access status.")
        audit_write(
            identity, "access_suspended" if suspended else "access_restored", employee_id,
            "UPDATE portal_accounts SET suspended=?,invite_hash=NULL,invite_expires=NULL WHERE employee_id=?",
            int(suspended), employee_id,
        )
        return {"ok": True}
    now = int(time.time())
    if path == "slips":
        return publish_slip(identity, employee_id, body, now)
    title, due, priority = text(body, "title", 140), text(body, "due", 11), body.get("priority")
    try:
        valid_date = date.fromisoformat(due).isoformat() == due
    except ValueError:
        valid_date = False
    required(title and valid_date and priority in PRIORITIES, 400, "Enter a title, due date and priority.")
    write(
        """INSERT INTO portal_tasks (id,employee_id,title,description,due,priority,created_at)
            VALUES (?,?,?,?,?,?,?)""",
        str(uuid4()), employee_id, encrypt_text(title), encrypt_text(text(body, "description", 2000)),
        due, priority, now,
    )
    return {"ok": True}


def todo_api(path, method, body, directory_id):
    if (path, method) == ("todos", "GET"):
        entries = query("SELECT id,title,done FROM portal_todos WHERE directory_id=? ORDER BY done,created_at DESC LIMIT 250", directory_id)
        for item in entries:
            item["title"] = decrypt_text(item["title"])
        return entries
    if (path, method) == ("todos", "POST"):
        title = text(body, "title", 160)
        required(title, 400, "Enter a to-do.")
        write("INSERT INTO portal_todos (id,directory_id,title,created_at) VALUES (?,?,?,?)",
              str(uuid4()), directory_id, encrypt_text(title), int(time.time()))
        return {"ok": True}
    item_id = path.removeprefix("todos/")
    if method == "PATCH":
        required(isinstance(body.get("done"), bool), 400, "Choose a valid to-do status.")
        changed = write("UPDATE portal_todos SET done=? WHERE id=? AND directory_id=?", int(body["done"]), item_id, directory_id)
    elif method == "DELETE":
        changed = write("DELETE FROM portal_todos WHERE id=? AND directory_id=?", item_id, directory_id)
    else:
        raise HTTPException(404, "Page not found.")
    required(changed, 404, "To-do not found.")
    return {"ok": True}


def dispatch(request, path, body):
    method = request.method
    if (path, method) == ("logout", "POST"):
        response = JSONResponse({"ok": True})
        clear_session(request, response)
        return response
    required(configured(), 503, "Company sign-in is awaiting Microsoft setup.")
    identity = current_identity(request)
    required(identity, 401, "Sign in with your company email to continue.")
    admin = identity["email"] == hr_email()
    if path.startswith("admin/"):
        required(admin, 403, "HR access required.")
        return admin_api(identity, path.removeprefix("admin/"), method, body)
    profile, suspended = account_state(identity)
    if (path, method) == ("me", "GET"):
        return {"employee": profile, "suspended": suspended, "email": identity["email"], "admin": admin, "trackerConfigured": True}
    if (path, method) == ("activate", "POST"):
        required(not profile and not suspended, 409, "This account is already linked or suspended.")
        return activate(identity, body)
    required(profile or (admin and not suspended), 403, "Activate an active employee account first.")
    if path in SHARED_PAGES and method == "GET":
        return SHARED_PAGES[path]()
    required(profile, 403, "Activate an active employee account first.")
    employee_id = profile["employee_id"]
    if (path, method) == ("details", "GET"):
        return own_details(profile, identity["email"])
    if (path, method) == ("attendance", "GET"):
        return tracker_history(employee_id)
    if (path, method) == ("tasks", "GET"):
        return tasks(employee_id)
    if path.startswith("tasks/") and method == "PATCH":
        required(body.get("status") in STATUSES, 400, "Choose a valid task status.")
        changed = write("UPDATE portal_tasks SET status=? WHERE id=? AND employee_id=?", body["status"], path.removeprefix("tasks/"), employee_id)
        required(changed, 404, "Task not found.")
        return {"ok": True}
    if path == "todos" or path.startswith("todos/"):
        return todo_api(path, method, body, identity["directory_id"])
    if (path, method) == ("slips", "GET"):
        rows = query("SELECT period,payroll,published_at FROM portal_slips WHERE employee_id=? ORDER BY period DESC", employee_id)
        return [dict(period=row["period"], published_at=row["published_at"], **json.loads(decrypt_text(row["payroll"]))) for row in rows]
    raise HTTPException(404, "Page not found.")


@router.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "DELETE"])
async def api(request: Request, path: str):
    body = {}
    if request.method != "GET":
        required(request.headers.get("origin") == origin(), 403, "Request origin could not be verified.")
        if request.method != "DELETE":
            required(request.headers.get("content-type", "").split(";")[0].strip() == "application/json", 415, "Send JSON data.")
            raw = bytearray()
            async for chunk in request.stream():
                required(len(raw) + len(chunk) <= 12000, 413, "Request is too large.")
                raw.extend(chunk)
            try:
                body = json.loads(raw)
            except (ValueError, UnicodeError) as error:
                raise HTTPException(400, "Invalid request.") from error
            required(isinstance(body, dict), 400, "Invalid request.")
    return await run_in_threadpool(dispatch, request, path, body)
