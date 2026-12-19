import os
import sqlite3
import sys
import tempfile
import unittest

os.environ["HRC_TEST_FAST_HASH"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hrconnect import create_app  # noqa: E402
from hrconnect.db import connect  # noqa: E402
from hrconnect.seed import seed_dev_users, DEV_PASSWORD  # noqa: E402

H = {"X-Requested-With": "HRConnect"}


def candidate_values(**over):
    v = {"candidate_name": "Test Candidate", "mobile_number": "+91 98765 43210", "email_id": "test.cand@example.com",
         "date_of_joining": "2026-12-20", "offered_designation": "Analyst", "department": "IT",
         "highest_qualification": "Graduate", "offered_annual_ctc": 600000, "current_annual_ctc": 500000,
         "naps_nats": "No", "business_head": "Business Head 1", "reporting_manager_1": "Manager A",
         "mode_of_work": "Hybrid", "bgv_required": "No"}
    v.update(over)
    return v


class Base(unittest.TestCase):
    extra_config = {}

    def fresh_target(self):
        url = os.environ.get("HRC_TEST_PG_URL")   # run the same suite on PostgreSQL
        if not url:
            return os.path.join(tempfile.mkdtemp(), "t.db")
        db = connect(url)
        db.execute("DROP SCHEMA public CASCADE"); db.execute("CREATE SCHEMA public"); db.commit(); db.close()
        return url

    def setUp(self):
        self.target = self.fresh_target()
        self.app = create_app({"DATABASE": self.target, "TESTING": True, "SECRET_KEY": "x", **self.extra_config})
        with self.app.app_context():
            db = connect(self.target)
            self.seed_users(db)
            db.close()
        self.clients = {}

    def seed_users(self, db):
        seed_dev_users(db)

    def as_(self, username):
        if username not in self.clients:
            c = self.app.test_client()
            r = c.post("/api/login", json={"username": username, "password": DEV_PASSWORD}, headers=H)
            self.assertEqual(r.status_code, 200, r.get_json())
            self.clients[username] = c
        return self.clients[username]

    def call(self, user, method, url, **kw):
        return getattr(self.as_(user), method)(url, headers=H, **kw)

    def new_candidate(self, user="recruiter1", **over):
        r = self.call(user, "post", "/api/candidates", json={"values": candidate_values(**over)})
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["id"]

    def raw(self, sql, args=()):
        db = connect(self.target)
        try:
            cur = db.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            db.commit()
            return rows
        finally:
            db.close()


class Phase1(Base):
    def test_login_logout_and_session(self):
        c = self.app.test_client()
        self.assertFalse(c.get("/api/me").get_json()["loggedIn"])
        self.assertEqual(c.post("/api/login", json={"username": "admin", "password": "bad"}, headers=H).status_code, 401)
        r = c.post("/api/login", json={"username": "admin", "password": DEV_PASSWORD}, headers=H)
        self.assertEqual(r.get_json()["user"]["role"], "super_admin")
        c.post("/api/logout", headers=H)
        self.assertFalse(c.get("/api/me").get_json()["loggedIn"])

    def test_lockout_after_five_failures(self):
        c = self.app.test_client()
        for _ in range(5):
            c.post("/api/login", json={"username": "hrhead", "password": "wrong"}, headers=H)
        r = c.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H)
        self.assertEqual(r.status_code, 423)

    def test_csrf_header_required(self):
        r = self.app.test_client().post("/api/login", json={"username": "admin", "password": DEV_PASSWORD})
        self.assertEqual(r.status_code, 403)

    def test_passwords_are_hashed(self):
        rows = self.raw("SELECT password_hash FROM users")
        self.assertTrue(all(r["password_hash"].startswith(("scrypt:", "pbkdf2:")) and DEV_PASSWORD not in r["password_hash"] for r in rows))

    def test_backend_blocks_unauthorised_api_calls(self):
        self.assertEqual(self.call("recruiter1", "get", "/api/users").status_code, 403)
        self.assertEqual(self.call("itassoc1", "post", "/api/candidates", json={"values": candidate_values()}).status_code, 403)
        self.assertEqual(self.app.test_client().get("/api/candidates").status_code, 401)

    def test_user_management_and_guards(self):
        r = self.call("admin", "post", "/api/users", json={"username": "newrec", "full_name": "New Rec",
                      "email": "newrec@example.test", "role_key": "hr_recruiter", "password": "weak"})
        self.assertEqual(r.status_code, 400)
        r = self.call("admin", "post", "/api/users", json={"username": "newrec", "full_name": "New Rec",
                      "email": "newrec@example.test", "role_key": "hr_recruiter", "password": "Strong#Pass123"})
        self.assertEqual(r.status_code, 201)
        uid = r.get_json()["id"]
        admin_id = self.call("admin", "get", "/api/me").get_json()["user"]["id"]
        self.assertEqual(self.call("admin", "put", f"/api/users/{admin_id}", json={"is_active": False}).status_code, 400)
        self.assertEqual(self.call("admin", "put", f"/api/users/{uid}", json={"is_active": False}).status_code, 200)
        r = self.app.test_client().post("/api/login", json={"username": "newrec", "password": "Strong#Pass123"}, headers=H)
        self.assertEqual(r.status_code, 401)

    def test_deactivated_user_session_stops_working(self):
        self.as_("recruiter2")
        rid = self.call("recruiter2", "get", "/api/me").get_json()["user"]["id"]
        self.call("admin", "put", f"/api/users/{rid}", json={"is_active": False})
        self.assertFalse(self.call("recruiter2", "get", "/api/me").get_json()["loggedIn"])

    def test_19_super_admin_changes_module_permissions(self):
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates").status_code, 200)
        perms = self.call("admin", "get", "/api/roles/hr_recruiter/permissions").get_json()["permissions"]
        perms["candidates"] = [a for a in perms["candidates"] if a != "view"]
        self.assertEqual(self.call("admin", "put", "/api/roles/hr_recruiter/permissions", json={"permissions": perms}).status_code, 200)
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates").status_code, 403)
        nav = [m["key"] for m in self.call("recruiter1", "get", "/api/me").get_json()["nav"]]
        self.assertNotIn("candidates", nav)

    def test_user_level_override(self):
        uid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.assertEqual(self.call("itassoc1", "get", "/api/users").status_code, 403)
        self.call("admin", "put", f"/api/users/{uid}/permissions",
                  json={"overrides": [{"module": "users", "action": "view", "allowed": True}]})
        self.assertEqual(self.call("itassoc1", "get", "/api/users").status_code, 200)

    def test_only_super_admin_can_edit_permissions(self):
        r = self.call("hrhead", "put", "/api/roles/it_admin/permissions", json={"permissions": {}})
        self.assertEqual(r.status_code, 403)

    def test_18_hr_head_cannot_read_super_admin_audit(self):
        self.assertEqual(self.call("hrhead", "get", "/api/audit").status_code, 403)
        self.assertEqual(self.call("admin", "get", "/api/audit").status_code, 200)

    def test_history_tables_are_immutable(self):
        cid = self.new_candidate()
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        self.call("admin", "put", "/api/config/duplicate_check", json={"value": {"enabled": True, "fields": ["email"]}})
        for table in ("candidate_activity", "audit_log", "approval_records"):
            self.assertTrue(self.raw(f"SELECT 1 FROM {table}"), table)
        for sql in ("UPDATE candidate_activity SET activity='x'", "DELETE FROM candidate_activity",
                    "UPDATE audit_log SET action='x'", "DELETE FROM audit_log",
                    "UPDATE approval_records SET remarks='x'", "DELETE FROM approval_records"):
            with self.assertRaises(Exception):
                self.raw(sql)


class Phase2(Base):
    def test_1_recruiter_creates_candidate_hr_head_notified(self):
        cid = self.new_candidate()
        d = self.call("recruiter1", "get", f"/api/candidates/{cid}").get_json()
        self.assertEqual(d["candidate"]["status"], "pending_approval")
        self.assertTrue(d["candidate"]["code"].startswith("HRC-"))
        n = self.call("hrhead", "get", "/api/notifications").get_json()
        self.assertEqual(n["unread"], 1)
        self.assertEqual(self.call("hrhead", "get", "/api/approvals").get_json()["total"], 1)
        acts = self.call("recruiter1", "get", f"/api/candidates/{cid}/activity").get_json()["items"]
        self.assertEqual(acts[0]["activity"], "Candidate Created")

    def test_calculations(self):
        cid = self.new_candidate()
        v = self.call("hrhead", "get", f"/api/candidates/{cid}").get_json()["values"]
        self.assertEqual(v["offered_monthly_ctc"], 50000.0)
        self.assertEqual(v["hike_percentage"], 20.0)
        cid2 = self.new_candidate(email_id="b@example.com", mobile_number="9000000001", current_annual_ctc="", hike_percentage=15)
        v = self.call("hrhead", "get", f"/api/candidates/{cid2}").get_json()["values"]
        self.assertEqual(v["hike_percentage"], 15.0)

    def test_validation_and_conditional_fields(self):
        r = self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(email_id="nope")})
        self.assertEqual(r.status_code, 422)
        self.assertIn("email_id", r.get_json()["fields"])
        r = self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(naps_nats="Yes")})
        self.assertIn("naps_nats_details", r.get_json()["fields"])
        cid = self.new_candidate(email_id="c@example.com", mobile_number="9000000002", naps_nats="No",
                                 naps_nats_details="should be dropped")
        v = self.call("hrhead", "get", f"/api/candidates/{cid}").get_json()["values"]
        self.assertNotIn("naps_nats_details", v)

    def test_duplicate_warning(self):
        self.new_candidate()
        r = self.call("recruiter2", "post", "/api/candidates", json={"values": candidate_values()})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(r.get_json()["duplicates"]), 1)
        r = self.call("recruiter2", "post", "/api/candidates", json={"values": candidate_values(), "confirm_duplicate": True})
        self.assertEqual(r.status_code, 201)

    def test_2_reject_needs_remarks(self):
        cid = self.new_candidate()
        r = self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "reject"})
        self.assertEqual(r.status_code, 422)
        r = self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "reject", "remarks": "Budget"})
        self.assertEqual(r.status_code, 200)
        d = self.call("recruiter1", "get", f"/api/candidates/{cid}").get_json()
        self.assertEqual(d["candidate"]["status"], "rejected")
        self.assertEqual(d["approvals"][0]["remarks"], "Budget")
        self.assertEqual(self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"}).status_code, 409)

    def test_3_send_back_edit_resubmit_approve(self):
        cid = self.new_candidate()
        self.assertEqual(self.call("recruiter1", "put", f"/api/candidates/{cid}", json={"values": {}}).status_code, 403)  # locked while pending
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "send_back", "remarks": "Fix CTC"})
        self.assertEqual(self.call("recruiter1", "get", "/api/notifications").get_json()["unread"], 1)
        r = self.call("recruiter1", "put", f"/api/candidates/{cid}", json={"values": candidate_values(offered_annual_ctc=650000)})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.call("recruiter1", "post", f"/api/candidates/{cid}/resubmit").status_code, 200)
        acts = [a["activity"] for a in self.call("hrhead", "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
        self.assertIn("Offered Annual CTC Updated", acts)
        self.assertIn("Candidate Resubmitted", acts)
        self.assertEqual(self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"}).status_code, 200)
        self.assertEqual(self.call("recruiter1", "get", f"/api/candidates/{cid}").get_json()["candidate"]["status"], "approved")

    def test_only_approvers_can_decide(self):
        cid = self.new_candidate()
        for u in ("recruiter1", "hradmin1", "itadmin"):
            self.assertEqual(self.call(u, "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"}).status_code, 403)

    def test_22_recruiter_cannot_see_or_edit_others_candidates(self):
        cid = self.new_candidate(user="recruiter1")
        self.assertEqual(self.call("recruiter2", "get", f"/api/candidates/{cid}").status_code, 404)
        self.assertEqual(self.call("recruiter2", "put", f"/api/candidates/{cid}", json={"values": {}}).status_code, 404)
        self.assertEqual(self.call("recruiter2", "get", "/api/candidates").get_json()["total"], 0)
        uid = self.call("recruiter2", "get", "/api/me").get_json()["user"]["id"]
        self.call("admin", "put", f"/api/users/{uid}/permissions", json={"overrides": [
            {"module": "candidates", "action": "view_all", "allowed": True}, {"module": "candidates", "action": "edit_all", "allowed": True}]})
        self.assertEqual(self.call("recruiter2", "put", f"/api/candidates/{cid}", json={"values": candidate_values(offered_designation="Lead")}).status_code, 200)

    def test_17_it_cannot_see_ctc_or_unapproved_candidates(self):
        cid = self.new_candidate()
        self.assertEqual(self.call("itassoc1", "get", f"/api/candidates/{cid}").status_code, 404)  # not yet approved
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        d = self.call("itassoc1", "get", f"/api/candidates/{cid}").get_json()
        self.assertNotIn("offered_annual_ctc", d["values"])
        self.assertNotIn("current_annual_ctc", d["values"])
        self.assertNotIn("offered_monthly_ctc", d["values"])
        self.assertNotIn("offered_annual_ctc", [f["field_key"] for f in d["fields"]])
        self.assertIn("department", d["values"])
        acts = self.call("itassoc1", "get", f"/api/candidates/{cid}/activity").get_json()["items"]
        self.assertTrue(acts)
        form = self.call("itassoc1", "get", "/api/form/candidate").get_json()["fields"]
        self.assertNotIn("offered_annual_ctc", [f["field_key"] for f in form])

    def test_18_confidential_activity_hidden_from_hr_head(self):
        cid = self.new_candidate()
        self.assertEqual(self.call("admin", "post", f"/api/candidates/{cid}/confidential-note", json={"note": "Private"}).status_code, 201)
        self.assertEqual(self.call("hrhead", "post", f"/api/candidates/{cid}/confidential-note", json={"note": "x"}).status_code, 403)
        hr = [a["activity"] for a in self.call("hrhead", "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
        sa = [a["activity"] for a in self.call("admin", "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
        self.assertNotIn("Confidential Super Admin Note", hr)
        self.assertIn("Confidential Super Admin Note", sa)

    def test_20_21_form_versioning(self):
        cid = self.new_candidate()
        form = self.call("admin", "get", "/api/form/candidate").get_json()["fields"]
        fields = [{k: f[k] for k in ("field_key", "label", "field_type", "section", "is_required", "options",
                                      "condition", "validation", "view_roles", "edit_roles", "is_active")} for f in form]
        fields.append({"field_key": "referral_code", "label": "Referral Code", "field_type": "text",
                       "section": "Basic Details", "is_required": True})
        r = self.call("admin", "put", "/api/form/candidate", json={"fields": fields})
        self.assertEqual(r.status_code, 201, r.get_json())
        r = self.call("recruiter1", "post", "/api/candidates",
                      json={"values": candidate_values(email_id="n@example.com", mobile_number="9000000003")})
        self.assertEqual(r.status_code, 422)
        self.assertIn("referral_code", r.get_json()["fields"])
        d = self.call("hrhead", "get", f"/api/candidates/{cid}").get_json()
        self.assertEqual(d["values"]["offered_annual_ctc"], 600000.0)  # old data intact
        # removing a field keeps its stored value
        fields = [f for f in fields if f["field_key"] != "highest_qualification"]
        self.assertEqual(self.call("admin", "put", "/api/form/candidate", json={"fields": fields}).status_code, 201)
        legacy = self.call("admin", "get", f"/api/candidates/{cid}").get_json()["legacy"]
        self.assertIn("highest_qualification", [x["key"] for x in legacy])
        # system fields cannot be removed; non-super cannot edit forms
        no_sys = [f for f in fields if f["field_key"] != "email_id"]
        self.assertEqual(self.call("admin", "put", "/api/form/candidate", json={"fields": no_sys}).status_code, 400)
        self.assertEqual(self.call("hrhead", "put", "/api/form/candidate", json={"fields": fields}).status_code, 403)

    def test_search_filter_pagination_and_dashboard(self):
        for i in range(4):
            self.new_candidate(email_id=f"p{i}@example.com", mobile_number=f"90000001{i}0", candidate_name=f"Person {i}")
        r = self.call("recruiter1", "get", "/api/candidates?per_page=2&page=2&sort=name&dir=asc").get_json()
        self.assertEqual((r["total"], len(r["items"])), (4, 2))
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates?q=Person 3").get_json()["total"], 1)
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates?q=%25").get_json()["total"], 0)  # wildcard escaped
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates?q=x'; DROP TABLE candidates;--").get_json()["total"], 0)
        cards = {c["key"]: c["count"] for c in self.call("hrhead", "get", "/api/dashboard").get_json()["cards"]}
        self.assertEqual((cards["total"], cards["pending_approval"]), (4, 4))

    def test_notifications_read(self):
        self.new_candidate()
        n = self.call("hrhead", "get", "/api/notifications").get_json()
        self.call("hrhead", "post", f"/api/notifications/{n['items'][0]['id']}/read")
        self.assertEqual(self.call("hrhead", "get", "/api/notifications").get_json()["unread"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
