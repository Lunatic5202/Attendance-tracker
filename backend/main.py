"""FastAPI application for the Face Attendance Tracker.

Run with:
    uvicorn backend.main:app --reload --port 8000
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

from dotenv import load_dotenv  # noqa: E402  (must run before backend imports)

load_dotenv(BASE_DIR / ".env")

import base64
import io

import numpy as np
from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

import logging

from backend import attendance, backup_sync, database as db, excel_sync, onedrive, scheduler, security
from backend import corrections, operations, phone_checkin, reports, seed_data, web_portal, web_portal_storage
from backend.attendance import AttendanceError
from backend.portal_auth import require_portal_signature
from backend.face_recognition import engine
from backend.limits import client_identity, login_limiter, phone_limiter, scan_limiter
from backend.store import store
from backend.security import (
    SESSION_COOKIE,
    admin_password_matches,
    create_session,
    decrypt_bytes,
    public_attendance,
    public_employee,
    public_snapshot,
    security_status,
    verify_session,
)

log = logging.getLogger("api")

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
DATA_DIR = BASE_DIR / "data"

_MAX_IMAGE_BYTES = 8_000_000

app = FastAPI(title="Face Attendance Tracker", version="0.1.0")
app.include_router(web_portal.router)

ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:8000").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _cache_headers(request: Request, call_next):
    """Never cache the SPA index.html (its hashed asset names change on every
    build, so a cached copy points at deleted bundles -> blank white page).
    Assets under /assets are content-hashed, so cache them forever."""
    response = await call_next(request)
    if request.url.path == "/portal" or request.url.path.startswith("/portal/"):
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        })
    elif request.url.path.startswith("/api/portal/"):
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif response.status_code == 200 and "text/html" in response.headers.get("content-type", ""):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.on_event("startup")
def _startup() -> None:
    store.init()
    web_portal_storage.init()
    seed_data.seed_employees(engine)
    scheduler.spawn()


# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------
class EmployeeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    department: str = "General"
    role: str = ""
    email: str = ""
    phone: str = Field(default="", max_length=32)
    category: str = "office"
    face_image: str | None = Field(None, max_length=4_000_000)  # base64 (data URL or raw)


class EmployeeUpdate(BaseModel):
    name: str | None = None
    department: str | None = None
    role: str | None = None
    email: str | None = None
    phone: str = Field(default="", max_length=32)
    category: str | None = None
    is_active: bool | None = None


class ScanRequest(BaseModel):
    image: str | None = Field(None, max_length=4_000_000)  # base64 frame from the browser camera
    images: list[str] | None = Field(None, max_length=6)  # short burst; voted server-side
    employee_id: str | None = None  # explicit id, only honoured by demo engine
    action: str | None = Field(None, pattern="^(check-in|check-out)$")
    expected_employee_id: str | None = Field(None, min_length=1, max_length=60)

    @field_validator("images")
    @classmethod
    def _cap_burst_payload(cls, payloads):
        """Bound the total burst size; this endpoint is public and unauthenticated."""
        if payloads:
            total = sum(len(p) for p in payloads)
            if total > 9_000_000:
                raise ValueError("Scan burst too large.")
        return payloads


class PhoneCheckinRequest(BaseModel):
    phone: str = Field(min_length=1, max_length=32)
    image: str | None = Field(None, max_length=4_000_000)  # base64 snapshot from the kiosk camera
    action: str | None = Field(None, pattern="^(check-in|check-out)$")  # what the person chose on the kiosk


class ManualRequest(BaseModel):
    employee_id: str
    action: str = Field(pattern="^(in|out)$")


class AdminLogin(BaseModel):
    password: str = Field(min_length=1, max_length=256)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _decode_image(payload: str | None, upload: UploadFile | None = None):
    """Decode a base64 payload or an uploaded file into a numpy BGR frame."""
    raw = None
    if upload is not None:
        raw = upload.file.read(_MAX_IMAGE_BYTES + 1)
        if len(raw) > _MAX_IMAGE_BYTES:
            raise HTTPException(413, "Image file too large (max 8 MB).")
    elif payload:
        if len(payload) > 4_000_000:
            raise HTTPException(413, "Image payload too large.")
        if payload.startswith("data:"):
            payload = payload.split(",", 1)[1]
        try:
            raw = base64.b64decode(payload)
        except Exception:
            raise HTTPException(400, "Invalid base64 image payload.")
    if raw is None:
        return None
    if not raw:
        raise HTTPException(400, "Empty image payload.")
    import cv2

    arr = np.frombuffer(raw, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise HTTPException(400, "Image could not be decoded.")
    return frame


def _decode_frames(body: ScanRequest) -> list:
    """Decode every frame attached to a scan request.

    In a burst a single corrupt frame should not sink the whole scan, so bad
    frames are dropped as long as at least one decodes.
    """
    payloads = body.images if body.images else ([body.image] if body.image else [])
    frames = []
    rejected = 0
    for payload in payloads:
        try:
            frame = _decode_image(payload)
        except HTTPException:
            rejected += 1
            continue
        if frame is not None:
            frames.append(frame)
    if not frames and rejected:
        raise HTTPException(400, "None of the provided image frames could be decoded.")
    return frames


def _employee_list():
    listed = []
    for row in store.employees():
        employee = public_employee(row)
        employee["face_samples"] = engine.template_count(row["face_label"]) if employee["face_enrolled"] else 0
        listed.append(employee)
    return listed


def require_admin(admin_cookie: str | None = Cookie(None, alias=SESSION_COOKIE)):
    if not verify_session(admin_cookie):
        raise HTTPException(401, "Administrator access required.")
    return True


# --------------------------------------------------------------------------
# Health
# --------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "face_engine": engine.name,
        "face_detector": getattr(engine, "detector_name", None),
        "phone_fallback": phone_checkin.enabled(),
        "database": "postgres" if db.using_postgres() else "sqlite",
        **security_status(),
    }


@app.post("/api/admin/login")
def admin_login(body: AdminLogin, request: Request, response: Response):
    client = client_identity(request)
    allowed, retry_after = login_limiter.check(client)
    if not allowed:
        raise HTTPException(
            429,
            "Too many login attempts. Please wait a moment.",
            headers={"Retry-After": str(retry_after)},
        )
    if not os.getenv("ADMIN_PASSWORD"):
        raise HTTPException(
            503,
            "The administrator password is not configured. "
            "Set ADMIN_PASSWORD in the server environment and restart.",
        )
    if not admin_password_matches(body.password):
        raise HTTPException(401, "Invalid administrator password.")
    response.set_cookie(
        SESSION_COOKIE,
        create_session(),
        httponly=True,
        secure=os.getenv("ENVIRONMENT", "development").lower() == "production",
        samesite="strict",
        max_age=int(os.getenv("ADMIN_SESSION_TTL", "28800")),
    )
    return {"authenticated": True}


@app.post("/api/admin/logout")
def admin_logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"authenticated": False}


@app.get("/api/admin/session")
def admin_session(_: bool = Depends(require_admin)):
    return {"authenticated": True}


# --------------------------------------------------------------------------
# Employee portal integration
# --------------------------------------------------------------------------
@app.get("/api/portal/status", dependencies=[Depends(require_portal_signature)], include_in_schema=False)
def portal_status():
    return {"status": "ok"}


def portal_employee(employee_id: str) -> dict:
    row = store.get_employee(employee_id)
    if row is None or not row["is_active"]:
        raise HTTPException(404, "Active employee not found.")
    return {
        "id": row["id"],
        "name": security.decrypt_text(row.get("name")) or "",
        "department": security.decrypt_text(row.get("department")) or "",
        "category": attendance.normalise_category(row.get("category")),
        "is_active": True,
    }


@app.get("/api/portal/employees/{employee_id}/profile", dependencies=[Depends(require_portal_signature)])
def portal_profile(employee_id: str):
    return portal_employee(employee_id)


@app.get("/api/portal/employees/{employee_id}/attendance", dependencies=[Depends(require_portal_signature)])
def portal_attendance(employee_id: str):
    portal_employee(employee_id)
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


# --------------------------------------------------------------------------
# Employees
# --------------------------------------------------------------------------
@app.get("/api/employees")
def list_employees(q: str | None = None, _: bool = Depends(require_admin)):
    employees = _employee_list()
    if q:
        employees = [
            e for e in employees
            if q.lower() in e["name"].lower()
            or q.lower() in e["department"].lower()
            or q.lower() in e["id"].lower()
        ]
    return employees


@app.post("/api/employees")
def create_employee(body: EmployeeCreate, _: bool = Depends(require_admin)):
    emp_id = store.next_employee_id()
    store.insert_employee(
        {
            "id": emp_id,
            **{
                key: security.encrypt_text(value)
                for key, value in {
                    "name": body.name,
                    "department": body.department,
                    "role": body.role,
                    "email": body.email,
                    "phone": body.phone,
                }.items()
            },
            "category": attendance.normalise_category(body.category),
            "created_at": security.encrypt_text(db.now_str()),
        }
    )
    new = {"id": emp_id, "name": body.name, "department": body.department,
           "role": body.role, "email": body.email, "phone": body.phone,
           "category": attendance.normalise_category(body.category),
           "face_enrolled": False, "is_active": 1}
    if body.face_image:
        try:
            frame = _decode_image(body.face_image)
            _enroll_face(emp_id, frame)
            new["face_enrolled"] = True
        except HTTPException:
            pass
    return new


@app.get("/api/employees/{employee_id}")
def get_employee(employee_id: str, _: bool = Depends(require_admin)):
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    employee = public_employee(row)
    employee["face_samples"] = engine.template_count(row["face_label"]) if employee["face_enrolled"] else 0
    return employee


@app.patch("/api/employees/{employee_id}")
def update_employee(employee_id: str, body: EmployeeUpdate, _: bool = Depends(require_admin)):
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return public_employee(row)
    sets = {}
    for key, value in fields.items():
        if key in {"name", "department", "role", "email", "phone"}:
            if key == "phone":
                value = value.strip()
            value = security.encrypt_text(value)
        elif key == "category":
            value = attendance.normalise_category(value)
        sets[key] = value
    return public_employee(store.update_employee(employee_id, sets))


def _remove_face(label: int | None) -> None:
    if label is None:
        return
    faces_dir = DATA_DIR / "faces"
    if not faces_dir.exists():
        return
    for p in faces_dir.iterdir():
        if p.is_file() and p.stem in {str(label), f"{label}.0"}:
            p.unlink(missing_ok=True)
        elif p.is_file() and p.stem.startswith(f"{label}."):
            p.unlink(missing_ok=True)
        elif p.is_file() and p.stem.startswith(f"{label}-"):
            p.unlink(missing_ok=True)


@app.delete("/api/employees/{employee_id}")
def delete_employee(employee_id: str, _: bool = Depends(require_admin)):
    row = store.delete_employee(employee_id)
    _remove_face(row["face_label"] if row else None)
    return {"deleted": employee_id}


def _allocate_face_label(employee_id: str) -> int:
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    label = row["face_label"]
    if label is None:
        label = (store.max_face_label() or 0) + 1
        store.set_face_label(employee_id, label)
    return label


def _enroll_face(employee_id: str, frame):
    label = _allocate_face_label(employee_id)
    ok = engine.enroll(label, frame)
    if not ok:
        raise HTTPException(400, "No face detected in the provided image.")
    store.set_face_available(employee_id, 1)


@app.post("/api/employees/{employee_id}/face")
async def enroll_face(employee_id: str, file: UploadFile | None = File(None), _: bool = Depends(require_admin)):
    frame = _decode_image(None, file) if file else None
    if frame is None:
        raise HTTPException(400, "Provide an image file to enroll the face.")
    _enroll_face(employee_id, frame)
    return {"detail": "Face enrolled."}


@app.post("/api/employees/{employee_id}/face/upload")
async def upload_enrollment_face(
    employee_id: str,
    files: list[UploadFile] = File(...),
    _: bool = Depends(require_admin),
):
    """First-enrollment only: enroll a new face from uploaded picture(s).

    Upload is deliberately refused once a face exists, so the trusted live
    camera path is used for re-enrolments instead.
    """
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    if row["face_available"]:
        raise HTTPException(
            409,
            "Face already enrolled — pictures can only be used for the first enrollment.",
        )
    if not files:
        raise HTTPException(400, "Provide at least one picture.")
    frames = []
    for upload in files:
        frame = _decode_image(None, upload)
        if frame is not None:
            frames.append(frame)
    if not frames:
        raise HTTPException(400, "None of the provided pictures could be read.")
    label = _allocate_face_label(employee_id)
    report = engine.enroll_many_report(label, frames)
    if report["stored"] == 0:
        if report.get("over_capacity"):
            raise HTTPException(409, "Template limit reached for this employee.")
        reason = report["reasons"][0] if report.get("reasons") else "No usable face was found."
        raise HTTPException(400, f"No usable face in the provided pictures: {reason}")
    store.set_face_available(employee_id, 1)
    note = f" {report['rejected']} picture(s) rejected." if report["rejected"] else ""
    return {
        "detail": f"Enrolled {report['stored']} picture(s) for {employee_id}.{note}",
        "face_enrolled": True,
        **report,
    }


@app.post("/api/employees/{employee_id}/face/add")
async def add_face_samples(
    employee_id: str,
    files: list[UploadFile] = File(...),
    _: bool = Depends(require_admin),
):
    """Add face samples to an enrolled employee without replacing anything.

    The stored templates are never deleted or rewritten: new embeddings are
    appended (near-duplicates skipped, capped per person by refusing further
    additions), so every previously enrolled pose keeps working even when the
    new pictures are all rejected.
    """
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    if not files:
        raise HTTPException(400, "Provide at least one picture.")
    frames = []
    for upload in files:
        try:
            frames.append(_decode_image(None, upload))
        except HTTPException:
            continue
    if not frames:
        raise HTTPException(400, "None of the provided pictures could be read.")
    label = _allocate_face_label(employee_id)
    outcome = engine.enroll_more(label, frames)
    if outcome["added"] == 0:
        rejected = outcome.get("rejected", 0)
        reasons = outcome.get("reasons", [])
        if outcome["no_face"] == len(frames):
            raise HTTPException(400, "No face detected in the provided pictures.")
        if rejected >= len(frames) and reasons:
            raise HTTPException(400, f"Pictures were rejected: {reasons[0]}")
        if outcome["duplicates"]:
            raise HTTPException(409, "Those pictures duplicate the stored templates — nothing new to add.")
        raise HTTPException(409, "Template limit reached for this employee.")
    store.set_face_available(employee_id, 1)
    rejected = outcome.get("rejected", 0)
    reasons = outcome.get("reasons", [])
    note = f"{rejected} rejected: {reasons[0]}." if rejected and reasons else ""
    return {
        "detail": f"Added {outcome['added']} sample(s) for {employee_id} ({outcome['total']} stored). {note}".strip(),
        "face_enrolled": True,
        **outcome,
    }


@app.get("/api/employees/{employee_id}/face")
def face_status(employee_id: str, _: bool = Depends(require_admin)):
    row = store.get_employee(employee_id)
    if row is None:
        raise HTTPException(404, "Employee not found.")
    return {
        "employee_id": employee_id,
        "face_enrolled": bool(row["face_available"]),
        "sample_count": engine.template_count(row["face_label"]) if row["face_available"] else 0,
    }


@app.get("/api/departments")
def departments(_: bool = Depends(require_admin)):
    counts = {}
    for department in store.departments():
        name = security.decrypt_text(department) or "General"
        counts[name] = counts.get(name, 0) + 1
    return [{"department": department, "count": count} for department, count in counts.items()]


# --------------------------------------------------------------------------
# Attendance
# --------------------------------------------------------------------------
@app.post("/api/attendance/scan")
def scan_attendance(body: ScanRequest, request: Request):
    """Recognise a face and record an explicit action when supplied."""
    client = client_identity(request)
    allowed, retry_after = scan_limiter.check(client)
    if not allowed:
        return JSONResponse(
            {"action": "RATE_LIMITED", "message": "Too many scans. Please wait a moment."},
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
    if engine.name == "opencv":
        frames = _decode_frames(body)
        if not frames:
            raise HTTPException(400, "No image frame provided.")
        candidates = store.active_face_labels()
        outcome = (
            engine.examine(frames[0], candidates=candidates)
            if len(frames) == 1
            else engine.examine_multi(frames, candidates=candidates)
        )
        if outcome["status"] == "low_quality":
            return JSONResponse({"action": "LOW_QUALITY", "message": outcome["reason"]})
        if outcome["status"] == "no_face":
            return JSONResponse({"action": "NO_FACE", "message": "No face is visible in the camera frame."})
        if outcome["status"] == "ambiguous":
            return JSONResponse(
                {"action": "UNKNOWN", "message": "Match too close to call — hold still and try again."}
            )
        if outcome["status"] != "match":
            if (
                outcome["status"] == "unknown"
                and outcome["distance"] is not None
                and engine.threshold < outcome["distance"] <= getattr(engine, "near_miss", 0.5)
            ):
                return JSONResponse(
                    {
                        "action": "UNKNOWN",
                        "message": "That didn't quite match — ask an administrator to add more photos.",
                    }
                )
            return JSONResponse(
                {"action": "UNKNOWN", "message": outcome["reason"] or "Face not recognised."}
            )
        emp = store.get_employee_by_face_label(outcome["label"])
        if emp is None:
            return JSONResponse({"action": "UNKNOWN", "message": "Face not recognised."})
        employee_id = emp["id"]
    else:
        raise HTTPException(503, "Face recognition is unavailable; public scanning is disabled.")

    try:
        # Recognition supplies an explicit action to the kiosk without writing attendance.
        if body.action is None:
            return attendance.scan_prompt(employee_id)
        if body.expected_employee_id is not None and employee_id != body.expected_employee_id:
            return JSONResponse({"action": "UNKNOWN", "message": "Face changed. Please step back and scan again."},
                                status_code=409)
        return attendance.record_scan(employee_id, source="face", intent=body.action)
    except AttendanceError as exc:
        return _attendance_error_response(exc)


def _attendance_error_response(exc: AttendanceError) -> JSONResponse:
    """Translate a business-rule refusal into the kiosk's JSON contract."""
    if exc.code == "buffer_active":
        # One check-in at a time: tell the kiosk exactly how long to wait.
        return JSONResponse(
            {"action": "WAIT", "message": exc.message, **exc.info},
            status_code=429,
            headers={"Retry-After": str(exc.info.get("retry_after", 1))},
        )
    status_code = 409 if exc.code in ("duplicate_scan", "already_checked_in", "not_checked_in") else 422
    return JSONResponse(
        {"action": exc.code.upper(), "message": exc.message, **exc.info},
        status_code=status_code,
    )


@app.post("/api/attendance/phone")
def phone_attendance(body: PhoneCheckinRequest, request: Request):
    """Check in / out with a registered phone number when the face scan fails.

    Same rules as a face scan, recorded with ``source="phone"``. The camera
    snapshot is validated first (so nothing is recorded without the evidence
    the kiosk promised) and stored encrypted only once attendance succeeds.
    """
    if not phone_checkin.enabled():
        return JSONResponse(
            {"action": "UNKNOWN", "message": "Phone check-in is turned off. Ask an administrator."},
            status_code=403,
        )
    client = client_identity(request)
    allowed, retry_after = phone_limiter.check(client)
    if not allowed:
        return JSONResponse(
            {"action": "RATE_LIMITED", "message": "Too many attempts. Please wait a moment."},
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )

    snapshot = None
    try:
        if body.image:
            snapshot = phone_checkin.prepare_snapshot(body.image)
        elif phone_checkin.snapshot_required():
            return JSONResponse(
                {"action": "SNAPSHOT_REQUIRED", "message": "The camera must be on so a snapshot can be taken."},
                status_code=400,
            )
        employee = phone_checkin.find_employee(body.phone)
    except phone_checkin.PhoneError as exc:
        return JSONResponse({"action": "UNKNOWN", "message": exc.message}, status_code=exc.status)

    try:
        result = attendance.record_scan(employee["id"], source="phone", intent=body.action)
    except AttendanceError as exc:
        return _attendance_error_response(exc)

    if snapshot is not None:
        try:
            phone_checkin.save_snapshot(employee["id"], *snapshot)
        except Exception:  # never undo a recorded check-in over the evidence photo
            log.exception("Could not store the phone check-in snapshot for %s.", employee["id"])
    return {**result, "method": "phone"}


@app.get("/api/attendance/snapshots")
def list_snapshots(
    date: str | None = Query(None),
    employee_id: str | None = None,
    _: bool = Depends(require_admin),
):
    """Phone check-in snapshots for a day (metadata only), for admin review."""
    return [public_snapshot(row) for row in store.snapshots_by_date(date or db.today_str(), employee_id)]


@app.get("/api/attendance/snapshots/{snapshot_id}/image")
def snapshot_image(snapshot_id: int, _: bool = Depends(require_admin)):
    row = store.get_snapshot(snapshot_id)
    if row is None:
        raise HTTPException(404, "Snapshot not found.")
    image = row["image"]
    if isinstance(image, memoryview):
        image = image.tobytes()
    return Response(
        content=decrypt_bytes(bytes(image)),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/attendance/manual")
def manual_attendance(body: ManualRequest, _: bool = Depends(require_admin)):
    try:
        return attendance.record_scan(body.employee_id, source="manual", intent=body.action)
    except AttendanceError as exc:
        return JSONResponse({"action": exc.code.upper(), "message": exc.message, **exc.info}, status_code=409)


@app.get("/api/attendance")
def get_attendance(date: str | None = Query(None), employee_id: str | None = None, _: bool = Depends(require_admin)):
    if employee_id:
        if date:
            return [r for r in attendance.get_by_date(date) if r['employee_id'] == employee_id]
        return attendance.get_by_employee(employee_id)
    return attendance.get_by_date(date or db.today_str())


@app.get("/api/attendance/visits")
def get_visits(date: str | None = Query(None), employee_id: str | None = None, _: bool = Depends(require_admin)):
    """Field / ground crew visits, kept separate from office attendance."""
    if employee_id:
        if date:
            return [r for r in attendance.get_visits(date) if r['employee_id'] == employee_id]
        return attendance.get_visits_by_employee(employee_id)
    return attendance.get_visits(date)


@app.get("/api/stats")
def stats(date: str | None = None, _: bool = Depends(require_admin)):
    return attendance.summary(date)


@app.get("/api/reports/range")
def attendance_report(start: str, end: str, employee_id: str | None = None,
                      department: str | None = None, _: bool = Depends(require_admin)):
    try:
        return reports.range_report(start, end, employee_id, department)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class CheckoutCorrection(BaseModel):
    employee_id: str = Field(min_length=1, max_length=60)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    attendance_id: int = Field(gt=0)
    expected_check_in: str = Field(pattern=r"^\d{2}:\d{2}:\d{2}$")
    expected_session_count: int = Field(gt=0)
    checkout_at: str = Field(min_length=10, max_length=64)
    reason: str = Field(min_length=5, max_length=500)


@app.get("/api/attendance/corrections")
def correction_history(_: bool = Depends(require_admin)):
    return corrections.recent()


@app.post("/api/attendance/corrections")
def correct_checkout(body: CheckoutCorrection, _: bool = Depends(require_admin)):
    try:
        return corrections.close_missing_checkout(body.employee_id, body.date, body.attendance_id,
                                                   body.expected_check_in, body.expected_session_count,
                                                   body.checkout_at, body.reason)
    except attendance.AttendanceError as exc:
        raise HTTPException(409, exc.message) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/reports/live")
def live_attendance(_: bool = Depends(require_admin)):
    return reports.live_sessions()


@app.get("/api/reports/export")
def export_attendance(start: str, end: str, employee_id: str | None = None,
                      department: str | None = None, _: bool = Depends(require_admin)):
    try:
        report = reports.range_report(start, end, employee_id, department)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    name = f"attendance-{report['start']}-{report['end']}.xlsx"
    return Response(reports.workbook(report), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# --------------------------------------------------------------------------
# Microsoft 365 sync (Excel export + encrypted data backups)
# --------------------------------------------------------------------------
@app.get("/api/diagnostics")
def diagnostics(_: bool = Depends(require_admin)):
    result = health()
    result["database_ok"] = operations.database_ok()
    result["recognition_available"] = engine.name == "opencv"
    return result


@app.get("/api/excel/status")
def excel_status(_: bool = Depends(require_admin)):
    return {
        "configured": onedrive.configured(),
        "sync_time": scheduler.ms_sync_time(),
        "folder": os.getenv("MS_FOLDER", "Attendance Tracker"),
        "filename": os.getenv("MS_EXCEL_FILENAME", "Attendance.xlsx"),
        "excel_enabled": scheduler.excel_enabled(),
        "backup_enabled": scheduler.backup_enabled(),
        "runs": operations.status(),
    }


@app.post("/api/excel/sync")
def excel_sync_now(_: bool = Depends(require_admin)):
    try:
        result = operations.run("excel", excel_sync.sync_to_excel)
    except onedrive.OneDriveError as exc:
        raise HTTPException(502, str(exc))
    if result.get("disabled"):
        raise HTTPException(503, result.get("reason", "Microsoft sync is not configured."))
    return result


@app.post("/api/backup/now")
def backup_now(_: bool = Depends(require_admin)):
    try:
        result = operations.run("backup", backup_sync.run_backup)
    except onedrive.OneDriveError as exc:
        raise HTTPException(502, str(exc))
    if result.get("disabled"):
        raise HTTPException(503, result.get("reason", "Backup is not configured."))
    return result


# --------------------------------------------------------------------------
# Static frontend (production)
# --------------------------------------------------------------------------
if FRONTEND_DIST.exists():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="assets",
    )

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        root = FRONTEND_DIST.resolve()
        if full_path:
            try:
                candidate = (root / full_path).resolve()
            except Exception:
                candidate = root
            if (candidate == root or root in candidate.parents) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(root / "index.html")


def run() -> None:
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=False)


if __name__ == "__main__":
    run()
