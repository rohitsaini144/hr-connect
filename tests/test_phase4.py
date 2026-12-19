import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase1_2 import Base, candidate_values  # noqa: E402


class Phase4(Base):
    def approved(self, user="recruiter1", **over):
        cid = self.new_candidate(user, **over)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        return cid

    def code(self, cid, code="emp-1001", user="hradmin1", **kw):
        return self.call(user, "post", f"/api/candidates/{cid}/employee-code", json={"employee_code": code, **kw})

    def email_task(self, user="itadmin"):
        return self.call(user, "get", "/api/email-tasks").get_json()["items"]

    # ---- employee code ----
    def test_7_code_entry_rules_and_email_task_created(self):
        cid = self.new_candidate()
        self.assertEqual(self.code(cid).status_code, 409)                      # not approved yet
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        for u in ("recruiter1", "hrhead", "itadmin", "itassoc1"):
            self.assertEqual(self.code(cid, user=u).status_code, 403, u)
        self.assertEqual(self.code(cid, code="a b").status_code, 422)
        r = self.code(cid, code="emp-1001", actual_doj="2026-12-21")
        self.assertEqual(r.status_code, 201, r.get_json())
        t = self.email_task()
        self.assertEqual((len(t), t[0]["status"], t[0]["employee_code"]), (1, "pending", "EMP-1001"))
        titles = [n["title"] for n in self.call("itadmin", "get", "/api/notifications").get_json()["items"]]
        self.assertIn("Email creation pending", titles)
        acts = [a["activity"] for a in self.call("hradmin1", "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
        self.assertIn("Employee Code Entered", acts)

    def test_code_must_be_unique(self):
        a = self.approved()
        b = self.approved(email_id="b@example.com", mobile_number="9000000011")
        self.assertEqual(self.code(a, "EMP-7").status_code, 201)
        r = self.code(b, "emp-7")
        self.assertEqual(r.status_code, 409)
        self.assertIn("employee_code", r.get_json()["fields"])

    def test_correction_keeps_history_and_one_active_record(self):
        cid = self.approved()
        self.code(cid, "EMP-1")
        self.assertEqual(self.code(cid, "EMP-1").status_code, 409)             # no change
        self.assertEqual(self.code(cid, "EMP-2").status_code, 201)
        rows = self.raw("SELECT employee_code, is_active FROM employee_records ORDER BY id")
        self.assertEqual([(r["employee_code"], r["is_active"]) for r in rows], [("EMP-1", 0), ("EMP-2", 1)])
        self.assertEqual(len(self.raw("SELECT 1 FROM email_creation_records")), 1)
        self.assertEqual(self.email_task()[0]["employee_code"], "EMP-2")
        self.assertEqual(self.code(self.approved(email_id="c@example.com", mobile_number="9000000012"), "EMP-1").status_code, 201)  # freed code

    # ---- email creation ----
    def test_8_9_email_flow_assignment_and_history(self):
        cid = self.approved()
        self.code(cid, "EMP-10")
        task = self.email_task()[0]
        self.assertEqual(self.email_task("itassoc1"), [])                       # not assigned yet
        aid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.assertEqual(self.call("itassoc1", "post", "/api/email-tasks/assign", json={"task_ids": [task["id"]], "assignee_id": aid}).status_code, 403)
        self.assertEqual(self.call("itadmin", "post", "/api/email-tasks/assign", json={"task_ids": [task["id"]], "assignee_id": aid}).get_json()["updated"], 1)
        self.assertEqual(len(self.email_task("itassoc1")), 1)
        u = lambda **kw: self.call("itassoc1", "put", f"/api/email-tasks/{task['id']}", json=kw)  # noqa: E731
        self.assertEqual(u(status="created").status_code, 422)                  # needs the ID
        self.assertEqual(u(official_email="not-an-email").status_code, 422)
        self.assertEqual(u(status="in_progress", remarks="Working").status_code, 200)
        self.assertEqual(u(official_email="Asha.Rao@Company.com").status_code, 200)
        t = self.email_task("itassoc1")[0]
        self.assertEqual((t["status"], t["official_email"], t["created_by"]), ("created", "asha.rao@company.com", "Isha IT Associate"))
        self.assertTrue(t["created_date"])
        # HR sees the latest status
        e = self.call("hradmin1", "get", f"/api/candidates/{cid}/employee").get_json()
        self.assertEqual((e["email"]["status"], e["email"]["official_email"]), ("created", "asha.rao@company.com"))
        row = self.call("hradmin1", "get", "/api/onboarding").get_json()["items"][0]
        self.assertEqual((row["employee_code"], row["email_status"]), ("EMP-10", "created"))
        self.assertIn("Official email created", [n["title"] for n in self.call("recruiter1", "get", "/api/notifications").get_json()["items"]])
        # 9: modification is recorded with previous and new values
        self.assertEqual(u(official_email="asha.r@company.com").status_code, 200)
        acts = self.call("hradmin1", "get", f"/api/candidates/{cid}/activity").get_json()["items"]
        mod = [a for a in acts if a["activity"] == "Official Email ID Modified"]
        self.assertEqual((mod[0]["previous_value"], mod[0]["new_value"]), ("asha.rao@company.com", "asha.r@company.com"))
        self.assertEqual(u(status="pending").status_code, 409)                  # cannot go back
        self.assertEqual(u(official_email="").status_code, 422)                 # cannot blank a created ID

    def test_email_id_unique_and_scoping(self):
        a, b = self.approved(), self.approved(email_id="b@example.com", mobile_number="9000000013")
        self.code(a, "EMP-21"); self.code(b, "EMP-22")
        ids = [t["id"] for t in self.email_task()]
        self.assertEqual(self.call("itadmin", "put", f"/api/email-tasks/{ids[0]}", json={"official_email": "x@company.com"}).status_code, 200)
        r = self.call("itadmin", "put", f"/api/email-tasks/{ids[1]}", json={"official_email": "X@company.com"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.call("recruiter1", "get", "/api/email-tasks").status_code, 403)
        self.assertEqual(self.call("hradmin1", "put", f"/api/email-tasks/{ids[1]}", json={"status": "in_progress"}).status_code, 403)
        self.assertEqual(self.call("recruiter2", "get", f"/api/candidates/{a}/employee").status_code, 404)

    # ---- DOJ ----
    def test_10_doj_change_history_notifications_and_sync(self):
        cid = self.approved()
        self.code(cid, "EMP-30")
        d = lambda user, **kw: self.call(user, "post", f"/api/candidates/{cid}/doj", json=kw)  # noqa: E731
        self.assertEqual(d("recruiter1", new_doj="2027-01-05").status_code, 422)            # reason needed
        self.assertEqual(d("recruiter1", new_doj="05-01-2027", reason="Notice period").status_code, 422)
        self.assertEqual(d("recruiter1", new_doj="2026-12-20", reason="same").status_code, 409)
        self.assertEqual(d("itassoc1", new_doj="2027-01-05", reason="x y z").status_code, 403)
        self.assertEqual(d("recruiter2", new_doj="2027-01-05", reason="x y z").status_code, 404)
        self.assertEqual(d("recruiter1", new_doj="2027-01-05", reason="Notice period extended").status_code, 200)
        self.assertEqual(self.call("hrhead", "get", f"/api/candidates/{cid}").get_json()["values"]["date_of_joining"], "2027-01-05")
        self.assertEqual(self.call("recruiter1", "get", "/api/candidates").get_json()["items"][0]["doj"], "2027-01-05")
        self.assertEqual(self.call("itadmin", "get", "/api/email-tasks").get_json()["items"][0]["doj"], "2027-01-05")  # task timeline follows
        for u in ("hrhead", "hradmin1", "itadmin"):
            self.assertIn("Date of joining changed", [n["title"] for n in self.call(u, "get", "/api/notifications").get_json()["items"]], u)
        self.assertEqual(d("hradmin1", new_doj="2027-01-10", reason="Client request").status_code, 200)
        h = self.call("hradmin1", "get", f"/api/candidates/{cid}/employee").get_json()["doj_history"]
        self.assertEqual([(x["previous_doj"], x["new_doj"]) for x in h], [("2026-12-20", "2027-01-05"), ("2027-01-05", "2027-01-10")])
        self.assertEqual(h[0]["reason"], "Notice period extended")
        hi = self.call("itadmin", "get", f"/api/candidates/{cid}/employee").get_json()["doj_history"]
        self.assertTrue(all(x["reason"] is None for x in hi))                                # reasons stay with HR
        with self.assertRaises(Exception):
            self.raw("UPDATE doj_change_history SET reason='x'")

    def test_doj_cannot_be_changed_silently_through_edit_after_approval(self):
        cid = self.approved()
        r = self.call("hradmin1", "put", f"/api/candidates/{cid}", json={"values": candidate_values(date_of_joining="2027-02-01")})
        self.assertEqual(r.status_code, 409)
        self.assertIn("date_of_joining", r.get_json()["fields"])
        pend = self.new_candidate(email_id="p@example.com", mobile_number="9000000014")      # before approval it is a normal edit
        self.assertEqual(self.call("hradmin1", "put", f"/api/candidates/{pend}", json={"values": candidate_values(email_id="p@example.com", mobile_number="9000000014", date_of_joining="2027-02-01")}).status_code, 200)

    # ---- lists and dashboard ----
    def test_onboarding_list_filters_scope_and_dashboard(self):
        a = self.approved()
        self.approved(email_id="b@example.com", mobile_number="9000000015")
        self.approved(user="recruiter2", email_id="c@example.com", mobile_number="9000000016")
        self.code(a, "EMP-40")
        g = lambda u, q="": self.call(u, "get", "/api/onboarding" + q).get_json()  # noqa: E731
        self.assertEqual(g("hradmin1")["total"], 3)
        self.assertEqual(g("hradmin1", "?code=pending")["total"], 2)
        self.assertEqual(g("hradmin1", "?code=entered")["items"][0]["employee_code"], "EMP-40")
        self.assertEqual(g("recruiter1")["total"], 2)                                         # own candidates only
        self.assertEqual(g("hradmin1", "?q=emp-40")["total"], 1)
        self.assertEqual(g("hradmin1", "?q=%25")["total"], 0)
        c = {x["key"]: x["count"] for x in self.call("hradmin1", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual((c["code_pending"], c["code_done"]), (2, 1))
        c = {x["key"]: x["count"] for x in self.call("itadmin", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual(c["email_pending"], 1)
        self.assertNotIn("600000", json.dumps(self.call("itadmin", "get", "/api/onboarding").get_json()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
