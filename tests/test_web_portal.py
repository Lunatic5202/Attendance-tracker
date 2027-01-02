"""Company sign-in, employee access and protected payroll on Render."""

import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import database, main, portal_recovery, web_portal_auth as auth, web_portal_storage as storage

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

    def link_member(self):
        """HR invites EMP001 and that employee links their account; returns signed in as them."""
        self.sign_in(DIRECTORY_IDS[0], "intern@btprojects.co.in")
        code = self.client.post("/portal/api/admin/invite", headers=self.origin_headers,
                                json={"employee_id": "EMP001", "email": "member@btprojects.co.in"}).json()["code"]
        self.sign_in(DIRECTORY_IDS[1], "member@btprojects.co.in")
        self.assertEqual(self.client.post("/portal/api/activate", headers=self.origin_headers,
                                          json={"code": code}).status_code, 200)

    def test_shared_pages_need_an_active_account_and_only_hr_can_change_them(self):
        shared = ("announcements", "links", "people")
        for page in shared:
            self.assertEqual(self.client.get("/portal/api/" + page).status_code, 401)
        self.sign_in(DIRECTORY_IDS[1], "member@btprojects.co.in")
        for page in (*shared, "details"):
            self.assertEqual(self.client.get("/portal/api/" + page).status_code, 403)
        self.link_member()
        for page in (*shared, "details"):
            self.assertEqual(self.client.get("/portal/api/" + page).status_code, 200)
        notice = {"title": "Holiday", "body": "Office closed."}
        form = {"title": "Leave form", "category": "Forms", "url": "https://files.example.test/leave"}
        for path, body in (("announcements", notice), ("links", form)):
            self.assertEqual(self.client.post("/portal/api/admin/" + path, headers=self.origin_headers,
                                              json=body).status_code, 403)
            self.assertEqual(self.client.delete("/portal/api/admin/" + path + "/any",
                                                headers=self.origin_headers).status_code, 403)
        self.assertEqual(self.client.get("/portal/api/admin/candidates").status_code, 403)
        storage.write("UPDATE portal_accounts SET suspended=1 WHERE employee_id=?", "EMP001")
        for page in (*shared, "details"):
            self.assertEqual(self.client.get("/portal/api/" + page).status_code, 403)

    def test_hr_posts_and_removes_notices_and_documents(self):
        self.sign_in(DIRECTORY_IDS[0], "intern@btprojects.co.in")
        post = lambda path, body: self.client.post("/portal/api/admin/" + path, headers=self.origin_headers, json=body)
        self.assertEqual(post("announcements", {"title": "First", "body": "One", "pinned": True}).status_code, 200)
        self.assertEqual(post("announcements", {"title": "Second", "body": "Two"}).status_code, 200)
        self.assertEqual(post("announcements", {"title": " ", "body": "Two"}).status_code, 400)
        notices = self.client.get("/portal/api/announcements").json()
        self.assertEqual([item["title"] for item in notices], ["First", "Second"])
        self.assertNotIn("author_email", notices[0])
        self.assertTrue(storage.first("SELECT body FROM portal_announcements")["body"].startswith("v1:"))

        good = {"title": "Leave form", "category": "Forms", "url": "https://files.example.test/a?b=c", "quick": True}
        self.assertEqual(post("links", good).status_code, 200)
        for url in ("http://files.example.test/", "javascript:alert(1)", "https://", "https://user@files.example.test/",
                    "https://files.example.test/a b", "https:\\\\files.example.test", "//files.example.test",
                    "https://files.example.test:port/", "https://files.example.test/" + "a" * 1000, 7, None):
            self.assertEqual(post("links", {**good, "url": url}).status_code, 400, url)
        self.assertEqual(post("links", {**good, "category": "Payroll"}).status_code, 400)
        stored = self.client.get("/portal/api/links").json()
        self.assertEqual([(item["url"], item["quick"]) for item in stored], [(good["url"], 1)])

        for path, item in (("announcements", notices[0]), ("links", stored[0])):
            target = f"/portal/api/admin/{path}/{item['id']}"
            self.assertEqual(self.client.delete(target).status_code, 403)
            self.assertEqual(self.client.delete(target, headers=self.origin_headers).status_code, 200)
            self.assertEqual(self.client.delete(target, headers=self.origin_headers).status_code, 404)
        self.assertEqual(len(self.client.get("/portal/api/announcements").json()), 1)
        self.assertEqual(self.client.get("/portal/api/links").json(), [])
        self.assertEqual({item["action"] for item in self.client.get("/portal/api/admin/audit").json()},
                         {"notice_posted", "notice_removed", "link_added", "link_removed"})

    def test_people_and_details_keep_phone_numbers_private(self):
        main.store.update_employee("EMP001", {"phone": main.security.encrypt_text("+91 90000 00042"),
                                              "email": main.security.encrypt_text("private@example.test")})
        main.store.update_employee("EMP002", {"phone": main.security.encrypt_text("9000000043")})
        self.link_member()
        listing = self.client.get("/portal/api/people")
        self.assertEqual({item["name"]: item["email"] for item in listing.json()},
                         {"EMP001": "member@btprojects.co.in", "EMP002": ""})
        for item in listing.json():
            self.assertEqual(set(item), {"name", "dept", "role", "email"})
        details = self.client.get("/portal/api/details")
        self.assertEqual(details.json()["phone_ending"], "0042")
        self.assertEqual(details.json()["email"], "member@btprojects.co.in")
        for response in (listing, details):
            for private in ("90000", "private@example.test"):
                self.assertNotIn(private, response.text)
        main.store.update_employee("EMP002", {"is_active": 0})
        self.assertEqual(len(self.client.get("/portal/api/people").json()), 1)

    def test_hr_sees_who_is_waiting_and_latest_slip_month_without_amounts(self):
        self.link_member()
        self.sign_in(DIRECTORY_IDS[0], "intern@btprojects.co.in")
        self.assertEqual(self.client.get("/portal/api/admin/candidates").json(),
                         [{"employee_id": "EMP002", "name": "EMP002"}])
        for period in ("2026-11", "2026-10"):
            self.client.post("/portal/api/admin/slips", headers=self.origin_headers,
                             json={"employee_id": "EMP001", "period": period, "earnings": 3100000, "deductions": 0})
        roster = self.client.get("/portal/api/admin/employees").json()
        self.assertEqual(roster[0]["last_slip"], "2026-11")
        self.assertEqual(set(roster[0]), {"employee_id", "linked", "suspended", "name", "last_slip"})

    def test_backups_from_before_notices_still_restore(self):
        tables = {table: [] for table in database.PORTAL_BACKUP_COLUMNS if table not in database.PORTAL_BACKUP_OPTIONAL}
        tables["portal_accounts"] = [{"employee_id": "EMP001", "directory_id": None,
                                      "email": "member@btprojects.co.in", "suspended": 0}]
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz") as archive:
            content = json.dumps(tables).encode()
            entry = tarfile.TarInfo("attendance-data.json")
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
        counts = portal_recovery.restore_archive(main.security.fernet().encrypt(payload.getvalue()))
        self.assertEqual((counts["portal_accounts"], counts["portal_announcements"], counts["portal_links"]), (1, 0, 0))
