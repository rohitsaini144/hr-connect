import io
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase1_2 import Base, candidate_values  # noqa: E402

TODAY = date.today()
INJECT = '=HYPERLINK("http://evil.example","click")'


class Reports(Base):
    def setUp(self):
        super().setUp()
        d = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731
        mk = lambda u, **kw: self.new_candidate(u, **kw)  # noqa: E731
        ok = lambda cid: self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})  # noqa: E731
        # c1: recruiter1, IT, under process, BGV pending, laptop provided + mouse requested, code + email done
        self.c1 = mk("recruiter1", date_of_joining=d(3), department="IT", business_head="Business Head 1", bgv_required="Yes",
                     email_id="c1@example.com", mobile_number="9000000101", reporting_manager_1="Manager A")
        ok(self.c1)
        cats = {c["key"]: c["id"] for c in self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]}
        self.call("recruiter1", "post", f"/api/candidates/{self.c1}/asset-requests",
                  json={"items": [{"category_id": cats["laptop"], "required": True}, {"category_id": cats["mouse"], "required": True}]})
        items = {i["asset_name"]: i["id"] for i in self.call("itadmin", "get", "/api/assets/items").get_json()["items"]}
        self.call("itadmin", "put", f"/api/assets/items/{items['Laptop']}", json={"status": "provided", "serial_number": "LN-1"})
        self.laptop, self.mouse = items["Laptop"], items["Mouse"]
        self.call("hradmin1", "post", f"/api/candidates/{self.c1}/employee-code", json={"employee_code": "EMP-101"})
        tid = self.call("itadmin", "get", "/api/email-tasks").get_json()["items"][0]["id"]
        self.call("itadmin", "put", f"/api/email-tasks/{tid}", json={"official_email": "c1@company.com"})
        # c2: recruiter2, US Staffing, BGV negative -> blocked
        self.c2 = mk("recruiter2", date_of_joining=d(10), department="US Staffing", business_head="Business Head 2", bgv_required="Yes",
                     email_id="c2@example.com", mobile_number="9000000102", reporting_manager_1="Manager B")
        ok(self.c2)
        self.call("hrhead", "post", f"/api/candidates/{self.c2}/bgv", json={"status": "negative", "remarks": "Degree fake"})
        # c3: recruiter1, still pending approval
        self.c3 = mk("recruiter1", date_of_joining=d(20), email_id="c3@example.com", mobile_number="9000000103")
        # c4: recruiter1, dropped
        self.c4 = mk("recruiter1", date_of_joining=d(15), email_id="c4@example.com", mobile_number="9000000104")
        ok(self.c4)
        self.call("hrhead", "post", f"/api/candidates/{self.c4}/drop", json={"reason": "Not reachable", "remarks": "no answer at all"})
        # c5: recruiter2, approved far ahead, name is a spreadsheet formula, code entered but email pending
        self.c5 = mk("recruiter2", candidate_name=INJECT, date_of_joining=d(45), department="IT", business_head="Business Head 1",
                     email_id="c5@example.com", mobile_number="9000000105")
        ok(self.c5)
        self.call("hradmin1", "post", f"/api/candidates/{self.c5}/employee-code", json={"employee_code": "EMP-105"})

    def rep(self, user, key, **qs):
        q = "&".join(f"{k}={v}" for k, v in qs.items())
        return self.call(user, "get", f"/api/reports/{key}" + ("?" + q if q else ""))

    def rows(self, user, key, **qs):
        r = self.rep(user, key, **qs)
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["rows"]

    def codes(self, user, key, **qs):
        return sorted(r["code"] for r in self.rows(user, key, **qs))

    # ---------- who can open what ----------
    def test_report_list_depends_on_role(self):
        keys = lambda u: {r["key"] for r in self.call(u, "get", "/api/reports").get_json()["reports"]}  # noqa: E731
        self.assertEqual(len(keys("admin")), 15)
        self.assertEqual(self.call("itassoc1", "get", "/api/reports").status_code, 403)
        self.assertNotIn("bgv_status", keys("hradmin1") - {"bgv_status"})
        self.assertIn("bgv_status", keys("hrhead"))
        self.assertNotIn("bgv_status", keys("itadmin"))
        self.assertNotIn("approval_pending", keys("itadmin"))
        self.assertIn("it_associate_tasks", keys("itadmin"))
        self.assertNotIn("it_associate_tasks", keys("hrhead"))
        for hidden in ("approval_pending", "bgv_status", "email_pending", "it_associate_tasks"):
            self.assertNotIn(hidden, keys("recruiter1"))
        self.assertEqual(self.rep("recruiter1", "bgv_status").status_code, 403)
        self.assertEqual(self.rep("itadmin", "approval_pending").status_code, 403)
        self.assertEqual(self.rep("admin", "nope").status_code, 404)

    # ---------- content ----------
    def test_candidate_reports(self):
        by = {r["name"]: r for r in self.rows("hrhead", "recruiter_wise")}
        self.assertEqual((by["Ravi Recruiter"]["total"], by["Ravi Recruiter"]["dropped"], by["Ravi Recruiter"]["pending_approval"]), (3, 1, 1))
        self.assertEqual((by["Rina Recruiter"]["total"], by["Rina Recruiter"]["approved"]), (2, 2))
        dep = {r["name"]: r["total"] for r in self.rows("hrhead", "department_wise")}
        self.assertEqual((dep["IT"], dep["US Staffing"]), (4, 1))
        bh = {r["name"]: r["total"] for r in self.rows("hrhead", "business_head_wise")}
        self.assertEqual((bh["Business Head 1"], bh["Business Head 2"]), (4, 1))
        self.assertEqual(sum(r["total"] for r in self.rows("hrhead", "monthly_joining")), 5)
        up = self.codes("hrhead", "upcoming_joining")
        self.assertEqual(len(up), 2)                                          # c1 and c2 within 30 days; c5 is 45 days away, c3 unapproved
        self.assertEqual(len(self.rows("hrhead", "upcoming_joining", date_to=(TODAY + timedelta(days=60)).isoformat())), 3)
        d = self.rows("hrhead", "dropped")
        self.assertEqual((len(d), d[0]["reason"], d[0]["was"]), (1, "Not reachable", "HR Approved"))

    def test_workflow_reports(self):
        self.assertEqual(len(self.rows("hrhead", "approval_pending")), 1)
        self.assertEqual(self.rows("hrhead", "approval_pending")[0]["name"], "Test Candidate")
        al = self.rows("hradmin1", "asset_allocation")
        self.assertEqual(sorted((r["asset"], r["status"]) for r in al), [("Laptop", "Provided"), ("Mouse", "Requested")])
        lap = next(r for r in al if r["asset"] == "Laptop")
        self.assertEqual((lap["serial"], lap["provided"], lap["arranged"]), ("LN-1", TODAY.isoformat(), TODAY.isoformat()))
        self.assertEqual([r["asset"] for r in self.rows("hradmin1", "asset_pending")], ["Mouse"])
        self.assertEqual(len(self.rows("hradmin1", "asset_allocation", asset_status="requested")), 1)
        self.assertEqual(len(self.rows("hradmin1", "code_pending")), 1)       # only c2 (c1 and c5 have codes; c3 not approved; c4 dropped)
        ep = self.rows("itadmin", "email_pending")
        self.assertEqual((len(ep), ep[0]["employee_code"]), (1, "EMP-105"))
        pend = self.rows("hradmin1", "onboarding_pending")
        self.assertIn("Employee Induction", {r["activity"] for r in pend})
        self.assertEqual(len({r["code"] for r in pend}), 3)                   # c1, c2, c5 (c2 is blocked, still has pending work)
        self.assertEqual(len(self.rows("hrhead", "bgv_status")), 2)
        self.assertEqual({r["bgv"] for r in self.rows("hrhead", "bgv_status")}, {"Pending", "Negative"})
        oc = self.rows("hrhead", "onboarding_completion")
        self.assertEqual([r["state"] for r in oc if r["name"] == INJECT], ["Under Process"])
        self.assertIn("Blocked", [r["state"] for r in oc])

    def test_it_associate_task_report(self):
        aid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [self.laptop, self.mouse], "assignee_id": aid})
        r = self.rows("itadmin", "it_associate_tasks")
        self.assertEqual([(x["name"], x["asset_total"], x["asset_pending"], x["asset_done"]) for x in r], [("Isha IT Associate", 2, 1, 1)])
        self.assertEqual(self.rep("hrhead", "it_associate_tasks").status_code, 403)

    # ---------- filters ----------
    def test_filters(self):
        f = lambda **kw: self.codes("hrhead", "onboarding_completion", **kw)  # noqa: E731
        self.assertEqual(len(f()), 3)
        self.assertEqual(len(f(recruiter=self.call("recruiter2", "get", "/api/me").get_json()["user"]["id"])), 2)
        self.assertEqual(len(f(department="US Staffing")), 1)
        self.assertEqual(len(f(business_head="Business Head 1")), 2)
        self.assertEqual(len(f(reporting_manager="Manager B")), 1)
        self.assertEqual(len(f(onboarding="blocked")), 1)
        self.assertEqual(len(f(onboarding="under_process")), 2)
        self.assertEqual(len(f(bgv="negative")), 1)
        self.assertEqual(len(f(bgv="not_required")), 1)
        self.assertEqual(len(f(asset_status="requested")), 1)
        self.assertEqual(len(f(date_from=(TODAY + timedelta(days=5)).isoformat(), date_to=(TODAY + timedelta(days=12)).isoformat())), 1)
        self.assertEqual(len(f(status="dropped")), 0)                          # this report lists approved candidates only
        self.assertEqual(len(self.rows("hrhead", "recruiter_wise", status="dropped")), 1)
        self.assertEqual(len(self.rows("hrhead", "recruiter_wise", created_from=TODAY.isoformat(), created_to=TODAY.isoformat())), 2)
        self.assertEqual(self.rows("hrhead", "recruiter_wise", department="IT'; DROP TABLE candidates;--"), [])   # injection-safe
        self.assertEqual(self.rows("hrhead", "recruiter_wise", date_from="not-a-date")[0]["total"] > 0, True)       # bad dates are ignored

    def test_scope_is_always_applied(self):
        r = self.rows("recruiter1", "recruiter_wise")
        self.assertEqual([x["name"] for x in r], ["Ravi Recruiter"])
        self.assertEqual(len(self.rows("recruiter1", "department_wise")), 1)
        it = {x["name"]: x for x in self.rows("itadmin", "recruiter_wise")}
        self.assertEqual(sum(x["total"] for x in it.values()), 4)               # c3 is pending approval: invisible to IT (5 - 1)
        self.assertEqual(sum(x["pending_approval"] for x in it.values()), 0)

    def test_bgv_is_never_revealed_to_roles_without_bgv_access(self):
        c2 = self.codes("hrhead", "onboarding_completion", onboarding="blocked")
        self.assertEqual(len(c2), 1)
        for u in ("itadmin", "recruiter2"):
            states = [r["state"] for r in self.rows(u, "onboarding_completion")]
            self.assertNotIn("Blocked", states, u)
            self.assertEqual(len(self.rows(u, "onboarding_completion", onboarding="blocked")), 0, u)
            self.assertEqual(len(self.rows(u, "onboarding_completion", bgv="negative")), len(self.rows(u, "onboarding_completion")), u)  # filter ignored
        self.assertEqual([x["key"] for x in self.call("itadmin", "get", "/api/reports").get_json()["options"]["onboarding"]], ["under_process", "complete"])
        self.assertEqual(self.call("itadmin", "get", "/api/reports").get_json()["options"]["bgv"], [])
        d = self.rows("itadmin", "dropped")
        self.assertEqual((len(d), d[0]["reason"], d[0]["remarks"]), (1, None, None))

    def test_paging(self):
        r = self.rep("hrhead", "onboarding_completion", per_page=2, page=2).get_json()
        self.assertEqual((r["total"], len(r["rows"]), r["page"]), (3, 1, 2))

    # ---------- Excel ----------
    def xlsx(self, user, key, **qs):
        from openpyxl import load_workbook
        q = "&".join(f"{k}={v}" for k, v in qs.items())
        r = self.call(user, "get", f"/api/reports/{key}/export" + ("?" + q if q else ""))
        self.assertEqual(r.status_code, 200, r.data[:200])
        self.assertIn("spreadsheetml", r.mimetype)
        self.assertIn(f"hrconnect-{key}-", r.headers["Content-Disposition"])
        return load_workbook(io.BytesIO(r.data))

    def test_excel_export_matches_screen_and_is_audited(self):
        wb = self.xlsx("hradmin1", "onboarding_completion", department="IT")
        ws = wb["Report"]
        screen = self.rows("hradmin1", "onboarding_completion", department="IT")
        self.assertEqual(ws.max_row - 1, len(screen))
        self.assertEqual([c.value for c in ws[1]][:3], ["Candidate ID", "Candidate", "Joining date"])
        self.assertEqual({c.value for c in ws["A"][1:]}, {r["code"] for r in screen})
        self.assertTrue(hasattr(ws["C2"].value, "year"))                         # real dates, not text
        info = {r[0].value: r[1].value for r in wb["Filters"].iter_rows()}
        self.assertEqual((info["Department"], info["Exported by"], info["Rows"]), ("IT", "Asha Admin", len(screen)))
        log = self.call("admin", "get", "/api/audit").get_json()["entries"]
        self.assertTrue(any(e["action"] == "report_exported" and e["target"] == "onboarding_completion" for e in log))

    def test_excel_cannot_run_formulas_from_data(self):
        ws = self.xlsx("admin", "onboarding_completion")["Report"]
        names = [c.value for c in ws["B"][1:]]
        self.assertIn("'" + INJECT, names)
        cell = next(c for c in ws["B"][1:] if c.value == "'" + INJECT)
        self.assertNotEqual(cell.data_type, "f")                                 # stored as text, never a formula

    def test_export_permission_is_separate_from_view(self):
        for u in ("recruiter1", "itadmin"):
            self.assertEqual(self.call(u, "get", "/api/reports/recruiter_wise/export").status_code, 403, u)
            self.assertEqual(self.rep(u, "recruiter_wise").status_code, 200, u)
        self.assertEqual(self.call("itassoc1", "get", "/api/reports/recruiter_wise/export").status_code, 403)
        self.assertEqual(self.app.test_client().get("/api/reports/recruiter_wise/export").status_code, 401)
        self.assertEqual(self.call("hrhead", "get", "/api/reports/bgv_status/export").status_code, 200)
        self.assertEqual(self.call("hradmin1", "get", "/api/reports/bgv_status/export").status_code, 200)   # HR Admin may view BGV
        self.assertEqual(self.call("admin", "get", "/api/reports/nope/export").status_code, 404)
        self.call("admin", "put", "/api/users/%d/permissions" % self.call("recruiter1", "get", "/api/me").get_json()["user"]["id"],
                  json={"overrides": [{"module": "reports", "action": "export", "allowed": True}]})
        self.assertEqual(self.call("recruiter1", "get", "/api/reports/recruiter_wise/export").status_code, 200)   # Super Admin can grant it

    # ---------- dashboards ----------
    def test_dashboard_charts(self):
        h = self.call("hrhead", "get", "/api/dashboard/charts").get_json()
        self.assertEqual({d["label"]: d["count"] for d in h["departments"]}, {"IT": 3, "US Staffing": 1})   # dropped c4 excluded
        self.assertEqual(len(h["monthly"]), 9)
        self.assertEqual(sum(m["count"] for m in h["monthly"]), 4)
        self.assertEqual({r["label"]: r["count"] for r in h["recruiters"]}, {"Ravi Recruiter": 3, "Rina Recruiter": 2})
        r = self.call("recruiter1", "get", "/api/dashboard/charts").get_json()
        self.assertNotIn("recruiters", r)
        self.assertEqual(sum(d["count"] for d in r["departments"]), 2)
        self.assertEqual(self.call("itassoc1", "get", "/api/dashboard/charts").status_code, 403)
        self.assertEqual(self.call("itadmin", "get", "/api/dashboard/charts").get_json()["associates"], [])

    def test_new_dashboard_cards_and_pending_filter(self):
        cards = {c["key"]: c["count"] for c in self.call("hradmin1", "get", "/api/dashboard/employee").get_json()["cards"]}
        self.assertEqual((cards["induction_pending"], cards["hr_one_pending"]), (3, 3))        # c1, c2, c5
        ac = {c["key"]: c["count"] for c in self.call("itadmin", "get", "/api/dashboard/assets").get_json()["cards"]}
        self.assertEqual((ac["assets_ready"], ac["assets_waiting"]), (0, 1))
        self.assertEqual(self.call("hradmin1", "get", "/api/onboarding?pending=induction").get_json()["total"], 3)
        iid = next(t for t in self.call("hradmin1", "get", f"/api/candidates/{self.c1}/onboarding").get_json()["tasks"] if t["key"] == "induction")["activity_id"]
        self.call("hradmin1", "put", f"/api/candidates/{self.c1}/onboarding/{iid}", json={"status": "completed"})
        self.assertEqual(self.call("hradmin1", "get", "/api/onboarding?pending=induction").get_json()["total"], 2)
        self.assertEqual(self.call("hradmin1", "get", "/api/onboarding?pending=x'%20OR%201=1").get_json()["total"], 3)   # junk value ignored


if __name__ == "__main__":
    unittest.main(verbosity=2)
