"""Attendance business logic: check-in / check-out automation.

Rules:
  * Office staff, first successful scan of the day   -> CHECK-IN
  * Office staff, second successful scan of the day  -> CHECK-OUT + working hours
  * Office staff, any further scan the same day      -> rejected (duplicate protection)
  * The kiosk now says which one the person means (``intent``): "check-in" or
    "check-out". A mismatch (checking out before checking in, or checking in
    twice) is refused with a plain message instead of being guessed.
  * There is no minimum time between check-in and check-out by default, so
    people called out to site visits can check out whenever they leave. Set
    ``MIN_CHECKOUT_HOURS`` above 0 to bring the minimum back.
  * Check-ins after the late threshold describe the employee as LATE
  * Field staff (delivery / ground crew) have no shift: every successful scan
    records a single VISIT. No check-out, no hours, no late rule, and no
    one-per-day cap, so several visits in one day are all kept.
  * A short buffer after each check-in keeps two people from being recorded
    back to back, which is also when mis-reads are most likely.
"""

import json
import os
import logging
import time
from datetime import datetime, timedelta

from backend import database as db, discrepancies
from backend.security import decrypt_text, encrypt_text, public_attendance, public_employee, public_visit
from backend.store import store

log = logging.getLogger("attendance")

DEFAULT_LATE_AT = os.getenv("LATE_AT", "09:30")
#: Minimum hours between check-in and check-out. 0 (default) means no minimum.
MIN_CHECKOUT_HOURS = float(os.getenv("MIN_CHECKOUT_HOURS", "0"))
CHECKIN_BUFFER_SECONDS = float(os.getenv("CHECKIN_BUFFER_SECONDS", "8"))

OFFICE = "office"
FIELD = "field"
CATEGORIES = (OFFICE, FIELD)

#: Monotonic timestamp of the last check-in, used for the check-in buffer.
_LAST_CHECKIN: float | None = None


def is_field(employee: dict) -> bool:
    """Field / ground crew record visits instead of a check-in / check-out pair."""
    return str(employee.get("category") or OFFICE).lower() == FIELD


def normalise_category(value: str | None) -> str:
    """Coerce user input to a known category, defaulting to office staff.

    Accepts loose input (``"Field"``, ``"ground crew"``, ``"delivery"``) so the
    admin form and seeded rosters do not have to agree on exact wording.
    """
    text = str(value or "").strip().lower()
    if not text:
        return OFFICE
    if text in CATEGORIES:
        return text
    if any(word in text for word in ("field", "ground", "crew", "delivery", "driver", "rider")):
        return FIELD
    return OFFICE


CHECK_IN = "check-in"
CHECK_OUT = "check-out"


def normalise_intent(value: str | None) -> str | None:
    """Return ``"check-in"`` / ``"check-out"``, or ``None`` for the old auto toggle."""
    text = str(value or "").strip().lower().replace("_", "-")
    if text in ("check-in", "checkin", "in"):
        return CHECK_IN
    if text in ("check-out", "checkout", "out"):
        return CHECK_OUT
    return None


def _buffer_remaining() -> int:
    """Seconds left before another check-in is accepted (0 when ready)."""
    if _LAST_CHECKIN is None or CHECKIN_BUFFER_SECONDS <= 0:
        return 0
    elapsed = time.monotonic() - _LAST_CHECKIN
    return max(0, int(CHECKIN_BUFFER_SECONDS - elapsed + 0.999))


def _guard_buffer() -> None:
    """Reject a check-in that arrives while the previous one is still settling."""
    remaining = _buffer_remaining()
    if remaining <= 0:
        return
    raise AttendanceError(
        "buffer_active",
        f"Please wait {remaining}s — one check-in at a time.",
        retry_after=remaining,
        buffer_seconds=CHECKIN_BUFFER_SECONDS,
    )


def _mark_checkin() -> None:
    global _LAST_CHECKIN
    _LAST_CHECKIN = time.monotonic()


def reset_buffer() -> None:
    """Clear the check-in buffer so the next check-in is accepted immediately."""
    global _LAST_CHECKIN
    _LAST_CHECKIN = None


class AttendanceError(Exception):
    def __init__(self, code: str, message: str, **info):
        super().__init__(message)
        self.code = code
        self.info = info
        self.message = message


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%H:%M:%S")


def _to_minutes(value: str) -> int:
    if len(value) == 5:  # HH:MM -> HH:MM:SS
        value = f"{value}:00"
    dt = _parse_time(value)
    return dt.hour * 60 + dt.minute


def _is_late(check_in: str, late_at: str = DEFAULT_LATE_AT) -> bool:
    return _to_minutes(check_in) > _to_minutes(late_at)


def _format_hours(hours: float) -> str:
    total = max(0, int(round(hours * 60)))
    h, m = divmod(total, 60)
    return f"{h}h {m:02d}m"


def _sessions_for(row: dict) -> list[dict]:
    """Read new session history, falling back to the original one-row record."""
    try:
        sessions = json.loads(row.get("sessions") or "[]")
    except (TypeError, ValueError):
        sessions = []
    if sessions:
        return sessions
    if row.get("check_in"):
        return [{
            "check_in": row["check_in"],
            "check_out": row.get("check_out"),
            "hours": float(row.get("hours") or 0),
        }]
    return []


def scan_prompt(employee_id: str) -> dict:
    """Return a recognition result and the next valid action without recording it."""
    with store.session() as s:
        emp = s.get_active_employee(employee_id)
        if emp is None:
            raise AttendanceError("unknown_employee", "No active employee with that id.")
        public = public_employee(emp)
        since = None
        if is_field(emp):
            suggested = CHECK_IN
        else:
            day = db.today_str()
            # A missing checkout from a finished office day remains available
            # to HR, but must not block the next day's automatic check-in.
            row = (s.attendance_for(employee_id, day) if discrepancies.minimum_hours() > 0
                   else s.latest_open_attendance(employee_id, day))
            sessions = _sessions_for(row) if row else []
            active = bool(sessions and sessions[-1].get("check_out") is None)
            suggested = CHECK_OUT if active else CHECK_IN
            if active:
                since = decrypt_text(sessions[-1]["check_in"])
    return {
        "action": "DETECTED",
        "message": f"{public['name']} recognised. Choose check-in or check-out.",
        "employee": public,
        "suggested_action": suggested,
        "checked_in_since": since,
    }


def record_scan(
    employee_id: str,
    source: str = "face",
    late_at: str = DEFAULT_LATE_AT,
    intent: str | None = None,
) -> dict:
    """Record one attendance session action; office staff may repeat indefinitely."""
    intent = normalise_intent(intent)
    with store.session() as s:
        s.lock_employee_for_attendance(employee_id)
        emp = s.get_active_employee(employee_id)
        if emp is None:
            raise AttendanceError("unknown_employee", "No active employee with that id.")
        if is_field(emp):
            if intent == CHECK_OUT:
                raise AttendanceError(
                    "field_no_checkout",
                    "Field staff don't check out. Press Check In to log a visit.",
                    employee=public_employee(emp),
                )
            return _record_visit(s, emp, source)

        date, now = db.today_str(), db.now_str()
        row = s.attendance_for(employee_id, date)
        if discrepancies.minimum_hours() == 0:
            row = s.latest_open_attendance(employee_id, date) or row
        record_date = row["date"] if row else date
        public = public_employee(emp)
        session_hours = None

        if row is None:
            if intent == CHECK_OUT:
                raise AttendanceError(
                    "not_checked_in",
                    "You are not currently checked in. Press Check In first.",
                    employee_id=employee_id,
                    employee=public,
                )
            _guard_buffer()
            status = "Late" if _is_late(db.office_time_str(now), late_at) else "Present"
            s.insert_attendance(
                {
                    "employee_id": employee_id,
                    "date": date,
                    "check_in": encrypt_text(now),
                    "check_out": None,
                    "hours": 0,
                    "status": status,
                    "source": source,
                    "created_at": encrypt_text(now),
                }
            )
            row = s.attendance_for(employee_id, date)
            sessions = [{"check_in": encrypt_text(now), "check_out": None, "hours": 0.0}]
            s.set_attendance_sessions(row["id"], json.dumps(sessions), None, 0.0)
            _mark_checkin()
            action = "CHECK-IN"
        else:
            sessions = _sessions_for(row)
            active = bool(sessions and sessions[-1].get("check_out") is None)

            if active:
                if intent == CHECK_IN:
                    check_in = decrypt_text(sessions[-1]["check_in"])
                    raise AttendanceError(
                        "already_checked_in",
                        "You are already checked in. Press Check Out when you leave.",
                        employee_id=employee_id,
                        employee=public,
                        check_in=check_in[:5],
                    )
                check_in = decrypt_text(sessions[-1]["check_in"])
                # Dates are office-local; clock values are UTC. Convert both
                # clocks to office time before combining with their dates.
                start = datetime.fromisoformat(record_date + "T" + db.office_time_str(check_in))
                end = datetime.fromisoformat(date + "T" + db.office_time_str(now))
                seconds = max(0, (end - start).total_seconds())
                if MIN_CHECKOUT_HOURS > 0 and seconds < MIN_CHECKOUT_HOURS * 3600:
                    remaining = max(1, int((MIN_CHECKOUT_HOURS * 3600 - seconds + 59) // 60))
                    unlocks_at = (_parse_time(check_in) + timedelta(hours=MIN_CHECKOUT_HOURS)).strftime("%H:%M")
                    raise AttendanceError(
                        "checkout_too_early",
                        (
                            f"Check-out is held until {unlocks_at} — "
                            f"{MIN_CHECKOUT_HOURS:g} hours after check-in at {check_in[:5]}."
                        ),
                        employee_id=employee_id,
                        employee=public,
                        check_in=check_in[:5],
                        unlocks_at=unlocks_at,
                        minutes_remaining=remaining,
                        min_checkout_hours=MIN_CHECKOUT_HOURS,
                    )
                session_hours = round(max(0, seconds) / 3600, 3)
                sessions[-1]["check_out"] = encrypt_text(now)
                sessions[-1]["hours"] = session_hours
                sessions[-1]["check_out_date"] = date
                total_hours = round(sum(float(item.get("hours") or 0) for item in sessions), 3)
                s.set_attendance_sessions(row["id"], json.dumps(sessions), encrypt_text(now), total_hours)
                action = "CHECK-OUT"
            else:
                if intent == CHECK_OUT:
                    raise AttendanceError(
                        "not_checked_in",
                        "You are not currently checked in. Press Check In first.",
                        employee_id=employee_id,
                        employee=public,
                    )
                _guard_buffer()
                sessions.append({"check_in": encrypt_text(now), "check_out": None, "hours": 0.0})
                total_hours = round(sum(float(item.get("hours") or 0) for item in sessions), 3)
                s.set_attendance_sessions(row["id"], json.dumps(sessions), None, total_hours)
                _mark_checkin()
                action = "CHECK-IN"

    fresh = fetch_entry(employee_id, record_date)
    return {
        "action": action,
        "message": f"{public['name']} {action.lower()} recorded.",
        "employee": public,
        "attendance": fresh,
        "time": now,
        "session_count": len(fresh.get("sessions") or []),
        "session_hours_fmt": _format_hours(session_hours) if session_hours is not None else None,
    }

def _record_visit(s, emp: dict, source: str) -> dict:
    """Log one visit for field / ground crew staff.

    Deliberately unbounded: a courier arriving three times records three rows.
    The buffer still applies so a single approach does not log two visits.
    """
    _guard_buffer()
    employee_id, date, now = emp["id"], db.today_str(), db.now_str()
    s.insert_field_visit(
        {
            "employee_id": employee_id,
            "date": date,
            "visited_at": encrypt_text(now),
            "source": source,
            "created_at": encrypt_text(now),
        }
    )
    _mark_checkin()
    public = public_employee(emp)
    return {
        "action": "VISIT",
        "message": f"{public['name']} visit recorded at {now}.",
        "employee": public,
        "visit": {"date": date, "visited_at": now, "source": source},
        "attendance": None,
        "time": now,
    }


def fetch_entry(employee_id: str, date: str) -> dict | None:
    entry = store.attendance_entry(employee_id, date)
    if entry is None:
        return None
    return _decorate(public_attendance(entry))


def get_today() -> list[dict]:
    return get_by_date(db.today_str())


def get_by_date(date: str) -> list[dict]:
    return [_decorate(public_attendance(r)) for r in store.attendance_by_date(date)]


def get_by_employee(employee_id: str, limit: int = 60) -> list[dict]:
    return [_decorate(public_attendance(r)) for r in store.attendance_by_employee(employee_id, limit)]


def get_visits(date: str | None = None) -> list[dict]:
    """Field / ground crew visits for a date (default today)."""
    return [public_visit(v) for v in store.field_visits_by_date(date or db.today_str())]


def get_visits_by_employee(employee_id: str, limit: int = 60) -> list[dict]:
    return [public_visit(v) for v in store.field_visits_by_employee(employee_id, limit)]


def summary(date: str | None = None) -> dict:
    """Dashboard KPIs for a given date (defaults to today).

    Office KPIs come from the ``attendance`` table and therefore already exclude
    field staff; visit counts are reported separately.
    """
    date = date or db.today_str()
    rows = store.attendance_date_rows(date)
    present_today_count = len(rows)
    checked_out = sum(1 for r in rows if r["check_out"])
    late = sum(1 for r in rows if r["status"] == "Late")
    hours = [float(r["hours"] or 0) for r in rows]
    avg_hours = round(sum(hours) / len(hours), 2) if hours else 0.0
    departments = {}
    for department in store.departments(active_only=True):
        name = decrypt_text(department) or "General"
        departments[name] = departments.get(name, 0) + 1
    visits = store.field_visits_by_date(date)
    roster = [public_employee(e) for e in store.employees() if e.get("is_active")]
    office = [e for e in roster if not is_field(e)]
    detail = get_by_date(date)
    arrived = {r["employee_id"] for r in detail}
    missing = sum(r["missing_checkout"] for r in detail)
    provisional = round(sum(r["provisional_hours"] for r in detail), 3)
    credited = round(sum(r["credited_hours"] for r in detail), 3)
    office_ids = {e["id"] for e in office}
    return {
        "date": date,
        "total_employees": store.count_active_employees(),
        "present_today": present_today_count,
        "currently_checked_in": sum(not r["check_out"] and not r["missing_checkout"] for r in detail),
        "missing_checkout_count": missing,
        "provisional_hours": provisional,
        "credited_hours": credited,
        "avg_credited_hours": round(credited / len(detail), 2) if detail else 0.0,
        "missing_checkout_min_hours": discrepancies.minimum_hours(),
        "office_employees": len(office),
        "not_recorded": len(office_ids - arrived),
        "late_at": DEFAULT_LATE_AT,
        "checked_out_today": checked_out,
        "late_today": late,
        "avg_hours": avg_hours,
        "avg_hours_fmt": _format_hours(avg_hours) if avg_hours else "—",
        "departments": departments,
        "field_visits_today": len(visits),
        "field_staff_seen_today": len({v["employee_id"] for v in visits}),
    }


def _decorate(entry: dict) -> dict:
    discrepancies.decorate(entry)
    if entry["hours"]:
        entry["hours_fmt"] = _format_hours(entry["hours"])
    entry["credited_hours_fmt"] = _format_hours(entry["credited_hours"])
    entry["provisional_hours_fmt"] = _format_hours(entry["provisional_hours"])
    return entry
