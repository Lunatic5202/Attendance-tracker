"""Verify read-only requests issued by the BT Projects employee portal."""

import base64
import binascii
import os
import re
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Header, HTTPException, Request

LIVE_HOST = "attendance-tracker-v4sa.onrender.com"
LIVE_PUBLIC_KEY = "WUoPXVi3_h0Grq6WllG-pWxDiOaI36n9oUiXbTdLJT0"
SIGNATURE_WINDOW_SECONDS = 45


def require_portal_signature(
    request: Request,
    timestamp: str = Header("", alias="X-BT-Portal-Timestamp"),
    signature: str = Header("", alias="X-BT-Portal-Signature"),
) -> None:
    host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
    origin = os.getenv("ATTENDANCE_PORTAL_ORIGIN", "").strip() or (f"https://{host}" if host else "")
    verifier = os.getenv("ATTENDANCE_PORTAL_PUBLIC_KEY", "").strip()
    if host == LIVE_HOST and "ATTENDANCE_PORTAL_PUBLIC_KEY" not in os.environ:
        verifier = LIVE_PUBLIC_KEY
    if not origin or not verifier:
        raise HTTPException(503, "Employee portal integration is disabled.")

    denied = HTTPException(401, "A valid employee portal signature is required.")
    if (
        request.method != "GET"
        or request.url.query
        or not re.fullmatch(r"[0-9]{10}", timestamp)
        or abs(time.time() - int(timestamp)) > SIGNATURE_WINDOW_SECONDS
        or not re.fullmatch(r"[A-Za-z0-9_-]{86}", signature)
    ):
        raise denied

    message = f"bt-attendance-portal/v1\nGET\n{origin}\n{request.url.path}\n{timestamp}".encode()
    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(verifier + "="))
        public_key.verify(base64.urlsafe_b64decode(signature + "=="), message)
    except (InvalidSignature, ValueError, binascii.Error):
        raise denied from None
