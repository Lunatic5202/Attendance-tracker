"""Admin-only read models for bounded attendance reports and live sessions."""
from datetime import date, datetime, timedelta
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from backend import database as db, discrepancies
from backend.security import public_attendance, public_employee, public_visit


def bounds(start: str, end: str) -> tuple[date, date]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 0 <= (last - first).days <= 91:
        raise ValueError("Choose a date range of 1–92 days.")
    return first, last


def _local_datetime(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(day + "T" + db.office_time_str(clock))


def _hours(start_day, start, end_day, end):
    return max(0.0, (_local_datetime(end_day, end) - _local_datetime(start_day, start)).total_seconds() / 3600)


def _select(conn, table, first, last, employee_id):
    # Only called with these internal constant table names.
    if table not in ("attendance", "field_visits"):
        raise ValueError("Unknown report table")
    sql = f"""SELECT a.*, e.name, e.department, e.category
              FROM {table} a JOIN employees e ON e.id = a.employee_id
              WHERE a.date BETWEEN ? AND ?"""
    args = [first, last]
    if employee_id:
        sql += " AND a.employee_id = ?"
        args.append(employee_id)
    return [dict(r) for r in conn.execute(sql + " ORDER BY a.date, a.id", tuple(args)).fetchall()]


def range_report(start: str, end: str, employee_id: str | None = None, department: str | None = None) -> dict:
    first, last = bounds(start, end)
    today, minimum = db.today_str(), discrepancies.minimum_hours()
    with db.get_conn() as conn:
        rows = [discrepancies.decorate(public_attendance(r), today, minimum)
                for r in _select(conn, "attendance", str(first), str(last), employee_id)]
        visits = [public_visit(r) for r in _select(conn, "field_visits", str(first), str(last), employee_id)]
        raw = conn.execute("SELECT * FROM employees ORDER BY id").fetchall()
        people = [public_employee(r) for r in raw]
    if department:
        rows = [r for r in rows if r.get("department") == department]
        visits = [r for r in visits if r.get("department") == department]
        people = [p for p in people if p.get("department") == department]
    if employee_id:
        people = [p for p in people if p["id"] == employee_id]
    ids = {r["employee_id"] for r in rows + visits}
    # Include inactive employees with actual historical records, but never
    # treat unrecorded dates as absence (schedules and approved leave vary).
    people = [p for p in people if p["is_active"] or p["id"] in ids or employee_id == p["id"]]
    per = {p["id"]: {"employee_id": p["id"], "name": p["name"], "department": p["department"],
                     "category": p["category"], "recorded_days": 0, "late_days": 0,
                     "worked_hours": 0.0, "between_session_hours": 0.0, "open_sessions": 0,
                     "visits": 0, "missing_checkouts": 0, "provisional_hours": 0.0,
                     "credited_hours": 0.0} for p in people}
    days = {str(first + timedelta(days=i)): {"date": str(first + timedelta(days=i)), "arrivals": 0,
                                            "late": 0, "hours": 0.0, "visits": 0, "open": 0,
                                            "missing_checkouts": 0, "provisional_hours": 0.0, "credited_hours": 0.0}
            for i in range((last - first).days + 1)}
    for row in rows:
        sessions = row["sessions"]
        gap = 0.0
        for before, after in zip(sessions, sessions[1:]):
            if before.get("check_out") and after.get("check_in"):
                gap += _hours(before.get("check_out_date") or row["date"], before["check_out"], row["date"], after["check_in"])
        row["between_session_hours"] = round(gap, 3)
        row["open_session"] = bool(sessions and not sessions[-1].get("check_out"))
        item = per.get(row["employee_id"])
        daily = days[row["date"]]
        daily["arrivals"] += 1
        daily["late"] += int(row["status"] == "Late")
        daily["hours"] += float(row["hours"] or 0)
        daily["open"] += int(row["open_session"] and not row["missing_checkout"])
        daily["missing_checkouts"] += int(row["missing_checkout"])
        daily["provisional_hours"] += row["provisional_hours"]
        daily["credited_hours"] += row["credited_hours"]
        if item:
            item["recorded_days"] += 1
            item["late_days"] += int(row["status"] == "Late")
            item["worked_hours"] += float(row["hours"] or 0)
            item["between_session_hours"] += gap
            item["open_sessions"] += int(row["open_session"] and not row["missing_checkout"])
            item["missing_checkouts"] += int(row["missing_checkout"])
            item["provisional_hours"] += row["provisional_hours"]
            item["credited_hours"] += row["credited_hours"]
    for visit in visits:
        days[visit["date"]]["visits"] += 1
        if visit["employee_id"] in per:
            per[visit["employee_id"]]["visits"] += 1
    for item in per.values():
        for key in ("worked_hours", "between_session_hours", "provisional_hours", "credited_hours"):
            item[key] = round(item[key], 3)
    for daily in days.values():
        for key in ("hours", "provisional_hours", "credited_hours"):
            daily[key] = round(daily[key], 3)
    return {"start": str(first), "end": str(last), "employees": list(per.values()),
            "days": list(days.values()), "attendance": rows, "visits": visits,
            "office_timezone": str(db._office_tz() or "UTC"),
            "missing_checkout_min_hours": minimum,
            "hours_basis": "Verified hours from completed sessions; missing checkout credit is provisional and attributed to the check-in date."}


def live_sessions() -> dict:
    today, now = db.today_str(), db.now_str()
    minimum = discrepancies.minimum_hours()
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT a.*, e.name, e.department, e.category, e.is_active
               FROM attendance a JOIN employees e ON e.id = a.employee_id
               WHERE a.date <= ? AND a.check_out IS NULL ORDER BY a.date, a.id""",
            (today,),
        ).fetchall()
    result = []
    for raw in rows:
        row = discrepancies.decorate(public_attendance(raw), today, minimum)
        sessions = row["sessions"]
        if not sessions or sessions[-1].get("check_out") or not sessions[-1].get("check_in"):
            continue
        elapsed = _hours(row["date"], sessions[-1]["check_in"], today, now)
        result.append({
            "attendance_id": row["id"], "session_count": len(sessions),
            "employee_id": row["employee_id"], "name": row["name"], "department": row["department"],
            "date": row["date"], "check_in": sessions[-1]["check_in"],
            "elapsed_hours": None if row["missing_checkout"] else round(elapsed, 3),
            "missing_checkout": row["missing_checkout"], "credited_hours": row["credited_hours"],
            "provisional_hours": row["provisional_hours"],
            "completed_hours": float(row["hours"] or 0), "active_employee": bool(row["is_active"]),
            "review_needed": row["date"] < today or elapsed >= 16 or not row["is_active"],
        })
    return {"date": today, "time": now, "sessions": result,
            "employees": len({r["employee_id"] for r in result if not r["missing_checkout"] and r["active_employee"]}),
            "missing_checkout_count": sum(r["missing_checkout"] for r in result),
            "review_count": sum(r["review_needed"] for r in result)}


def workbook(report: dict) -> bytes:
    """Export actual recorded data without formulas or biometric material."""
    book = Workbook()
    book.remove(book.active)
    tables = [
        ("Employees", report["employees"], ["employee_id", "name", "department", "category", "recorded_days",
                                           "late_days", "worked_hours", "between_session_hours", "open_sessions", "visits",
                                           "missing_checkouts", "provisional_hours", "credited_hours"]),
        ("Daily totals", report["days"], ["date", "arrivals", "late", "hours", "visits", "open",
                                               "missing_checkouts", "provisional_hours", "credited_hours"]),
        ("Office records", report["attendance"], ["date", "employee_id", "name", "department", "check_in", "check_out",
                                                  "hours", "between_session_hours", "status", "source", "open_session",
                                                  "missing_checkout", "provisional_hours", "credited_hours", "credit_basis"]),
        ("Sessions", [{"date": r["date"], "employee_id": r["employee_id"], "name": r["name"], **s}
                      for r in report["attendance"] for s in r["sessions"]],
         ["date", "employee_id", "name", "check_in", "check_out", "check_out_date", "hours", "checkout_source"]),
        ("Field visits", report["visits"], ["date", "employee_id", "name", "department", "visited_at", "source"]),
    ]
    notes = book.create_sheet("Read me")
    notes.append(["Range", report["start"], report["end"]])
    notes.append(["Clock values", "UTC; convert using the office timezone", report["office_timezone"]])
    notes.append(["Hours", report["hours_basis"]])
    notes.append(["Missing checkout minimum", report["missing_checkout_min_hours"], "Provisional only; no recorded departure or payroll approval."])
    notes.append(["Unrecorded days", "Not evidence of absence; no leave or shift calendar applied."])
    for title, rows, columns in tables:
        sheet = book.create_sheet(title)
        sheet.append([c.replace("_", " ").title() for c in columns])
        for row_index, record in enumerate(rows, 2):
            for index, key in enumerate(columns, 1):
                value = record.get(key)
                cell = sheet.cell(row_index, index, value)
                if isinstance(value, str):
                    cell.data_type = "s"  # never execute a name as an Excel formula
        for col in sheet[1]:
            col.font = Font(bold=True, color="FFFFFF")
            col.fill = PatternFill("solid", fgColor="173B5F")
        for index, key in enumerate(columns, 1):
            sheet.column_dimensions[get_column_letter(index)].width = max(16, min(28, len(key) + 8))
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    data = BytesIO()
    book.save(data)
    return data.getvalue()
