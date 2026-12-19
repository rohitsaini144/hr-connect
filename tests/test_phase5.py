import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase1_2 import Base, candidate_values  # noqa: E402


class Phase5(Base):
    # ---------- helpers ----------
    def approved(self, user="recruiter1", **over):
        over.setdefault("bgv_required", "Yes")
        cid = self.new_candidate(user, **over)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        return cid

    def finish_auto_work(self, cid, code="EMP-1"):
        """Employee code + email created + one asset provided: everything except the manual HR activities."""
        cats = self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]
        lap = next(c for c in cats if c["key"] == "mouse")
        self.call("recruiter1", "post", f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": lap["id"], "required": True}]})
        iid = self.call("itadmin", "get", f"/api/assets/items?candidate_id={cid}").get_json()["items"][0]["id"]
        self.call("itadmin", "put", f"/api/assets/items/{iid}", json={"status": "provided"})
        self.call("hradmin1", "post", f"/api/candidates/{cid}/employee-code", json={"employee_code": code})
        tid = self.call("itadmin", "get", "/api/email-tasks").get_json()["items"][-1]["id"]
        self.call("itadmin", "put", f"/api/email-tasks/{tid}", json={"official_email": f"{code.lower()}@company.com"})

    def tasks(self, cid, user="hradmin1"):
        d = self.call(user, "get", f"/api/candidates/{cid}/onboarding").get_json()
        return d, {t["key"]: t for t in d["tasks"]}

    def aid(self, cid, key):
        return self.tasks(cid)[1][key]["activity_id"]

    def mark(self, cid, key, user="hradmin1", status="completed"):
        return self.call(user, "put", f"/api/candidates/{cid}/onboarding/{self.aid(cid, key)}", json={"status": status})

    def complete_all_manual(self, cid):
        self.assertEqual(self.mark(cid, "induction").status_code, 200)
        self.assertEqual(self.mark(cid, "hr_one").status_code, 200)
        self.assertEqual(self.mark(cid, "talentrecruit", user="admin").status_code, 200)

    def bgv(self, cid, status, remarks=None, user="hrhead"):
        return self.call(user, "post", f"/api/candidates/{cid}/bgv", json={"status": status, "remarks": remarks})

    # ---------- checklist ----------
    def test_checklist_follows_the_real_work(self):
        cid = self.approved(bgv_required="No")
        d, t = self.tasks(cid)
        self.assertEqual(d["status"], "under_process")
        self.assertEqual(t["approval"]["status"], "completed")
        self.assertEqual(t["employee_code"]["status"], "pending")
        self.assertIn("Required Asset Allocation", d["pending"])
        self.assertEqual(t["bgv"]["status"], "not_applicable")                       # test 16
        self.finish_auto_work(cid)
        d, t = self.tasks(cid)
        self.assertEqual([t[k]["status"] for k in ("assets", "employee_code", "email")], ["completed"] * 3)
        self.assertEqual(sorted(d["pending"]), ["Employee Induction", "HR One Creation", "TalentRecruit Training"])

    def test_manual_activities_only_by_responsible_team(self):
        cid = self.approved()
        self.assertEqual(self.mark(cid, "induction", user="recruiter1").status_code, 403)
        self.assertEqual(self.mark(cid, "induction", user="itadmin").status_code, 403)
        self.assertEqual(self.mark(cid, "talentrecruit", user="hradmin1").status_code, 403)   # Super Admin only
        self.assertEqual(self.mark(cid, "talentrecruit", user="hrhead").status_code, 403)
        self.assertEqual(self.mark(cid, "email", user="hradmin1").status_code, 409)            # automatic
        self.assertEqual(self.mark(cid, "bgv", user="hrhead").status_code, 409)                # via BGV screen
        self.assertEqual(self.mark(cid, "induction").status_code, 200)
        self.assertEqual(self.mark(cid, "induction").status_code, 409)                         # no change

    # ---------- completion logic (brief tests 12-16) ----------
    def test_12_complete_with_bgv_pending(self):
        cid = self.approved()                                                                  # bgv_required = Yes, no result yet
        self.finish_auto_work(cid); self.complete_all_manual(cid)
        d, t = self.tasks(cid)
        self.assertEqual((d["status"], t["bgv"]["status"]), ("complete", "pending"))

    def test_13_complete_with_bgv_positive(self):
        cid = self.approved()
        self.finish_auto_work(cid); self.complete_all_manual(cid)
        self.assertEqual(self.bgv(cid, "positive").status_code, 200)
        d, t = self.tasks(cid)
        self.assertEqual((d["status"], t["bgv"]["status"]), ("complete", "completed"))
        self.assertEqual(self.call("hrhead", "get", f"/api/candidates/{cid}/bgv").get_json()["items"][0]["received_date"], date.today().isoformat())

    def test_14_negative_bgv_blocks_completion(self):
        cid = self.approved()
        self.finish_auto_work(cid)
        self.assertEqual(self.bgv(cid, "negative").status_code, 422)                           # remarks needed
        self.assertEqual(self.bgv(cid, "negative", "Fake degree").status_code, 200)
        self.complete_all_manual(cid)
        d, _ = self.tasks(cid)
        self.assertEqual(d["status"], "blocked")
        self.assertEqual(d["blocked_reason"], "Fake degree")

    def test_15_completed_then_negative_becomes_blocked_and_history_is_kept(self):
        cid = self.approved()
        self.finish_auto_work(cid); self.complete_all_manual(cid)
        self.assertEqual(self.tasks(cid)[0]["status"], "complete")
        self.assertEqual(self.bgv(cid, "negative", "Address mismatch").status_code, 200)
        self.assertEqual(self.tasks(cid)[0]["status"], "blocked")
        hist = [(r["previous_status"], r["status"]) for r in self.raw("SELECT * FROM onboarding_status_history WHERE candidate_id=? ORDER BY id", (cid,))]
        self.assertIn((None, "under_process"), hist)
        self.assertIn(("under_process", "complete"), hist)
        self.assertIn(("complete", "blocked"), hist)
        self.assertTrue(self.raw("SELECT completed_at FROM onboarding_state WHERE candidate_id=?", (cid,))[0]["completed_at"])  # earlier completion kept
        names = [n["title"] for n in self.call("hradmin1", "get", "/api/notifications").get_json()["items"]]
        self.assertIn("Onboarding blocked", names)
        self.assertEqual(self.bgv(cid, "positive").status_code, 200)                           # correction lifts the block
        self.assertEqual(self.tasks(cid)[0]["status"], "complete")
        self.assertEqual(len(self.call("hrhead", "get", f"/api/candidates/{cid}/bgv").get_json()["items"]), 2)

    def test_16_bgv_not_required(self):
        cid = self.approved(bgv_required="No")
        self.assertEqual(self.bgv(cid, "positive").status_code, 409)
        self.finish_auto_work(cid); self.complete_all_manual(cid)
        d, t = self.tasks(cid)
        self.assertEqual((d["status"], t["bgv"]["status"]), ("complete", "not_applicable"))

    def test_bgv_permissions_and_confidentiality_from_it(self):
        cid = self.approved()
        self.assertEqual(self.bgv(cid, "positive", user="hradmin1").status_code, 403)         # HR Head only
        self.assertEqual(self.bgv(cid, "positive", user="itadmin").status_code, 403)
        self.bgv(cid, "negative", "SECRET-BGV-NOTE")
        self.assertEqual(self.call("itadmin", "get", "/api/bgv").status_code, 403)
        tk = self.call("itadmin", "get", f"/api/candidates/{cid}/onboarding").get_json()
        self.assertNotIn("bgv", [t["key"] for t in tk["tasks"]])
        self.assertNotEqual(tk["status"], "blocked")                                           # IT must not learn the result
        blob = json.dumps([tk, self.call("itadmin", "get", f"/api/candidates/{cid}/activity").get_json(),
                           self.call("itadmin", "get", "/api/onboarding").get_json(), self.call("itadmin", "get", "/api/dashboard/employee").get_json()])
        self.assertNotIn("SECRET-BGV-NOTE", blob)
        self.assertNotIn("blocked", blob.lower().replace("blocked_reason", ""))
        self.assertIn("SECRET-BGV-NOTE", json.dumps(self.call("hrhead", "get", f"/api/candidates/{cid}/activity").get_json()))
        self.assertEqual(self.call("hrhead", "get", "/api/bgv?status=negative").get_json()["total"], 1)
        self.assertEqual(self.call("hrhead", "get", "/api/bgv?status=pending").get_json()["total"], 0)

    def test_onboarding_lists_by_category_with_pending_activities(self):
        a, b, c = self.approved(), self.approved(email_id="b@example.com", mobile_number="9000000021"), self.approved(email_id="c@example.com", mobile_number="9000000022")
        self.finish_auto_work(a); self.complete_all_manual(a)                                 # complete
        self.finish_auto_work(b, "EMP-2"); self.complete_all_manual(b); self.bgv(b, "negative", "x y z")   # blocked
        g = lambda q: self.call("hradmin1", "get", "/api/onboarding?state=" + q).get_json()   # noqa: E731
        self.assertEqual([i["id"] for i in g("complete")["items"]], [a])
        self.assertEqual([i["id"] for i in g("blocked")["items"]], [b])
        up = g("under_process")["items"]
        self.assertEqual([i["id"] for i in up], [c])
        self.assertIn("Employee Induction", up[0]["pending"])
        cards = {x["key"]: x["count"] for x in self.call("hradmin1", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual((cards["under_process"], cards["complete"]), (1, 1))
        cards = {x["key"]: x["count"] for x in self.call("hrhead", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual((cards["blocked"], cards["bgv_negative"]), (1, 1))

    def test_super_admin_adds_activity_and_completed_employees_reopen(self):
        cid = self.approved(bgv_required="No")
        self.finish_auto_work(cid); self.complete_all_manual(cid)
        self.assertEqual(self.tasks(cid)[0]["status"], "complete")
        self.assertEqual(self.call("hrhead", "post", "/api/onboarding-activities", json={"name": "Laptop Policy Sign-off", "responsible_roles": ["hr_admin"]}).status_code, 403)
        r = self.call("admin", "post", "/api/onboarding-activities", json={"name": "Laptop Policy Sign-off", "responsible_roles": ["hr_admin"]})
        self.assertEqual(r.status_code, 201)
        d, t = self.tasks(cid)
        self.assertEqual(d["status"], "under_process")
        self.assertEqual(d["pending"], ["Laptop Policy Sign-off"])
        self.assertEqual(self.mark(cid, "laptop_policy_sign_off").status_code, 200)
        self.assertEqual(self.tasks(cid)[0]["status"], "complete")
        self.call("admin", "put", f"/api/onboarding-activities/{r.get_json()['id']}", json={"is_mandatory": False})
        self.assertEqual(self.call("admin", "post", "/api/onboarding-activities", json={"name": "x", "responsible_roles": ["hr_admin"]}).status_code, 422)

    def test_no_assets_needed_can_be_marked_not_applicable(self):
        cid = self.approved(bgv_required="No")
        self.assertEqual(self.mark(cid, "assets", user="hradmin1", status="not_applicable").status_code, 200)
        self.assertEqual(self.tasks(cid)[1]["assets"]["status"], "not_applicable")

    # ---------- dropped candidates (brief test 11) ----------
    def test_11_drop_removes_from_queues_but_keeps_everything(self):
        cid = self.approved()
        self.finish_auto_work(cid, "EMP-9")
        cats = {c["key"]: c["id"] for c in self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]}
        self.call("recruiter1", "post", f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": cats["laptop"], "required": True}]})
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?open=1").get_json()["total"], 1)
        d = lambda user, **kw: self.call(user, "post", f"/api/candidates/{cid}/drop", json=kw)  # noqa: E731
        self.assertEqual(d("recruiter1", reason="Not reachable", remarks="no answer").status_code, 403)
        self.assertEqual(d("hrhead", reason="made up", remarks="no answer").status_code, 422)
        self.assertEqual(d("hrhead", reason="Not reachable").status_code, 422)
        self.assertEqual(d("hrhead", reason="Not reachable", remarks="no answer", drop_date="2999-01-01").status_code, 422)
        self.assertEqual(d("hrhead", reason="Not reachable", remarks="Phone switched off for a week").status_code, 200)
        self.assertEqual(d("hrhead", reason="Not reachable", remarks="again").status_code, 409)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?open=1").get_json()["total"], 0)       # asset queue
        self.assertEqual(self.call("itadmin", "get", "/api/assets/candidates").get_json()["total"], 0)
        self.assertEqual(self.call("itadmin", "get", "/api/email-tasks").get_json()["total"], 0)               # email queue
        self.assertEqual(self.call("hradmin1", "get", "/api/onboarding").get_json()["total"], 0)               # onboarding
        self.assertEqual(self.call("hrhead", "get", "/api/candidates?status=dropped").get_json()["items"][0]["drop"]["reason"], "Not reachable")
        det = self.call("hrhead", "get", f"/api/candidates/{cid}").get_json()
        self.assertEqual(det["candidate"]["status"], "dropped")
        self.assertEqual(det["values"]["candidate_name"], "Test Candidate")                                     # data kept
        self.assertEqual(len(self.raw("SELECT 1 FROM drop_records")), 1)
        self.assertEqual(len(self.raw("SELECT 1 FROM employee_records")), 1)
        acts = [a["activity"] for a in self.call("hrhead", "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
        self.assertIn("Candidate Marked as Dropped", acts)
        self.assertIn("Candidate dropped", [n["title"] for n in self.call("itadmin", "get", "/api/notifications").get_json()["items"]])
        it = self.call("itadmin", "get", f"/api/candidates/{cid}").get_json()
        self.assertIsNone(it["drop"]["reason"])                                                                 # reason stays with HR
        cards = {x["key"]: x["count"] for x in self.call("hradmin1", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual(cards["under_process"] + cards["complete"], 0)
        self.assertEqual(self.call("itadmin", "put", f"/api/email-tasks/1", json={"remarks": "x"}).status_code, 404)
        with self.assertRaises(Exception):
            self.raw("DELETE FROM drop_records")

    def test_drop_pending_candidate_and_configurable_reasons(self):
        cid = self.new_candidate()
        self.assertEqual(self.call("hradmin1", "post", f"/api/candidates/{cid}/drop", json={"reason": "Personal reasons", "remarks": "Left early"}).status_code, 200)
        self.assertEqual(self.call("hrhead", "get", "/api/approvals?status=pending_approval").get_json()["total"], 0)
        self.call("admin", "put", "/api/config/drop_reasons", json={"value": ["Salary mismatch", "Other"]})
        self.assertEqual(self.call("recruiter1", "get", "/api/drop-reasons").get_json()["items"], ["Salary mismatch", "Other"])
        self.assertEqual(self.call("hrhead", "put", "/api/config/drop_reasons", json={"value": ["x"]}).status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
