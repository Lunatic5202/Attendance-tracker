"""Employee categories, field-staff visits, and the check-in buffer."""

import os
import tempfile
import unittest
from unittest.mock import patch

os.environ["ATTENDANCE_MASTER_KEY"] = "test-master-key"
os.environ["ATTENDANCE_DATA"] = tempfile.mkdtemp(prefix="attendance-cat-tests-")
os.environ["ATTENDANCE_DB"] = os.path.join(os.environ["ATTENDANCE_DATA"], "test.db")
os.environ.pop("DATABASE_URL", None)

from backend import attendance, corrections, database as db, operations, reports
from backend.limits import client_identity
from backend.security import encrypt_text
from backend.store import store

TODAY = "2026-09-26"


def add_employee(employee_id: str, name: str, category: str) -> str:
    store.insert_employee(
        {
            "id": employee_id,
            "name": encrypt_text(name),
            "department": encrypt_text("Ops"),
            "role": encrypt_text("Staff"),
            "email": encrypt_text(f"{employee_id}@example.com"),
            "phone": encrypt_text("000"),
            "category": category,
            "is_active": 1,
            "created_at": encrypt_text("08:00:00"),
        }
    )
    return employee_id


class CategoryTestCase(unittest.TestCase):
    def setUp(self):
        db.init_db()
        with db.get_conn() as conn:
            conn.execute("DELETE FROM attendance_corrections")
            conn.execute("DELETE FROM field_visits")
            conn.execute("DELETE FROM attendance")
            conn.execute("DELETE FROM employees")
        attendance.reset_buffer()


class NormaliseCategoryTests(CategoryTestCase):
    def test_known_values_pass_through(self):
        self.assertEqual(attendance.normalise_category("office"), "office")
        self.assertEqual(attendance.normalise_category("field"), "field")

    def test_loose_wording_maps_to_field(self):
        for value in ("Field", "GROUND CREW", "delivery", "Driver", "rider", " field staff "):
            self.assertEqual(attendance.normalise_category(value), "field", value)

    def test_blank_and_unknown_default_to_office(self):
        for value in (None, "", "   ", "nonsense", "manager"):
            self.assertEqual(attendance.normalise_category(value), "office", value)


class FieldVisitTests(CategoryTestCase):
    def test_field_scan_records_a_visit_not_a_check_in(self):
        emp = add_employee("FLD001", "Ravi Kumar", "field")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="11:20:00"
        ):
            result = attendance.record_scan(emp)
        self.assertEqual(result["action"], "VISIT")
        self.assertIsNone(result["attendance"])
        self.assertEqual(attendance.get_by_date(TODAY), [], "no office row for a field visit")
        visits = attendance.get_visits(TODAY)
        self.assertEqual(len(visits), 1)
        self.assertEqual(visits[0]["visited_at"], "11:20:00")
        self.assertEqual(visits[0]["name"], "Ravi Kumar")

    def test_several_visits_in_one_day_are_all_kept(self):
        emp = add_employee("FLD002", "Sana Ali", "field")
        for clock in ("08:05:00", "11:30:00", "16:45:00"):
            attendance.reset_buffer()
            with patch.object(db, "today_str", return_value=TODAY), patch.object(
                db, "now_str", return_value=clock
            ):
                self.assertEqual(attendance.record_scan(emp)["action"], "VISIT")
        self.assertEqual(len(attendance.get_visits(TODAY)), 3)

    def test_field_visit_row_has_no_hours_or_checkout(self):
        """A visit is a single timestamp, so the columns are not even present."""
        emp = add_employee("FLD003", "Omar Diaz", "field")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="23:58:00"
        ):
            attendance.record_scan(emp)
        with db.get_conn() as conn:
            row = conn.execute("SELECT * FROM field_visits").fetchone()
        self.assertNotIn("hours", row.keys())
        self.assertNotIn("check_out", row.keys())
        self.assertNotIn("status", row.keys())
        # Arriving at 23:58 is never "Late" for field staff.
        self.assertEqual(attendance.get_visits(TODAY)[0]["visited_at"], "23:58:00")

    def test_field_staff_never_get_a_checkout(self):
        emp = add_employee("FLD004", "Priya Nair", "field")
        attendance.reset_buffer()
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            attendance.record_scan(emp)
        attendance.reset_buffer()
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="17:00:00"
        ):
            result = attendance.record_scan(emp)
        self.assertEqual(result["action"], "VISIT")
        self.assertEqual(len(attendance.get_by_date(TODAY)), 0)

    def test_employee_without_a_category_defaults_to_office(self):
        """Rows written before categories existed must still check in normally."""
        with db.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO employees (id, name, department, role, email, phone,
                                       face_label, face_available, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "OLD001", encrypt_text("Legacy Row"), encrypt_text("Ops"),
                    encrypt_text("Staff"), encrypt_text("o@x.io"), encrypt_text("1"),
                    None, 0, encrypt_text("08:00:00"),
                ),
            )
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            result = attendance.record_scan("OLD001")
        self.assertEqual(result["action"], "CHECK-IN")
        self.assertEqual(result["employee"]["category"], "office")


class CheckinBufferTests(CategoryTestCase):
    def test_second_person_is_blocked_during_the_buffer(self):
        add_employee("OF101", "Asha Rao", "office")
        add_employee("OF102", "Ben Cole", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            self.assertEqual(attendance.record_scan("OF101")["action"], "CHECK-IN")
            with self.assertRaises(attendance.AttendanceError) as ctx:
                attendance.record_scan("OF102")
        self.assertEqual(ctx.exception.code, "buffer_active")
        self.assertGreater(ctx.exception.info["retry_after"], 0)
        self.assertIn("one check-in at a time", ctx.exception.message)

    def test_buffer_expires_and_the_next_person_checks_in(self):
        add_employee("OF103", "Cara Diaz", "office")
        add_employee("OF104", "Dan Iqbal", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            attendance.record_scan("OF103")
        attendance.reset_buffer()
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:01"
        ):
            self.assertEqual(attendance.record_scan("OF104")["action"], "CHECK-IN")

    def test_buffer_also_gates_a_second_visit(self):
        emp = add_employee("FLD005", "Eve Ncube", "field")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            attendance.record_scan(emp)
            with self.assertRaises(attendance.AttendanceError) as ctx:
                attendance.record_scan(emp)
        self.assertEqual(ctx.exception.code, "buffer_active")

    def test_checkout_is_never_buffered(self):
        """The buffer is about starting a record, not about leaving."""
        emp = add_employee("OF105", "Femi Ojo", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", side_effect=["09:00:00", "13:00:00"]
        ):
            attendance.record_scan(emp)
            self.assertEqual(attendance.record_scan(emp)["action"], "CHECK-OUT")

    def test_a_blocked_checkin_records_nothing(self):
        add_employee("OF106", "Gita Rao", "office")
        add_employee("OF107", "Hugo Silva", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:00:00"
        ):
            attendance.record_scan("OF106")
            with self.assertRaises(attendance.AttendanceError):
                attendance.record_scan("OF107")
        self.assertEqual(attendance.get_by_date(TODAY)[0]["employee_id"], "OF106")
        self.assertEqual(len(attendance.get_by_date(TODAY)), 1)


class ExplicitIntentTests(CategoryTestCase):
    """The kiosk tells the server whether the person is checking in or out."""

    def _scan(self, emp, intent, at):
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "now_str", return_value=at):
            return attendance.record_scan(emp, intent=intent)

    def test_check_in_then_check_out(self):
        emp = add_employee("OF301", "Ila Das", "office")
        self.assertEqual(self._scan(emp, "check-in", "09:00:00")["action"], "CHECK-IN")
        attendance.reset_buffer()
        self.assertEqual(self._scan(emp, "check-out", "09:05:00")["action"], "CHECK-OUT")

    def test_no_minimum_before_check_out_by_default(self):
        """Site visits: someone can leave minutes after arriving."""
        self.assertEqual(attendance.MIN_CHECKOUT_HOURS, 0)
        emp = add_employee("OF302", "Jai Sen", "office")
        self._scan(emp, "check-in", "09:00:00")
        attendance.reset_buffer()
        result = self._scan(emp, "check-out", "09:01:00")
        self.assertEqual(result["action"], "CHECK-OUT")

    def test_minimum_can_still_be_switched_on(self):
        emp = add_employee("OF303", "Kavya Rao", "office")
        self._scan(emp, "check-in", "09:00:00")
        attendance.reset_buffer()
        with patch.object(attendance, "MIN_CHECKOUT_HOURS", 4.0):
            with self.assertRaises(attendance.AttendanceError) as ctx:
                self._scan(emp, "check-out", "10:00:00")
        self.assertEqual(ctx.exception.code, "checkout_too_early")

    def test_check_out_before_check_in_is_refused_and_records_nothing(self):
        emp = add_employee("OF304", "Lata Nair", "office")
        with self.assertRaises(attendance.AttendanceError) as ctx:
            self._scan(emp, "check-out", "09:00:00")
        self.assertEqual(ctx.exception.code, "not_checked_in")
        self.assertEqual(attendance.get_by_date(TODAY), [])

    def test_checking_in_twice_is_refused(self):
        emp = add_employee("OF305", "Manu Pillai", "office")
        self._scan(emp, "check-in", "09:00:00")
        attendance.reset_buffer()
        with self.assertRaises(attendance.AttendanceError) as ctx:
            self._scan(emp, "check-in", "09:02:00")
        self.assertEqual(ctx.exception.code, "already_checked_in")
        self.assertEqual(len(attendance.get_by_date(TODAY)), 1)
        self.assertIsNone(attendance.get_by_date(TODAY)[0]["check_out"])

    def test_multiple_sessions_are_kept_indefinitely(self):
        emp = add_employee("OF306", "Nina Bose", "office")
        first = self._scan(emp, "check-in", "09:00:00")
        self.assertEqual(first["action"], "CHECK-IN")
        attendance.reset_buffer()
        self.assertEqual(self._scan(emp, "check-out", "12:00:00")["action"], "CHECK-OUT")
        attendance.reset_buffer()
        second = self._scan(emp, "check-in", "13:00:00")
        self.assertEqual(second["action"], "CHECK-IN")
        attendance.reset_buffer()
        final = self._scan(emp, "check-out", "17:00:00")
        self.assertEqual(final["action"], "CHECK-OUT")
        sessions = final["attendance"]["sessions"]
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["check_in"], "09:00:00")
        self.assertEqual(sessions[0]["check_out"], "12:00:00")
        self.assertEqual(sessions[1]["check_in"], "13:00:00")
        self.assertEqual(sessions[1]["check_out"], "17:00:00")
        self.assertEqual(final["attendance"]["hours"], 7.0)
        self.assertEqual(final["attendance"]["hours_fmt"], "7h 00m")

    def test_scan_prompt_suggests_action_without_recording(self):
        emp = add_employee("OF307", "Omar Reed", "office")
        with patch.object(db, "today_str", return_value=TODAY):
            prompt = attendance.scan_prompt(emp)
        self.assertEqual(prompt["action"], "DETECTED")
        self.assertEqual(prompt["suggested_action"], "check-in")
        self.assertEqual(attendance.get_by_date(TODAY), [])
        self._scan(emp, "check-in", "09:00:00")
        with patch.object(db, "today_str", return_value=TODAY):
            prompt = attendance.scan_prompt(emp)
        self.assertEqual(prompt["suggested_action"], "check-out")

    def test_field_staff_log_visits_with_check_in_and_cannot_check_out(self):
        emp = add_employee("FLD301", "Omar Khan", "field")
        self.assertEqual(self._scan(emp, "check-in", "10:00:00")["action"], "VISIT")
        attendance.reset_buffer()
        with self.assertRaises(attendance.AttendanceError) as ctx:
            self._scan(emp, "check-out", "10:30:00")
        self.assertEqual(ctx.exception.code, "field_no_checkout")
        self.assertEqual(len(attendance.get_visits(TODAY)), 1)

    def test_intent_is_optional_and_loosely_spelled(self):
        self.assertIsNone(attendance.normalise_intent(None))
        self.assertIsNone(attendance.normalise_intent("whatever"))
        for value in ("check-in", "CHECK_IN", "in"):
            self.assertEqual(attendance.normalise_intent(value), "check-in")
        for value in ("check-out", "Checkout", "out"):
            self.assertEqual(attendance.normalise_intent(value), "check-out")


class ReportingSplitTests(CategoryTestCase):
    def test_office_kpis_exclude_field_visits(self):
        add_employee("OF200", "Hana Ito", "office")
        add_employee("FLD200", "Ivan Petrov", "field")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="10:00:00"
        ):
            attendance.record_scan("OF200")
        for _ in range(3):
            attendance.reset_buffer()
            with patch.object(db, "today_str", return_value=TODAY), patch.object(
                db, "now_str", return_value="12:00:00"
            ):
                attendance.record_scan("FLD200")
        with patch.object(db, "today_str", return_value=TODAY):
            summary = attendance.summary()
        self.assertEqual(summary["present_today"], 1)
        self.assertEqual(summary["field_visits_today"], 3)
        self.assertEqual(summary["field_staff_seen_today"], 1)
        self.assertEqual(summary["avg_hours"], 0.0)

    @patch.dict(os.environ, {"MISSING_CHECKOUT_MIN_HOURS": "0"})
    def test_open_session_survives_office_midnight(self):
        emp = add_employee("OF300", "Night shift", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "now_str", return_value="22:00:00"), patch.object(db, "office_time_str", side_effect=lambda x: x):
            attendance.record_scan(emp, intent="check-in")
        with patch.object(db, "today_str", return_value="2026-09-27"), patch.object(db, "now_str", return_value="02:00:00"), patch.object(db, "office_time_str", side_effect=lambda x: x):
            self.assertEqual(attendance.scan_prompt(emp)["suggested_action"], "check-out")
            result = attendance.record_scan(emp, intent="check-out")
        self.assertEqual(result["attendance"]["date"], TODAY)
        self.assertEqual(result["attendance"]["hours"], 4.0)
        self.assertEqual(result["attendance"]["sessions"][0]["check_out_date"], "2026-09-27")
        self.assertEqual(attendance.get_by_date("2026-09-27"), [])

    def test_late_threshold_is_0930_by_default(self):
        self.assertEqual(attendance.DEFAULT_LATE_AT, "09:30")
        add_employee("OF201", "Iris Chen", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:30:00"
        ):
            result = attendance.record_scan("OF201")
        self.assertEqual(result["attendance"]["status"], "Present")
        attendance.reset_buffer()
        add_employee("OF202", "Jamal Ford", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(
            db, "now_str", return_value="09:31:00"
        ):
            result = attendance.record_scan("OF202")
        self.assertEqual(result["attendance"]["status"], "Late")


class RangeReportTests(CategoryTestCase):
    @patch.dict(os.environ, {"MISSING_CHECKOUT_MIN_HOURS": "0"})
    def test_live_and_report_preserve_overnight_sessions(self):
        emp = add_employee("OFR01", "=Test name", "office")
        add_employee("FLR01", "Field Test", "field")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "now_str", return_value="22:00:00"):
            attendance.record_scan(emp, intent="check-in")
        with patch.object(db, "today_str", return_value="2026-09-27"), patch.object(db, "now_str", return_value="02:00:00"), patch.object(db, "office_time_str", side_effect=lambda x: x):
            live = reports.live_sessions()
            self.assertEqual(live["employees"], 1)
            self.assertEqual(live["review_count"], 1)
            self.assertEqual(live["sessions"][0]["elapsed_hours"], 4)
        report = reports.range_report(TODAY, "2026-09-27", employee_id=emp)
        self.assertEqual(report["employees"][0]["open_sessions"], 1)
        self.assertEqual(len(report["days"]), 2)
        self.assertEqual(report["days"][1]["arrivals"], 0)
        from io import BytesIO
        from openpyxl import load_workbook
        book = load_workbook(BytesIO(reports.workbook(report)))
        self.assertEqual(book["Employees"]["B2"].data_type, "s")
        self.assertEqual(book["Employees"]["B2"].value, "=Test name")
        with self.assertRaises(ValueError):
            reports.range_report("2026-01-01", "2026-12-31")

    def test_between_session_hours_exclude_work(self):
        emp = add_employee("OFR02", "Gap Test", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "office_time_str", side_effect=lambda x: x):
            for action, clock in [("check-in", "09:00:00"), ("check-out", "12:00:00"),
                                  ("check-in", "13:00:00"), ("check-out", "17:00:00")]:
                attendance.reset_buffer()
                with patch.object(db, "now_str", return_value=clock):
                    attendance.record_scan(emp, intent=action)
            result = reports.range_report(TODAY, TODAY)
        self.assertEqual(result["employees"][0]["worked_hours"], 7)
        self.assertEqual(result["employees"][0]["between_session_hours"], 1)


class MissingCheckoutCreditTests(CategoryTestCase):
    @patch.dict(os.environ, {"MISSING_CHECKOUT_MIN_HOURS": "8"})
    def test_rollover_credits_daily_floor_and_allows_new_day_checkin(self):
        emp = add_employee("MISS01", "Missing Test", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "office_time_str", side_effect=lambda x: x):
            for action, clock in [("check-in", "09:00:00"), ("check-out", "13:00:00"), ("check-in", "14:00:00")]:
                attendance.reset_buffer()
                with patch.object(db, "now_str", return_value=clock):
                    attendance.record_scan(emp, intent=action)
            self.assertFalse(attendance.fetch_entry(emp, TODAY)["missing_checkout"])
        next_day = "2026-09-27"
        with patch.object(db, "today_str", return_value=next_day), patch.object(db, "now_str", return_value="09:00:00"):
            row = attendance.fetch_entry(emp, TODAY)
            self.assertTrue(row["missing_checkout"])
            self.assertIsNone(row["check_out"])
            self.assertEqual(row["hours"], 4)
            self.assertEqual(row["provisional_hours"], 4)
            self.assertEqual(row["credited_hours"], 8)
            self.assertEqual(attendance.scan_prompt(emp)["suggested_action"], "check-in")
            live = reports.live_sessions()
            self.assertEqual(live["employees"], 0)
            self.assertEqual(live["missing_checkout_count"], 1)
            attendance.reset_buffer()
            attendance.record_scan(emp, intent="check-in")
            self.assertEqual(attendance.scan_prompt(emp)["suggested_action"], "check-out")
            self.assertEqual(reports.live_sessions()["employees"], 1)
            self.assertEqual(attendance.summary(TODAY)["currently_checked_in"], 0)
            report = reports.range_report(TODAY, next_day, employee_id=emp)
            self.assertEqual(report["employees"][0]["credited_hours"], 8)
            self.assertEqual(report["employees"][0]["missing_checkouts"], 1)
        with patch.object(db, "_office_tz", return_value=None), patch.object(db, "today_str", return_value=next_day):
            corrected = corrections.close_missing_checkout(emp, TODAY, row["id"], "14:00:00", 2,
                                                            TODAY + "T16:00:00+00:00", "Verified departure")["attendance"]
        self.assertFalse(corrected["missing_checkout"])
        self.assertEqual(corrected["credited_hours"], 6)
        self.assertEqual(corrected["provisional_hours"], 0)

    def test_credit_never_reduces_verified_hours_or_creates_a_checkout(self):
        from backend import discrepancies
        for actual, expected in [(0, 7), (4, 7), (10, 10)]:
            row = discrepancies.decorate({"date": TODAY, "check_in": "09:00:00",
                                           "check_out": None, "hours": actual}, "2026-09-27", 7)
            self.assertEqual(row["credited_hours"], expected)
            self.assertEqual(row["hours"], actual)
            self.assertIsNone(row["check_out"])
        completed = discrepancies.decorate({"date": TODAY, "check_in": "09:00:00",
                                             "check_out": "12:00:00", "hours": 3}, "2026-09-27", 8)
        self.assertEqual(completed["credited_hours"], 3)
        self.assertFalse(completed["missing_checkout"])


class CorrectionTests(CategoryTestCase):
    def test_correction_closes_only_expected_session_and_audits(self):
        emp = add_employee("COR001", "Correction Test", "office")
        with patch.object(db, "today_str", return_value=TODAY), patch.object(db, "now_str", return_value="09:00:00"):
            first = attendance.record_scan(emp, intent="check-in")["attendance"]
        with patch.object(db, "_office_tz", return_value=None):
            result = corrections.close_missing_checkout(emp, TODAY, first["id"], "09:00:00", 1,
                                                         TODAY + "T17:00:00+00:00", "Verified departure")
            self.assertEqual(result["attendance"]["hours"], 8)
            self.assertEqual(result["attendance"]["sessions"][0]["checkout_source"], "manual-correction")
            with self.assertRaises(attendance.AttendanceError):
                corrections.close_missing_checkout(emp, TODAY, first["id"], "09:00:00", 1,
                                                    TODAY + "T18:00:00+00:00", "Repeated attempt")
        audit = [r for r in corrections.recent() if r["employee_id"] == emp]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["reason"], "Verified departure")


class OperationsTests(CategoryTestCase):
    def test_operation_results_keep_previous_success(self):
        with db.get_conn() as conn:
            conn.execute("DELETE FROM operations_sync")
        operations.run("excel", lambda: {"ok": True})
        first = operations.status()["excel"]
        self.assertEqual(first["status"], "success")
        self.assertTrue(first["last_success_at"])
        operations.run("excel", lambda: {"ok": False, "disabled": True})
        second = operations.status()["excel"]
        self.assertEqual(second["status"], "disabled")
        self.assertEqual(second["last_success_at"], first["last_success_at"])

    def test_operation_failures_do_not_report_success(self):
        def failure():
            raise RuntimeError("not uploaded")
        with self.assertRaises(RuntimeError):
            operations.run("backup", failure)
        self.assertEqual(operations.status()["backup"]["status"], "failed")


class ClientIdentityTests(unittest.TestCase):
    """The rate-limit key must be the real client, not the proxy or a spoof."""

    class _Request:
        def __init__(self, headers, peer="10.0.0.1"):
            self.headers = headers
            self.client = type("C", (), {"host": peer})()

    def test_uses_rightmost_forwarded_entry(self):
        req = self._Request({"x-forwarded-for": "203.0.113.9"})
        self.assertEqual(client_identity(req), "203.0.113.9")

    def test_spoofed_left_entries_are_ignored(self):
        req = self._Request({"x-forwarded-for": "1.2.3.4, 5.6.7.8, 198.51.100.7"})
        self.assertEqual(client_identity(req), "198.51.100.7")

    def test_whitespace_is_tolerated(self):
        req = self._Request({"x-forwarded-for": "1.2.3.4,  198.51.100.7  "})
        self.assertEqual(client_identity(req), "198.51.100.7")

    def test_falls_back_to_socket_peer_without_the_header(self):
        req = self._Request({}, peer="192.0.2.5")
        self.assertEqual(client_identity(req), "192.0.2.5")

    def test_blank_header_falls_back_to_peer(self):
        req = self._Request({"x-forwarded-for": "  ,  "}, peer="192.0.2.5")
        self.assertEqual(client_identity(req), "192.0.2.5")

    def test_different_clients_do_not_share_a_bucket(self):
        a = self._Request({"x-forwarded-for": "198.51.100.7"})
        b = self._Request({"x-forwarded-for": "198.51.100.8"})
        self.assertNotEqual(client_identity(a), client_identity(b))


if __name__ == "__main__":
    unittest.main()