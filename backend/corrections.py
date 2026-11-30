"""Audited, explicit closing of missed checkout sessions by a tracker admin."""
import json
from datetime import datetime, timezone

from backend import attendance, database as db
from backend.security import decrypt_text, encrypt_text
from backend.store import store


def close_missing_checkout(employee_id: str, day: str, attendance_id: int,
                           expected_check_in: str, expected_session_count: int,
                           checkout_at: str, reason: str) -> dict:
    reason = reason.strip()
    if len(reason) < 5 or len(reason) > 500:
        raise ValueError("Enter a reason between 5 and 500 characters.")
    instant = datetime.fromisoformat(checkout_at.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Checkout must include a timezone.")
    if instant > datetime.now(timezone.utc):
        raise ValueError("Checkout cannot be in the future.")
    office = db._office_tz() or timezone.utc
    local_end = instant.astimezone(office)
    end_date = local_end.date().isoformat()
    end_clock = instant.astimezone(timezone.utc).strftime("%H:%M:%S")

    with store.session() as session:
        session.lock_employee_for_attendance(employee_id)
        row = session.attendance_for(employee_id, day)
        if not row or row["id"] != attendance_id:
            raise attendance.AttendanceError("stale_record", "The record changed. Refresh the review list.")
        sessions = attendance._sessions_for(row)
        if (row["check_out"] is not None or not sessions or sessions[-1].get("check_out")
                or len(sessions) != expected_session_count
                or decrypt_text(sessions[-1]["check_in"]) != expected_check_in):
            raise attendance.AttendanceError("stale_record", "This session changed. Refresh the review list.")
        start = datetime.fromisoformat(day + "T" + db.office_time_str(expected_check_in)).replace(tzinfo=office)
        elapsed = (instant.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds()
        if elapsed < 0:
            raise ValueError("Checkout must be at or after the session start.")

        # Do not allow an old open session to overlap later recorded work.
        # The employee lock serializes this check with other attendance writes.
        if session.has_later_attendance(employee_id, day, end_date):
            raise ValueError("Checkout overlaps a later attendance date. Resolve records separately.")

        before = {"sessions": sessions, "hours": row["hours"], "check_out": row["check_out"]}
        before_json = json.dumps(before)
        sessions[-1].update(check_out=encrypt_text(end_clock), check_out_date=end_date,
                            hours=round(elapsed / 3600, 3), checkout_source="manual-correction")
        total = round(sum(float(s.get("hours") or 0) for s in sessions), 3)
        session.set_attendance_sessions(row["id"], json.dumps(sessions), encrypt_text(end_clock), total)
        session.insert_attendance_correction({
            "employee_id": employee_id, "attendance_id": attendance_id, "date": day,
            "action": "close-missing-checkout", "reason": encrypt_text(reason),
            "before_state": encrypt_text(before_json),
            "after_state": encrypt_text(json.dumps({"sessions": sessions, "hours": total, "check_out": end_clock})),
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            # Tracker authentication currently uses a shared admin credential.
            "actor": "tracker-admin",
        })
    return {"ok": True, "attendance": attendance.fetch_entry(employee_id, day)}


def recent() -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT id, employee_id, attendance_id, date, action, reason, occurred_at, actor
               FROM attendance_corrections ORDER BY id DESC LIMIT 100"""
        ).fetchall()
    result = [dict(row) for row in rows]
    for item in result:
        item["reason"] = decrypt_text(item["reason"])
    return result
