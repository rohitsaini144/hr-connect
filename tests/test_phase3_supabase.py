import json
import os
import sys
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_phase1_2 import Base, H, candidate_values, DEV_PASSWORD  # noqa: E402


class Phase3Assets(Base):
    def approved(self, user="recruiter1", **over):
        cid = self.new_candidate(user, **over)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        return cid

    def cats(self):
        r = self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]
        return {c["key"]: c["id"] for c in r}

    def raise_req(self, cid, keys, user="recruiter1", notes=None):
        c = self.cats()
        items = [{"category_id": i, "required": k in keys} for k, i in c.items()]
        return self.call(user, "post", f"/api/candidates/{cid}/asset-requests", json={"items": items, "notes": notes})

    # ---- remarks must not reach IT ----
    def test_it_cannot_see_hr_head_remarks(self):
        cid = self.new_candidate()
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "send_back", "remarks": "SECRET-REMARK"})
        self.assertEqual(self.call("itassoc1", "get", f"/api/candidates/{cid}").status_code, 404)
        self.assertEqual(self.call("itassoc1", "get", f"/api/candidates/{cid}/activity").status_code, 404)
        self.call("recruiter1", "post", f"/api/candidates/{cid}/resubmit")
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve", "remarks": "APPROVE-NOTE"})
        for u in ("itassoc1", "itadmin"):
            d = self.call(u, "get", f"/api/candidates/{cid}").get_json()
            a = self.call(u, "get", f"/api/candidates/{cid}/activity").get_json()
            blob = json.dumps([d, a])
            self.assertEqual(d["approvals"], [])
            self.assertNotIn("SECRET-REMARK", blob)
            self.assertNotIn("APPROVE-NOTE", blob)
            self.assertNotIn("Sent Back", blob)
            self.assertIn("Candidate Approved", blob)
        blob = json.dumps(self.call("hrhead", "get", f"/api/candidates/{cid}/activity").get_json())
        self.assertIn("SECRET-REMARK", blob)
        n = json.dumps(self.call("itadmin", "get", "/api/notifications").get_json())
        self.assertNotIn("SECRET-REMARK", n)

    # ---- request ----
    def test_request_only_after_approval_and_only_own_candidate(self):
        cid = self.new_candidate()
        self.assertEqual(self.raise_req(cid, ["laptop"]).status_code, 409)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        self.assertEqual(self.raise_req(cid, ["laptop"], user="recruiter2").status_code, 404)
        self.assertEqual(self.call("itadmin", "post", f"/api/candidates/{cid}/asset-requests", json={"items": []}).status_code, 403)
        self.assertEqual(self.raise_req(cid, []).status_code, 400)
        r = self.raise_req(cid, ["laptop", "sim", "flowace"], notes="Needs by DOJ")
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertTrue(r.get_json()["code"].startswith("ASR-"))
        self.assertEqual(self.raise_req(cid, ["laptop"]).status_code, 409)       # no double request
        self.assertEqual(self.raise_req(cid, ["mouse"]).status_code, 201)         # new asset is fine

    def test_it_admin_notified_and_sees_items_hr_sees_status(self):
        cid = self.approved()
        self.raise_req(cid, ["laptop", "sim"])
        self.assertEqual(self.call("itadmin", "get", "/api/notifications").get_json()["unread"], 1)
        items = self.call("itadmin", "get", "/api/assets/items").get_json()
        self.assertEqual(items["total"], 2)
        self.assertEqual(items["unassigned"], 2)
        self.assertEqual(self.call("itassoc1", "get", "/api/assets/items").get_json()["total"], 0)   # nothing assigned yet
        mine = self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()
        self.assertEqual(mine["summary"]["requested"], 2)
        self.assertFalse(mine["ready"])
        self.assertEqual(self.call("recruiter2", "get", f"/api/candidates/{cid}/assets").status_code, 404)

    def test_assign_update_and_hr_visibility(self):
        cid = self.approved()
        self.raise_req(cid, ["laptop", "mouse"])
        items = {i["asset_name"]: i["id"] for i in self.call("itadmin", "get", "/api/assets/items").get_json()["items"]}
        aid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.assertEqual(self.call("itassoc1", "post", "/api/assets/assign", json={"item_ids": list(items.values()), "assignee_id": aid}).status_code, 403)
        r = self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [items["Laptop"]], "assignee_id": aid})
        self.assertEqual(r.get_json()["updated"], 1)
        self.assertEqual(self.call("itassoc1", "get", "/api/notifications").get_json()["unread"], 1)
        mine = self.call("itassoc1", "get", "/api/assets/items").get_json()
        self.assertEqual([i["asset_name"] for i in mine["items"]], ["Laptop"])
        # not assigned to the associate -> invisible and untouchable
        self.assertEqual(self.call("itassoc1", "put", f"/api/assets/items/{items['Mouse']}", json={"status": "arranged"}).status_code, 404)
        # arranged
        self.assertEqual(self.call("itassoc1", "put", f"/api/assets/items/{items['Laptop']}", json={"status": "arranged"}).status_code, 200)
        s = self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()["summary"]
        self.assertEqual((s["arranged"], s["requested"]), (1, 1))
        titles = [n["title"] for n in self.call("recruiter1", "get", "/api/notifications").get_json()["items"]]
        self.assertIn("Asset status update", titles)
        # provided needs a serial number for a laptop
        r = self.call("itassoc1", "put", f"/api/assets/items/{items['Laptop']}", json={"status": "provided"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("serial_number", r.get_json()["fields"])
        r = self.call("itassoc1", "put", f"/api/assets/items/{items['Laptop']}", json={"status": "provided", "serial_number": "SN-1234"})
        self.assertEqual(r.status_code, 200)
        v = self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()
        lap = next(i for i in v["items"] if i["asset_name"] == "Laptop")
        self.assertEqual((lap["status"], lap["serial_number"], lap["provided_by"]), ("provided", "SN-1234", "Isha IT Associate"))
        self.assertTrue(lap["provided_date"] and lap["arranged_date"])
        # recruiters cannot change assets
        self.assertEqual(self.call("recruiter1", "put", f"/api/assets/items/{items['Mouse']}", json={"status": "provided"}).status_code, 403)
        # remaining item finishes -> ready
        self.call("itadmin", "put", f"/api/assets/items/{items['Mouse']}", json={"status": "not_applicable"})
        self.assertEqual(self.call("itadmin", "put", f"/api/assets/items/{items['Mouse']}", json={"status": "not_applicable", "remarks": "Has own"}).status_code, 200)
        self.assertTrue(self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()["ready"])
        # history reaches both teams
        for u in ("recruiter1", "itassoc1"):
            names = [a["activity"] for a in self.call(u, "get", f"/api/candidates/{cid}/activity").get_json()["items"]]
            self.assertIn("Laptop Status Updated to Arranged", names)
            self.assertIn("Laptop Status Updated to Provided", names)

    def test_not_available_needs_remark_and_invalid_input(self):
        cid = self.approved()
        self.raise_req(cid, ["flowace"])
        iid = self.call("itadmin", "get", "/api/assets/items").get_json()["items"][0]["id"]
        self.assertEqual(self.call("itadmin", "put", f"/api/assets/items/{iid}", json={"status": "not_available"}).status_code, 422)
        self.assertEqual(self.call("itadmin", "put", f"/api/assets/items/{iid}", json={"status": "bogus"}).status_code, 422)
        # dates are never typed: a date sent by a client is ignored, today's date is recorded
        self.assertEqual(self.call("itadmin", "put", f"/api/assets/items/{iid}", json={"status": "arranged", "arranged_date": "1999-01-01"}).status_code, 200)
        from datetime import date
        item = self.call("itadmin", "get", "/api/assets/items").get_json()["items"][0]
        self.assertEqual(item["arranged_date"], date.today().isoformat())
        self.assertEqual(self.call("itadmin", "put", f"/api/assets/items/{iid}", json={"status": "not_available", "remarks": "Out of stock"}).status_code, 200)
        s = self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()["summary"]
        self.assertEqual(s["not_available"], 1)

    def test_categories_are_configurable(self):
        self.assertEqual(self.call("hrhead", "post", "/api/asset-categories", json={"name": "Monitor"}).status_code, 403)
        r = self.call("admin", "post", "/api/asset-categories", json={"name": "Monitor", "needs_serial": True})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.call("admin", "post", "/api/asset-categories", json={"name": "monitor"}).status_code, 409)
        self.assertIn("monitor", self.cats())
        self.call("admin", "put", f"/api/asset-categories/{r.get_json()['id']}", json={"is_active": False})
        self.assertNotIn("monitor", self.cats())
        self.assertEqual(len([k for k in self.cats()]), 11)

    def test_asset_dashboard_cards_and_filters(self):
        cid = self.approved()
        self.raise_req(cid, ["laptop", "sim", "mouse"])
        cards = {c["key"]: c["count"] for c in self.call("itadmin", "get", "/api/dashboard/assets").get_json()["cards"]}
        self.assertEqual((cards["new_requests"], cards["pending_arrangement"]), (3, 3))
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?assignee=unassigned&status=requested").get_json()["total"], 3)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?q=lap").get_json()["total"], 1)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?q=%25").get_json()["total"], 0)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?per_page=2&page=2").get_json()["items"].__len__(), 1)

    def test_it_never_sees_ctc_through_assets(self):
        cid = self.approved()
        self.raise_req(cid, ["laptop"])
        blob = json.dumps(self.call("itadmin", "get", "/api/assets/items").get_json())
        self.assertNotIn("600000", blob)


# ---------------------------------------------------------------- Supabase sign-in against a fake Supabase
class FakeSupabase(BaseHTTPRequestHandler):
    users, banned, fail = {}, set(), False   # email -> (password, id)
    service_key, anon_key = "service-key", "anon-key"

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _key_ok(self, key):
        auth = self.headers.get("Authorization")
        if key.startswith("sb_"):                      # new keys are not JWTs: a Bearer copy is rejected by the real service
            return self.headers.get("apikey") == key and auth is None
        return self.headers.get("apikey") == key and auth == "Bearer " + key

    def do_POST(self):
        cls, b = FakeSupabase, self._body()
        if cls.fail:
            return self._send(503, {})
        if self.path.startswith("/auth/v1/token"):
            if not self._key_ok(cls.anon_key):
                return self._send(401, {})
            u = cls.users.get(b.get("email"))
            if u and u[0] == b.get("password") and u[1] not in cls.banned:
                return self._send(200, {"access_token": "jwt", "user": {"id": u[1]}})
            return self._send(400, {"error": "invalid_grant"})
        if self.path == "/auth/v1/admin/users":
            if not self._key_ok(cls.service_key):
                return self._send(401, {})
            if b["email"] in cls.users:
                return self._send(422, {"msg": "exists"})
            uid = str(uuid.uuid4()); cls.users[b["email"]] = (b["password"], uid)
            return self._send(200, {"id": uid})
        self._send(404, {})

    def do_PUT(self):
        cls, b = FakeSupabase, self._body()
        if not self._key_ok(cls.service_key):
            return self._send(401, {})
        uid = self.path.rsplit("/", 1)[1]
        for email, (pw, i) in list(cls.users.items()):
            if i == uid:
                if "password" in b:
                    cls.users[email] = (b["password"], i)
                if b.get("ban_duration") == "none":
                    cls.banned.discard(i)
                elif b.get("ban_duration"):
                    cls.banned.add(i)
                return self._send(200, {"id": i})
        self._send(404, {})


class SupabaseMode(Base):
    keys = ("anon-key", "service-key")             # the older JWT-style keys

    @classmethod
    def setUpClass(cls):
        FakeSupabase.anon_key, FakeSupabase.service_key = cls.keys
        FakeSupabase.users, FakeSupabase.banned, FakeSupabase.fail = {}, set(), False
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeSupabase)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.extra_config = {"SUPABASE_URL": f"http://127.0.0.1:{cls.srv.server_port}", "SUPABASE_ANON_KEY": FakeSupabase.anon_key,
                            "SUPABASE_SERVICE_ROLE_KEY": FakeSupabase.service_key}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        FakeSupabase.anon_key, FakeSupabase.service_key = "anon-key", "service-key"

    def setUp(self):
        FakeSupabase.users, FakeSupabase.banned, FakeSupabase.fail = {}, set(), False
        super().setUp()

    def test_login_goes_through_supabase_and_no_password_is_stored_here(self):
        self.assertIn("hrhead@example.test", FakeSupabase.users)
        hashes = {r["password_hash"] for r in self.raw("SELECT password_hash FROM users")}
        self.assertEqual(hashes, {"!supabase"})
        self.assertTrue(all(r["auth_user_id"] for r in self.raw("SELECT auth_user_id FROM users")))
        c = self.app.test_client()
        self.assertEqual(c.post("/api/login", json={"username": "hrhead", "password": "wrong"}, headers=H).status_code, 401)
        self.assertEqual(c.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H).status_code, 200)

    def test_user_created_in_app_is_created_in_supabase_and_can_sign_in(self):
        r = self.call("admin", "post", "/api/users", json={"username": "newbie", "full_name": "New Bie",
                      "email": "newbie@example.test", "role_key": "hr_recruiter", "password": "Strong#Pass123"})
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertIn("newbie@example.test", FakeSupabase.users)
        c = self.app.test_client()
        self.assertEqual(c.post("/api/login", json={"username": "newbie", "password": "Strong#Pass123"}, headers=H).status_code, 200)

    def test_deactivate_bans_in_supabase_and_password_reset_reaches_supabase(self):
        uid = self.call("recruiter1", "get", "/api/me").get_json()["user"]["id"]
        self.call("admin", "put", f"/api/users/{uid}", json={"is_active": False})
        self.assertEqual(len(FakeSupabase.banned), 1)
        self.call("admin", "put", f"/api/users/{uid}", json={"is_active": True, "password": "Another#Pass456"})
        self.assertEqual(FakeSupabase.users["recruiter1@example.test"][0], "Another#Pass456")
        c = self.app.test_client()
        self.assertEqual(c.post("/api/login", json={"username": "recruiter1", "password": "Another#Pass456"}, headers=H).status_code, 200)

    def test_change_own_password(self):
        r = self.call("hrhead", "post", "/api/change-password", json={"current": DEV_PASSWORD, "new": "Changed#Pass789"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(FakeSupabase.users["hrhead@example.test"][0], "Changed#Pass789")
        self.assertEqual(self.call("hrhead", "post", "/api/change-password", json={"current": "bad", "new": "Changed#Pass000"}).status_code, 400)

    def test_supabase_outage_gives_503_not_a_crash(self):
        FakeSupabase.fail = True
        c = self.app.test_client()
        r = c.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H)
        self.assertEqual(r.status_code, 503)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class AssetsPerCandidate(Base):
    """One row per candidate; all of a candidate's raised assets are updated in one save; dates are automatic."""
    approved, cats, raise_req = Phase3Assets.approved, Phase3Assets.cats, Phase3Assets.raise_req

    def test_one_row_per_candidate_with_nested_assets(self):
        a = self.approved()
        b = self.approved(email_id="b@example.com", mobile_number="9000000031")
        self.raise_req(a, ["laptop", "sim", "mouse"])
        self.raise_req(b, ["flowace"])
        r = self.call("itadmin", "get", "/api/assets/candidates").get_json()
        self.assertEqual(r["total"], 2)
        first = next(c for c in r["candidates"] if c["candidate_id"] == a)
        self.assertEqual(len(first["items"]), 3)
        self.assertFalse(first["ready"])
        self.assertEqual(r["summary"]["requested"], 4)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/candidates?q=flowace").get_json()["total"], 1)
        self.assertEqual(self.call("itadmin", "get", "/api/assets/candidates?per_page=1&page=2").get_json()["candidates"][0]["candidate_id"], b)

    def test_update_all_assets_in_one_save_dates_are_automatic(self):
        from datetime import date
        cid = self.approved()
        self.raise_req(cid, ["laptop", "sim", "mouse"])
        items = {i["asset_name"]: i["id"] for i in self.call("itadmin", "get", "/api/assets/items").get_json()["items"]}
        put = lambda user, rows: self.call(user, "put", f"/api/candidates/{cid}/assets", json={"items": rows})  # noqa: E731
        # one bad row rejects the whole save: nothing is half-applied
        r = put("itadmin", [{"id": items["Mouse"], "status": "provided"}, {"id": items["Laptop"], "status": "provided"}])
        self.assertEqual(r.status_code, 422)
        self.assertIn("serial_number", r.get_json()["items"][str(items["Laptop"])]["fields"])
        self.assertEqual(self.call("itadmin", "get", "/api/assets/items?status=provided").get_json()["total"], 0)
        r = put("itadmin", [{"id": items["Mouse"], "status": "provided", "provided_date": "1999-01-01"},
                            {"id": items["Laptop"], "status": "provided", "serial_number": "LN-1"},
                            {"id": items["SIM"], "status": "arranged", "serial_number": "899"}])
        self.assertEqual((r.status_code, r.get_json()["updated"]), (200, 3))
        got = self.call("recruiter1", "get", f"/api/candidates/{cid}/assets").get_json()
        today = date.today().isoformat()
        for i in got["items"]:
            if i["status"] == "provided":
                self.assertEqual((i["provided_date"], i["arranged_date"]), (today, today))
            self.assertNotEqual(i.get("provided_date"), "1999-01-01")
        self.assertEqual(got["summary"]["provided"], 2)
        titles = [n["title"] for n in self.call("recruiter1", "get", "/api/notifications").get_json()["items"]]
        self.assertEqual(titles.count("Asset status update"), 1)                  # one notification for the whole save
        # saving the same values again changes nothing and the provided date stays
        self.assertEqual(put("itadmin", [{"id": items["Mouse"], "status": "provided"}]).get_json()["updated"], 0)
        # an Associate can only touch what is assigned to them
        aid = self.call("itassoc1", "get", "/api/me").get_json()["user"]["id"]
        self.call("itadmin", "post", "/api/assets/assign", json={"item_ids": [items["SIM"]], "assignee_id": aid})
        self.assertEqual(put("itassoc1", [{"id": items["SIM"], "status": "provided", "serial_number": "899"}]).status_code, 200)
        self.assertEqual(put("itassoc1", [{"id": items["Mouse"], "status": "pending"}]).status_code, 404)
        self.assertEqual(put("recruiter1", [{"id": items["Mouse"], "status": "pending"}]).status_code, 403)

class SupabaseNewKeyFormat(SupabaseMode):
    """The same sign-in tests with Supabase's newer sb_publishable_ and sb_secret_ keys, which must travel on the apikey header only."""
    keys = ("sb_publishable_testkey", "sb_secret_testkey")
