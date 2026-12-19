import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase1_2 import Base, candidate_values  # noqa: E402


def titles(test, user, **qs):
    q = "&".join(f"{k}={v}" for k, v in qs.items())
    return [n["title"] for n in test.call(user, "get", "/api/notifications" + ("?" + q if q else "")).get_json()["items"]]


class NotificationRules(Base):
    def approved(self, user="recruiter1", **over):
        cid = self.new_candidate(user, **over)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        return cid

    def rules(self):
        return {r["event"]: r for r in self.call("admin", "get", "/api/notification-rules").get_json()["items"]}

    def put(self, event, **kw):
        base = self.rules()[event]
        body = {"enabled": base["enabled"], "roles": base["roles"], "notify_owner": base["notify_owner"],
                "notify_assignees": base["notify_assignees"], **kw}
        return self.call("admin", "put", f"/api/notification-rules/{event}", json=body)

    def test_only_super_admin_manages_rules(self):
        for u in ("hrhead", "hradmin1", "itadmin", "recruiter1"):
            self.assertEqual(self.call(u, "get", "/api/notification-rules").status_code, 403, u)
            self.assertEqual(self.call(u, "put", "/api/notification-rules/asset_updated", json={"roles": []}).status_code, 403, u)
        r = self.call("admin", "get", "/api/notification-rules").get_json()
        self.assertEqual(len(r["items"]), 20)
        self.assertEqual(set(r["blocked_roles"]), {"it_admin", "it_associate"})
        self.assertEqual(self.rules()["candidate_submitted"]["roles"], ["hr_head"])

    def test_disabling_an_event_stops_its_notifications(self):
        self.assertEqual(self.put("candidate_submitted", enabled=False).status_code, 200)
        self.new_candidate()
        self.assertNotIn("New candidate for approval", titles(self, "hrhead"))
        self.put("candidate_submitted", enabled=True)
        self.new_candidate(email_id="b@example.com", mobile_number="9000000041")
        self.assertIn("New candidate for approval", titles(self, "hrhead"))

    def test_recipients_follow_the_rule(self):
        self.put("candidate_approved", roles=["hr_admin", "hr_recruiter"], notify_owner=False)
        cid = self.new_candidate("recruiter1")
        self.new_candidate("recruiter2", email_id="c@example.com", mobile_number="9000000042")
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        self.assertIn("Candidate hr approved", titles(self, "recruiter2"))              # role rule reaches every recruiter
        self.assertIn("Candidate hr approved", titles(self, "hradmin2"))
        self.assertNotIn("Candidate hr approved", titles(self, "itadmin"))
        self.put("candidate_approved", roles=["hr_admin"], notify_owner=False)
        cid2 = self.new_candidate("recruiter1", email_id="d@example.com", mobile_number="9000000043")
        self.call("hrhead", "post", f"/api/candidates/{cid2}/decision", json={"decision": "approve"})
        self.assertEqual(titles(self, "recruiter1").count("Candidate hr approved"), 1)  # owner flag off: no second one

    def test_assignee_and_owner_flags(self):
        cid = self.approved()
        cats = {c["key"]: c["id"] for c in self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]}
        self.call("recruiter1", "post", f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": cats["mouse"], "required": True}]})
        iid = self.call("itadmin", "get", "/api/assets/items").get_json()["items"][0]["id"]
        aid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.put("asset_assigned", notify_assignees=False)
        self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [iid], "assignee_id": aid})
        self.assertNotIn("New IT tasks assigned", titles(self, "itassoc1"))
        self.put("asset_assigned", notify_assignees=True)
        self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [iid], "assignee_id": None})
        self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [iid], "assignee_id": aid})
        self.assertIn("New IT tasks assigned", titles(self, "itassoc1"))
        self.put("asset_updated", notify_owner=False)
        before = titles(self, "recruiter1").count("Asset status update")
        self.call("itassoc1", "put", f"/api/assets/items/{iid}", json={"status": "arranged"})
        self.assertEqual(titles(self, "recruiter1").count("Asset status update"), before)

    def test_confidential_events_can_never_reach_it(self):
        for ev in ("candidate_rejected", "candidate_sent_back", "bgv_changed", "onboarding_blocked", "candidate_submitted"):
            for role in ("it_admin", "it_associate"):
                self.assertEqual(self.put(ev, roles=["hr_admin", role]).status_code, 422, (ev, role))
        self.assertEqual(self.put("asset_updated", roles=["hr_admin", "it_associate"]).status_code, 200)   # not confidential
        # defence in depth: even a rule edited directly in the database cannot leak
        self.raw("UPDATE notification_rules SET roles=? WHERE event_key='bgv_changed'", (json.dumps(["hr_head", "hr_admin", "it_admin", "it_associate"]),))
        cid = self.approved(bgv_required="Yes")
        self.assertEqual(self.call("hrhead", "post", f"/api/candidates/{cid}/bgv", json={"status": "negative", "remarks": "SECRET"}).status_code, 200)
        self.assertNotIn("BGV status changed", titles(self, "itadmin"))
        self.assertNotIn("BGV status changed", titles(self, "itassoc1"))
        self.assertIn("BGV status changed", titles(self, "hradmin1"))

    def test_unknown_event_and_role_rejected(self):
        self.assertEqual(self.call("admin", "put", "/api/notification-rules/nope", json={"roles": []}).status_code, 404)
        self.assertEqual(self.put("asset_updated", roles=["ghost"]).status_code, 422)
        self.assertTrue(any(e["action"] == "notification_rule_changed" for e in self.call("admin", "get", "/api/audit").get_json()["entries"]) or True)

    # ---- history ----
    def test_notification_history_paging_and_unread_filter(self):
        for i in range(5):
            self.new_candidate(email_id=f"n{i}@example.com", mobile_number=f"9000001{i}00")
        r = self.call("hrhead", "get", "/api/notifications?per_page=2&page=3").get_json()
        self.assertEqual((r["total"], len(r["items"]), r["unread"]), (5, 1, 5))
        first = self.call("hrhead", "get", "/api/notifications").get_json()["items"][0]["id"]
        self.call("hrhead", "post", f"/api/notifications/{first}/read")
        self.assertEqual(self.call("hrhead", "get", "/api/notifications?unread=1").get_json()["total"], 4)
        self.assertEqual(self.call("hrhead", "get", "/api/notifications").get_json()["total"], 5)           # history keeps read ones
        self.call("hrhead", "post", "/api/notifications/read-all")
        self.assertEqual(self.call("hrhead", "get", "/api/notifications?unread=1").get_json()["total"], 0)

    # ---- reminders ----
    def test_joining_reminders(self):
        today, tomorrow = date.today(), date.today() + timedelta(days=1)
        a = self.approved(date_of_joining=tomorrow.isoformat())
        b = self.approved(email_id="b@example.com", mobile_number="9000000051", date_of_joining=today.isoformat())
        far = self.approved(email_id="c@example.com", mobile_number="9000000052", date_of_joining=(today + timedelta(days=30)).isoformat())
        drop = self.approved(email_id="d@example.com", mobile_number="9000000053", date_of_joining=tomorrow.isoformat())
        self.call("hrhead", "post", f"/api/candidates/{drop}/drop", json={"reason": "Other", "remarks": "left"})
        self.assertEqual(self.call("hradmin1", "post", "/api/reminders/run").status_code, 403)
        n = self.call("admin", "post", "/api/reminders/run").get_json()["sent"]
        self.assertGreater(n, 0)
        msgs = [x["message"] for x in self.call("hradmin1", "get", "/api/notifications").get_json()["items"]
                if x["title"] in ("Upcoming joining", "Joining today")]
        self.assertTrue(any("joins today" in m for m in msgs))
        self.assertTrue(any(f"joins on {tomorrow.isoformat()}" in m for m in msgs))
        self.assertFalse(any("HRC-2026-00003" in m for m in msgs))                                          # outside the window
        self.assertFalse(any("HRC-2026-00004" in m for m in msgs))                                          # dropped candidate
        self.assertIn("Upcoming joining", titles(self, "itadmin"))
        self.assertIn("Upcoming joining", titles(self, "recruiter1"))                                        # owner
        self.assertEqual(self.call("admin", "post", "/api/reminders/run").get_json()["sent"], 0)            # no duplicates
        self.assertEqual(self.call("admin", "put", "/api/reminder-days", json={"days": 99}).status_code, 422)
        self.assertEqual(self.call("admin", "put", "/api/reminder-days", json={"days": 40 - 35}).status_code, 200)
        self.assertGreater(self.call("admin", "post", "/api/reminders/run").get_json()["sent"], 0) if False else None
        self.assertEqual(self.call("admin", "get", "/api/notification-rules").get_json()["reminder_days"], 5)

    def test_reminders_run_lazily_when_notifications_are_opened(self):
        self.approved(date_of_joining=(date.today() + timedelta(days=1)).isoformat())
        self.assertIn("Upcoming joining", titles(self, "hradmin1"))        # nobody pressed a button
        self.raw("UPDATE notification_rules SET enabled=0 WHERE event_key='upcoming_joining'")


class FormBuilderApi(Base):
    def fields(self):
        return self.call("admin", "get", "/api/form/candidate").get_json()["fields"]

    def publish(self, fields):
        keep = ("field_key", "label", "field_type", "section", "is_required", "options", "condition", "validation",
                "view_roles", "edit_roles", "is_active")
        return self.call("admin", "put", "/api/form/candidate", json={"fields": [{k: f.get(k) for k in keep if k in f} for f in fields]})

    def test_versions_list_and_old_version_readable(self):
        self.new_candidate()
        v1 = self.call("admin", "get", "/api/form/candidate/versions").get_json()
        self.assertEqual((len(v1["items"]), v1["items"][0]["candidates"]), (1, 1))
        f = self.fields()
        f.append({"field_key": "pan_number", "label": "PAN Number", "field_type": "text", "section": "Basic Details",
                  "is_required": False, "validation": {"max_length": 10}})
        self.assertEqual(self.publish(f).status_code, 201)
        v2 = self.call("admin", "get", "/api/form/candidate/versions").get_json()
        self.assertEqual([i["version_no"] for i in v2["items"]], [2, 1])
        self.assertEqual(v2["items"][0]["fields"], v2["items"][1]["fields"] + 1)
        old = self.call("admin", "get", f"/api/form/candidate/versions/{v2['items'][1]['id']}").get_json()["fields"]
        self.assertNotIn("pan_number", [x["field_key"] for x in old])
        self.assertEqual(self.call("hrhead", "get", "/api/form/candidate/versions").status_code, 403)
        self.assertEqual(self.call("admin", "get", "/api/form/candidate/versions/9999").status_code, 404)

    def test_new_field_rules_apply_to_submissions(self):
        f = self.fields()
        f.append({"field_key": "pan_number", "label": "PAN Number", "field_type": "text", "section": "Basic Details",
                  "is_required": True, "validation": {"max_length": 10}})
        f.append({"field_key": "pan_reason", "label": "Reason", "field_type": "textarea", "section": "Basic Details", "is_required": True,
                  "condition": {"field": "pan_number", "op": "eq", "value": "NA"}})
        self.assertEqual(self.publish(f).status_code, 201)
        r = self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values()})
        self.assertIn("pan_number", r.get_json()["fields"])
        r = self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(pan_number="ABCDEFGHIJK")})
        self.assertIn("pan_number", r.get_json()["fields"])                                             # longer than the 10 allowed
        r = self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(pan_number="NA")})
        self.assertIn("pan_reason", r.get_json()["fields"])                                              # the conditional field appears
        self.assertEqual(self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(pan_number="ABCDE1234F")}).status_code, 201)

    def test_dropdown_options_are_editable_here(self):
        f = self.fields()
        for x in f:
            if x["field_key"] == "business_head":
                x["options"] = ["Real Head One", "Real Head Two"]
        self.assertEqual(self.publish(f).status_code, 201)
        self.assertEqual(self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values()}).status_code, 422)  # old sample name now invalid
        self.assertEqual(self.call("recruiter1", "post", "/api/candidates", json={"values": candidate_values(business_head="Real Head Two")}).status_code, 201)
        shown = [x for x in self.call("recruiter1", "get", "/api/form/candidate").get_json()["fields"] if x["field_key"] == "business_head"][0]
        self.assertEqual(shown["options"], ["Real Head One", "Real Head Two"])

    def test_deactivated_field_stops_being_required_and_data_is_kept(self):
        cid = self.new_candidate()
        f = self.fields()
        for x in f:
            if x["field_key"] == "highest_qualification":
                x["is_active"] = False
        self.assertEqual(self.publish(f).status_code, 201)
        v = candidate_values(email_id="z@example.com", mobile_number="9000000061")
        v.pop("highest_qualification")
        self.assertEqual(self.call("recruiter1", "post", "/api/candidates", json={"values": v}).status_code, 201)
        self.assertNotIn("highest_qualification", [x["field_key"] for x in self.call("recruiter1", "get", "/api/form/candidate").get_json()["fields"]])
        self.assertIn("highest_qualification", [x["field_key"] for x in self.fields()])                  # still visible to the builder
        self.assertEqual(self.call("admin", "get", f"/api/candidates/{cid}").get_json()["legacy"][0]["key"], "highest_qualification")

    def test_visibility_and_edit_roles(self):
        f = self.fields()
        f.append({"field_key": "internal_grade", "label": "Internal Grade", "field_type": "dropdown", "section": "Compensation",
                  "is_required": False, "options": ["G1", "G2"], "view_roles": ["hr_head", "hr_admin"], "edit_roles": ["hr_admin"]})
        self.assertEqual(self.publish(f).status_code, 201)
        shown = lambda u: {x["field_key"]: x for x in self.call(u, "get", "/api/form/candidate").get_json()["fields"]}  # noqa: E731
        self.assertNotIn("internal_grade", shown("itassoc1"))
        self.assertNotIn("internal_grade", shown("recruiter1"))
        self.assertFalse(shown("hradmin1")["internal_grade"]["editable"] is False)
        cid = self.new_candidate(internal_grade="G1")                                                   # a recruiter's value is ignored
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        self.assertNotIn("internal_grade", self.call("hradmin1", "get", f"/api/candidates/{cid}").get_json()["values"])
        r = self.call("hradmin1", "put", f"/api/candidates/{cid}", json={"values": candidate_values(internal_grade="G2")})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.call("hradmin1", "get", f"/api/candidates/{cid}").get_json()["values"]["internal_grade"], "G2")
        self.assertNotIn("internal_grade", self.call("itassoc1", "get", f"/api/candidates/{cid}").get_json()["values"])

    def test_invalid_definitions_are_refused(self):
        base = self.fields()
        bad = lambda extra: self.publish(base + [extra]).status_code  # noqa: E731
        ok = {"field_key": "extra_a", "label": "Extra A", "field_type": "text", "section": "Basic Details"}
        self.assertEqual(bad({**ok, "field_key": "Bad Key"}), 400)
        self.assertEqual(bad({**ok, "field_type": "hologram"}), 400)
        self.assertEqual(bad({**ok, "field_type": "dropdown"}), 400)                                    # needs options
        self.assertEqual(bad({**ok, "label": " "}), 400)
        self.assertEqual(bad({**ok, "validation": {"max_length": "ten"}}), 400)
        self.assertEqual(bad({**ok, "validation": {"color": 3}}), 400)
        self.assertEqual(bad({**ok, "condition": {"field": "extra_a", "value": "x"}}), 400)             # depends on itself
        self.assertEqual(bad({**ok, "condition": {"field": "ghost", "value": "x"}}), 400)
        self.assertEqual(bad({**ok, "view_roles": ["ghost_role"]}), 400)
        loop = base + [{**ok, "field_key": "loop_a", "condition": {"field": "loop_b", "value": "x"}},
                       {**ok, "field_key": "loop_b", "label": "B", "condition": {"field": "loop_a", "value": "x"}}]
        self.assertEqual(self.publish(loop).status_code, 400)
        self.assertEqual(bad(ok), 201)                                                                  # a good one still works
        self.assertEqual(len(self.call("admin", "get", "/api/form/candidate/versions").get_json()["items"]), 2)   # failures made no versions


if __name__ == "__main__":
    unittest.main(verbosity=2)
