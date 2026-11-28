"""Company sign-in, employee access and protected payroll on Render."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import database, main, web_portal_auth as auth, web_portal_storage as storage

ORIGIN = auth.DEFAULT_ORIGIN
DIRECTORY_IDS = [
    "f9302aa2-ef9f-4baa-8e89-432358977e10",
    "1bcd65f0-b803-499d-9a60-cc762f210a30",
]
CLIENT = "61ef33e4-dcc2-4a37-ad49-2b2e6b4b7bd7"


class WorkPortalTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", str(Path(tmp) / "portal.db")))
        self.enterContext(patch.object(database, "DATABASE_URL", ""))
        self.enterContext(patch.dict(os.environ, {
            "PORTAL_ENTRA_CLIENT_ID": CLIENT, "PORTAL_ENTRA_CLIENT_SECRET": "test-only",
            "PORTAL_ORIGIN": ORIGIN, "PORTAL_HR_EMAIL": "intern@btprojects.co.in",
        }))
        main.store.init()
        storage.init()
        for employee_id in ("EMP001", "EMP002"):
            main.store.insert_employee({
                "id": employee_id, "name": employee_id, "department": "Projects", "role": "",
                "email": "", "phone": "", "category": "office", "created_at": "",
            })
        self.client = TestClient(main.app, base_url=ORIGIN)
        self.addCleanup(self.client.close)
        self.origin_headers = {"Origin": ORIGIN}

    def sign_in(self, directory_id, email, user_type="Member"):
        flow = {"auth_uri": "https://login.microsoftonline.com/authorize", "state": "test-state"}
        with patch.object(auth, "app") as microsoft, patch.object(auth.requests, "get") as graph:
            microsoft.return_value.initiate_auth_code_flow.return_value = flow
            microsoft.return_value.acquire_token_by_auth_code_flow.return_value = {
                "id_token_claims": {"tid": auth.TENANT, "iss": auth.AUTHORITY+"/v2.0", "aud": CLIENT, "oid": directory_id},
                "access_token": "test-access-token",
            }
            graph.return_value.status_code = 200
            graph.return_value.json.return_value = {"id": directory_id, "mail": email, "userType": user_type}
            login = self.client.get("/portal/login", follow_redirects=False)
            self.assertIn("SameSite=none", login.headers["set-cookie"])
            response = self.client.post(
                "/portal/auth/callback", data={"state": flow["state"], "code": "test-code"},
                follow_redirects=False,
            )
            self.assertEqual(response.status_code, 303)
            return response

    def test_work_identity_and_single_use_callback(self):
        self.assertEqual(self.client.get("/portal/api/me").status_code, 401)
        for email, user_type in (
            ("intern@gmail.com", "Member"), ("intern@btprojects.co.in.example", "Member"),
            ("intern@btprojects.co.in", "Guest"),
        ):
            self.assertEqual(self.sign_in(DIRECTORY_IDS[0], email, user_type).headers["location"],
                             "/portal/?signin=company")
        response = self.sign_in(DIRECTORY_IDS[0], "INTERN@btprojects.co.in")
        self.assertEqual(response.headers["location"], "/portal/")
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(self.client.get("/portal/api/me").json()["admin"], True)
        self.assertEqual(self.client.post("/portal/auth/callback", data={"state": "test-state"},
                                          follow_redirects=False).headers["location"], "/portal/?signin=failed")
        self.assertEqual(self.client.post("/portal/api/logout", json={}).status_code, 403)
        self.assertEqual(self.client.post("/portal/api/logout", json={}, headers=self.origin_headers).status_code, 200)
        self.assertEqual(self.client.get("/portal/api/me").status_code, 401)

    def test_payroll_and_attendance_are_linked_and_suspension_revokes_access(self):
        self.sign_in(DIRECTORY_IDS[0], "intern@btprojects.co.in")
        invalid = self.client.post("/portal/api/admin/invite", headers=self.origin_headers,
                                   json={"employee_id": "EMP001", "email": "member@example.test"})
        self.assertEqual(invalid.status_code, 400)
        invite = self.client.post("/portal/api/admin/invite", headers=self.origin_headers,
                                  json={"employee_id": "EMP001", "email": "member@btprojects.co.in"})
        code = invite.json()["code"]
        self.assertEqual(self.client.post("/portal/api/admin/slips", headers=self.origin_headers,
            json={"employee_id": "EMP001", "period": "2026-11", "earnings": 3100000, "deductions": 100000}).status_code, 200)
        self.assertTrue(storage.first("SELECT payroll FROM portal_slips")["payroll"].startswith("v1:"))
        audit = self.client.get("/portal/api/admin/audit").json()
        self.assertEqual({record["action"] for record in audit}, {"invite_issued", "slip_published"})
        for item in audit:
            self.assertEqual(set(item), {"actor_email", "action", "employee_id", "occurred_at"})
            self.assertEqual(item["actor_email"], "intern@btprojects.co.in")
        suspended = self.client.patch("/portal/api/admin/access", headers=self.origin_headers,
                                      json={"employee_id": "EMP002", "suspended": True})
        self.assertEqual(suspended.status_code, 404)
        self.assertEqual(len(self.client.get("/portal/api/admin/audit").json()), 2)
        self.assertEqual(self.client.post("/portal/api/activate", headers=self.origin_headers, json={"code": code}).status_code, 400)
        self.sign_in(DIRECTORY_IDS[1], "member@btprojects.co.in")
        self.assertEqual(self.client.get("/portal/api/admin/employees").status_code, 403)
        self.assertEqual(self.client.get("/portal/api/admin/audit").status_code, 403)
        self.assertEqual(self.client.post("/portal/api/activate", headers=self.origin_headers, json={"code": code}).status_code, 200)
        with patch.object(main.attendance, "get_by_employee", return_value=[]) as tracker:
            self.assertEqual(self.client.get("/portal/api/attendance?employee_id=EMP002").status_code, 200)
            tracker.assert_called_once_with("EMP001")
        self.assertEqual(self.client.get("/portal/api/slips").json()[0]["earnings"], 3100000)
        storage.write("UPDATE portal_accounts SET suspended=1 WHERE employee_id=?", "EMP001")
        self.assertEqual(self.client.get("/portal/api/slips").status_code, 403)
        self.sign_in(DIRECTORY_IDS[0], "intern@btprojects.co.in")
        for suspended in (True, False):
            changed = self.client.patch("/portal/api/admin/access", headers=self.origin_headers,
                                       json={"employee_id": "EMP001", "suspended": suspended})
            self.assertEqual(changed.status_code, 200)
        self.assertEqual({item["action"] for item in self.client.get("/portal/api/admin/audit").json()},
                         {"invite_issued", "slip_published", "access_suspended", "access_restored"})
