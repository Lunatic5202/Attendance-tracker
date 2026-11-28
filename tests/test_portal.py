"""Read-only portal authentication and record scoping."""

import base64
import os
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend import main


def b64url(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class PortalTests(unittest.TestCase):
    origin = "https://tracker.example.test"
    status = "/api/portal/status"
    profile = "/api/portal/employees/EMP001/profile"
    records = "/api/portal/employees/EMP001/attendance"

    def setUp(self):
        self.private_key = Ed25519PrivateKey.generate()
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        config = patch.dict(
            os.environ,
            {
                "ATTENDANCE_PORTAL_ORIGIN": self.origin,
                "ATTENDANCE_PORTAL_PUBLIC_KEY": b64url(self.private_key.public_key().public_bytes_raw()),
            },
        )
        config.start()
        self.addCleanup(config.stop)

    def headers(self, path, skew=0):
        timestamp = str(int(time.time()) + skew)
        message = f"bt-attendance-portal/v1\nGET\n{self.origin}\n{path}\n{timestamp}".encode()
        return {
            "X-BT-Portal-Timestamp": timestamp,
            "X-BT-Portal-Signature": b64url(self.private_key.sign(message)),
        }

    def test_signature_is_required_and_bound_to_path_origin_and_time(self):
        self.assertEqual(self.client.get(self.status).status_code, 401)
        self.assertEqual(self.client.get(self.status, headers=self.headers(self.profile)).status_code, 401)
        self.assertEqual(self.client.get(self.status, headers=self.headers(self.status, skew=-60)).status_code, 401)
        self.assertEqual(self.client.get(self.status + "?employee_id=EMP001", headers=self.headers(self.status)).status_code, 401)
        with patch.dict(os.environ, {"ATTENDANCE_PORTAL_ORIGIN": "https://wrong.example.test"}):
            self.assertEqual(self.client.get(self.status, headers=self.headers(self.status)).status_code, 401)
        self.assertEqual(self.client.get(self.status, headers=self.headers(self.status)).json(), {"status": "ok"})
        with patch.dict(os.environ, {"ATTENDANCE_PORTAL_PUBLIC_KEY": ""}):
            self.assertEqual(self.client.get(self.status, headers=self.headers(self.status)).status_code, 503)

    def test_profiles_and_history_expose_only_selected_fields(self):
        employee = {"id": "EMP001", "is_active": 1, "name": "Test", "department": "Office",
                    "category": "office", "email": "test@example.test", "phone": "private"}
        with patch.object(main.store, "get_employee", return_value=employee):
            profile = self.client.get(self.profile, headers=self.headers(self.profile))
            self.assertEqual(profile.status_code, 200)
            self.assertEqual(profile.headers["cache-control"], "no-store")
            self.assertEqual(set(profile.json()), {"id", "name", "department", "category", "is_active"})
            with patch.object(main.attendance, "get_by_employee", return_value=[
                {"date": "2026-11-28", "internal": "private", "sessions": [{"check_in": "09:00", "internal": "private"}]}
            ]) as office, patch.object(main.attendance, "get_visits_by_employee", return_value=[
                {"date": "2026-11-28", "visited_at": "10:00", "internal": "private"}
            ]) as visits:
                response = self.client.get(self.records, headers=self.headers(self.records))
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("private", response.text)
                self.assertEqual(set(response.json()), {"office", "visits"})
                office.assert_called_once_with("EMP001")
                visits.assert_called_once_with("EMP001")
        with patch.object(main.store, "get_employee", return_value={"is_active": 0}):
            self.assertEqual(self.client.get(self.records, headers=self.headers(self.records)).status_code, 404)
