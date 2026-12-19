import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_phase1_2 import Base, H, candidate_values, DEV_PASSWORD  # noqa: E402
from hrconnect import create_app  # noqa: E402
from hrconnect.db import init_schema, connect, MIGRATIONS  # noqa: E402

PUBLIC = {"/api/login", "/api/logout", "/api/me"}


def api_rules(app):
    out = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/"):
            continue
        url = re.sub(r"<(?:int:)?\w+>", "1", rule.rule)
        for m in rule.methods - {"HEAD", "OPTIONS"}:
            out.append((m, url))
    return sorted(out)


class Sweeps(Base):
    """Every API route is checked, so a route added later cannot silently skip the rules."""

    def test_every_api_route_requires_sign_in(self):
        c, bad = self.app.test_client(), []
        rules = api_rules(self.app)
        self.assertGreater(len(rules), 60)             # guards against the sweep silently checking nothing
        for m, url in rules:
            if url in PUBLIC:
                continue
            r = c.open(url, method=m, headers=H, json={} if m != "GET" else None)
            if r.status_code != 401:
                bad.append((m, url, r.status_code))
        self.assertEqual(bad, [], "routes reachable without signing in")

    def test_every_changing_route_demands_the_csrf_header(self):
        c, bad = self.app.test_client(), []
        for m, url in api_rules(self.app):
            if m == "GET":
                continue
            r = c.open(url, method=m, json={})
            if r.status_code != 403:
                bad.append((m, url, r.status_code))
        self.assertEqual(bad, [])
        self.as_("admin")
        r = self.clients["admin"].post("/api/notifications/read-all")             # a signed-in user, header still missing
        self.assertEqual(r.status_code, 403)

    def test_super_admin_only_routes_refuse_every_other_role(self):
        routes = [("GET", "/api/audit"), ("GET", "/api/notification-rules"), ("PUT", "/api/notification-rules/asset_updated"),
                  ("PUT", "/api/reminder-days"), ("POST", "/api/reminders/run"), ("PUT", "/api/form/candidate"),
                  ("GET", "/api/form/candidate/versions"), ("POST", "/api/asset-categories"), ("PUT", "/api/asset-categories/1"),
                  ("POST", "/api/onboarding-activities"), ("PUT", "/api/onboarding-activities/1"),
                  ("PUT", "/api/roles/it_admin/permissions"), ("PUT", "/api/users/2/permissions"), ("POST", "/api/candidates/1/confidential-note")]
        for user in ("hrhead", "hradmin1", "recruiter1", "itadmin", "itassoc1"):
            for m, url in routes:
                r = self.call(user, m.lower(), url, json={})
                self.assertEqual(r.status_code, 403, (user, m, url))

    def test_bad_input_never_causes_a_server_error(self):
        c = self.app.test_client()
        for raw in ("{bad json", "[1,2,3]", '"text"', "", "null"):
            r = c.post("/api/login", data=raw, headers={**H, "Content-Type": "application/json"})
            self.assertEqual(r.status_code, 400, raw)
        r = c.post("/api/login", data=json.dumps({"username": "a" * 3_000_000}), headers={**H, "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)
        for payload in ({"username": None, "password": None}, {"username": ["x"], "password": {"a": 1}}, {"username": 5, "password": 6}):
            self.assertEqual(c.post("/api/login", json=payload, headers=H).status_code, 401, payload)
        for q in ("page=abc", "per_page=-5", "per_page=99999999", "sort=;drop", "dir=sideways", "recruiter=x", "doj_from=junk"):
            self.assertEqual(self.call("hrhead", "get", "/api/candidates?" + q).status_code, 200, q)
        self.assertEqual(self.call("hrhead", "get", "/api/candidates/99999999").status_code, 404)
        self.assertEqual(self.call("hrhead", "get", "/api/reports/recruiter_wise?date_from=2026-13-45&page=x").status_code, 200)

    def test_server_errors_hide_details_and_carry_a_request_id(self):
        @self.app.get("/api/_boom")
        def boom():
            raise RuntimeError("secret detail xyz password=hunter2")
        r = self.app.test_client().get("/api/_boom")
        self.assertEqual(r.status_code, 500)
        body = r.get_data(as_text=True)
        self.assertNotIn("secret detail", body)
        self.assertNotIn("hunter2", body)
        self.assertNotIn("Traceback", body)
        self.assertEqual(r.get_json()["request_id"], r.headers["X-Request-ID"])

    def test_security_headers_and_health(self):
        r = self.app.test_client().get("/")
        csp = r.headers["Content-Security-Policy"]
        for part in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'"):
            self.assertIn(part, csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("X-Request-ID", r.headers)
        self.assertNotIn("Strict-Transport-Security", r.headers)                   # only when the site is HTTPS-only
        h = self.app.test_client().get("/healthz")
        self.assertEqual((h.status_code, h.get_json()), (200, {"status": "ok"}))
        self.assertEqual(self.app.test_client().get("/api/me").headers["Cache-Control"], "no-store")
        self.assertEqual(self.app.test_client().get("/static/../instance/secret.key").status_code, 404)
        self.assertEqual(self.app.test_client().get("/static/%2e%2e/manage.py").status_code, 404)

    def test_login_cookie_flags(self):
        c = self.app.test_client()
        r = c.post("/api/login", json={"username": "admin", "password": DEV_PASSWORD}, headers=H)
        cookie = r.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_health_reports_unavailable_when_database_is_gone(self):
        if os.environ.get("HRC_TEST_PG_URL"):
            self.app.config["DATABASE"] = "postgresql://nobody:x@127.0.0.1:1/none"          # nothing listens there
        else:
            self.app.config["DATABASE"] = os.path.join(tempfile.mkdtemp(), "missing-folder", "x.db")   # cannot be opened
        r = self.app.test_client().get("/healthz")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.get_json(), {"status": "unavailable"})


class Throttle(Base):
    extra_config = {"LOGIN_IP_MAX_FAILS": 5}

    def test_one_address_cannot_guess_across_many_usernames(self):
        c = self.app.test_client()
        for i in range(5):
            self.assertEqual(c.post("/api/login", json={"username": f"nobody{i}", "password": "x"}, headers=H).status_code, 401)
        r = c.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H)     # even the right password
        self.assertEqual(r.status_code, 429)
        other = self.app.test_client()
        r = other.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H,
                       environ_overrides={"REMOTE_ADDR": "10.9.8.7"})                                    # a different address is fine
        self.assertEqual(r.status_code, 200)

    def test_successful_logins_do_not_count(self):
        for _ in range(8):
            c = self.app.test_client()
            self.assertEqual(c.post("/api/login", json={"username": "hrhead", "password": DEV_PASSWORD}, headers=H).status_code, 200)

    def test_wrong_passwords_on_real_accounts_count_too(self):
        c = self.app.test_client()
        for u in ("recruiter1", "recruiter2", "recruiter3", "hradmin1", "hradmin2"):
            c.post("/api/login", json={"username": u, "password": "wrong"}, headers=H)
        self.assertEqual(c.post("/api/login", json={"username": "admin", "password": DEV_PASSWORD}, headers=H).status_code, 429)


class Sessions(Base):
    def login_new(self, user, pw=DEV_PASSWORD):
        c = self.app.test_client()
        self.assertEqual(c.post("/api/login", json={"username": user, "password": pw}, headers=H).status_code, 200)
        return c

    def signed_in(self, c):
        return c.get("/api/me").get_json()["loggedIn"]

    def test_admin_password_reset_ends_every_session_of_that_user(self):
        a, b = self.login_new("recruiter1"), self.login_new("recruiter1")
        uid = a.get("/api/me").get_json()["user"]["id"]
        self.assertTrue(self.signed_in(a) and self.signed_in(b))
        self.call("admin", "put", f"/api/users/{uid}", json={"password": "Fresh#Pass12345"})
        self.assertFalse(self.signed_in(a))
        self.assertFalse(self.signed_in(b))
        self.assertTrue(self.signed_in(self.login_new("recruiter1", "Fresh#Pass12345")))

    def test_changing_own_password_ends_other_sessions_but_not_this_one(self):
        a, b = self.login_new("hrhead"), self.login_new("hrhead")
        r = a.post("/api/change-password", json={"current": DEV_PASSWORD, "new": DEV_PASSWORD}, headers=H)
        self.assertEqual(r.status_code, 400)                                       # same password refused
        r = a.post("/api/change-password", json={"current": DEV_PASSWORD, "new": "Another#Pass2026"}, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.signed_in(a))
        self.assertFalse(self.signed_in(b))
        acts = [e["action"] for e in self.call("admin", "get", "/api/audit").get_json()["entries"]]
        self.assertIn("password_changed", acts)

    def test_deactivation_and_role_change_end_sessions(self):
        a, b = self.login_new("recruiter2"), self.login_new("itassoc1")
        ua, ub = a.get("/api/me").get_json()["user"]["id"], b.get("/api/me").get_json()["user"]["id"]
        self.call("admin", "put", f"/api/users/{ua}", json={"is_active": False})
        self.call("admin", "put", f"/api/users/{ub}", json={"role_key": "hr_recruiter"})
        self.assertFalse(self.signed_in(a))
        self.assertFalse(self.signed_in(b))
        self.call("admin", "put", f"/api/users/{ua}", json={"is_active": True})
        self.assertFalse(self.signed_in(a))                                         # an old cookie never revives

    def test_a_forged_or_tampered_cookie_is_rejected(self):
        c = self.login_new("admin")
        cookie = c.get_cookie("session")
        c2 = self.app.test_client()
        c2.set_cookie("session", cookie.value[:-3] + ("AAA" if not cookie.value.endswith("AAA") else "BBB"))
        self.assertFalse(self.signed_in(c2))
        c3 = self.app.test_client()
        c3.set_cookie("session", "eyJ1aWQiOjF9.AAAAAA.BBBBBB")
        self.assertEqual(c3.get("/api/users").status_code, 401)


class Production(unittest.TestCase):
    def make(self, **cfg):
        old = os.environ.pop("HRC_TEST_FAST_HASH", None)
        try:
            base = {"DATABASE": os.path.join(tempfile.mkdtemp(), "p.db"), "TESTING": True, "ENVIRONMENT": "production"}
            return create_app({**base, **cfg})
        finally:
            if old:
                os.environ["HRC_TEST_FAST_HASH"] = old

    def test_unsafe_production_settings_stop_the_app_from_starting(self):
        with self.assertRaises(RuntimeError) as cm:
            self.make()
        msg = str(cm.exception)
        for part in ("HRC_SECURE_COOKIES", "HRC_SECRET_KEY", "DATABASE_URL"):
            self.assertIn(part, msg)
        with self.assertRaises(RuntimeError):
            self.make(SECRET_KEY="short", SESSION_COOKIE_SECURE=True)
        os.environ["HRC_TEST_FAST_HASH"] = "1"
        try:
            os.environ["HRC_ALLOW_SQLITE"] = "1"
            with self.assertRaises(RuntimeError) as cm:
                old = os.environ.pop("HRC_TEST_FAST_HASH")
                os.environ["HRC_TEST_FAST_HASH"] = old
                create_app({"DATABASE": os.path.join(tempfile.mkdtemp(), "q.db"), "ENVIRONMENT": "production",
                            "SECRET_KEY": "k" * 40, "SESSION_COOKIE_SECURE": True})
            self.assertIn("FAST_HASH", str(cm.exception))
        finally:
            os.environ.pop("HRC_ALLOW_SQLITE", None)

    def test_a_safe_production_configuration_starts_and_sends_hsts(self):
        os.environ["HRC_ALLOW_SQLITE"] = "1"
        try:
            app = self.make(SECRET_KEY="k" * 40, SESSION_COOKIE_SECURE=True)
        finally:
            os.environ.pop("HRC_ALLOW_SQLITE", None)
        r = app.test_client().get("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertIn("max-age=31536000", r.headers["Strict-Transport-Security"])
        self.assertIn("Secure", app.test_client().post("/api/login", json={"username": "x", "password": "y"}, headers=H).headers.get("Set-Cookie", "Secure"))


class Upgrades(unittest.TestCase):
    def cols(self, path):
        c = sqlite3.connect(path)
        try:
            return [r[1] for r in c.execute("PRAGMA table_info(users)")]
        finally:
            c.close()

    def test_an_old_database_is_upgraded_in_place_and_keeps_its_data(self):
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        init_schema(path)
        c = sqlite3.connect(path)
        c.execute("INSERT INTO roles(key,name) VALUES('r','R')")
        c.execute("INSERT INTO users(username,full_name,email,password_hash,role_key,created_at,updated_at) VALUES('u','U','u@x.io','h','r','t','t')")
        c.execute("ALTER TABLE users DROP COLUMN session_version")          # make it look like it was before this phase
        c.execute("ALTER TABLE users DROP COLUMN must_change_password")
        c.execute("DELETE FROM schema_migrations")
        c.commit(); c.close()
        self.assertNotIn("session_version", self.cols(path))
        self.assertNotIn("must_change_password", self.cols(path))
        init_schema(path)
        self.assertIn("session_version", self.cols(path))
        self.assertIn("must_change_password", self.cols(path))
        db = connect(path)
        row = db.execute("SELECT username, session_version, must_change_password FROM users").fetchone()
        self.assertEqual((row["username"], row["session_version"], row["must_change_password"]), ("u", 0, 0))   # existing people are not forced
        self.assertEqual([r["version"] for r in db.execute("SELECT version FROM schema_migrations")], [m[0] for m in MIGRATIONS])
        db.close()
        init_schema(path)                                                    # running again changes nothing and does not fail
        init_schema(path)

    def test_default_permissions_can_be_synced_without_removing_anything(self):
        base = Base("run")
        base.setUp()
        try:
            base.raw("DELETE FROM role_permissions WHERE role_key='hr_admin' AND module_key='assets' AND action='create'")
            base.raw("INSERT INTO role_permissions VALUES('hr_recruiter','users','view')")      # a deliberate extra grant
            from hrconnect.seed import sync_default_permissions
            db = connect(base.target)
            added = sync_default_permissions(db)
            db.close()
            self.assertEqual(added, ["hr_admin: assets.create"])
            left = base.raw("SELECT 1 FROM role_permissions WHERE role_key='hr_recruiter' AND module_key='users' AND action='view'")
            self.assertEqual(len(left), 1)
            db = connect(base.target)
            self.assertEqual(sync_default_permissions(db), [])
            db.close()
        finally:
            pass

    @unittest.skipIf(os.environ.get("HRC_TEST_PG_URL"), "SQLite backup command only")
    def test_sqlite_backup_verifies_and_a_damaged_copy_is_caught(self):
        import manage
        base = Base("run")
        base.setUp()
        base.new_candidate()
        dest = os.path.join(tempfile.mkdtemp(), "b.db")
        src, dst = sqlite3.connect(base.target), sqlite3.connect(dest)
        src.backup(dst); src.close(); dst.close()
        with self.assertRaises(SystemExit) as cm:
            manage.cmd_verify_backup(dest)
        self.assertEqual(cm.exception.code, 0)
        c = sqlite3.connect(dest)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 1)
        c.close()
        bad = os.path.join(tempfile.mkdtemp(), "bad.db")
        data = open(dest, "rb").read()
        open(bad, "wb").write(data[: len(data) // 2])
        with self.assertRaises((SystemExit, sqlite3.DatabaseError)) as cm:
            manage.cmd_verify_backup(bad)
        if isinstance(cm.exception, SystemExit):
            self.assertNotEqual(cm.exception.code, 0)


class PasswordCommands(unittest.TestCase):
    """create-superadmin, test-login and reset-password, run as a person would run them (typed input)."""

    def run_cmd(self, db, *args, text=""):
        import subprocess
        env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "HRC_TEST_PG_URL")}
        env.update(HRC_DATABASE=db, HRC_TEST_FAST_HASH="1", HRC_ENV="development")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run([sys.executable, "manage.py", *args], cwd=root, env=env, input=text, text=True, capture_output=True, timeout=120)

    def flag(self, db, username):
        c = sqlite3.connect(db)
        try:
            return c.execute("SELECT must_change_password FROM users WHERE username=?", (username,)).fetchone()[0]
        finally:
            c.close()

    def test_cli_passwords_are_not_forced_unless_asked(self):
        db = os.path.join(tempfile.mkdtemp(), "cli2.db")
        self.run_cmd(db, "create-superadmin", "--visible", text="boss\nBig Boss\nboss@example.com\nGood#Pass12345\n")
        self.assertEqual(self.flag(db, "boss"), 0)                                      # the person chose it themselves
        self.run_cmd(db, "reset-password", "boss", "--visible", "--temporary", text="Temp#Pass12345\n")
        self.assertEqual(self.flag(db, "boss"), 1)
        self.run_cmd(db, "reset-password", "boss", "--visible", text="Mine#Pass12345\n")
        self.assertEqual(self.flag(db, "boss"), 0)

    def test_create_test_and_reset(self):
        db = os.path.join(tempfile.mkdtemp(), "cli.db")
        r = self.run_cmd(db, "create-superadmin", "--visible", text="boss\nBig Boss\nboss@example.com\nWeak\nGood#Pass12345\n")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertIn("password", r.stdout.lower())                              # the weak one was refused, the second accepted
        self.assertIn("Super Admin created", r.stdout)
        ok = self.run_cmd(db, "test-login", "--visible", text="boss\nGood#Pass12345\n")
        self.assertEqual(ok.returncode, 0)
        self.assertIn("CORRECT", ok.stdout)
        bad = self.run_cmd(db, "test-login", "--visible", text="boss\nGood#Pass12346\n")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("WRONG", bad.stdout)
        self.assertNotIn("Good#Pass", bad.stdout + bad.stderr)                   # the password is never printed back
        none = self.run_cmd(db, "test-login", "--visible", text="ghost\nGood#Pass12345\n")
        self.assertEqual(none.returncode, 1)
        self.assertEqual(self.run_cmd(db, "reset-password", "nobody", "--visible", text="Fresh#Pass12345\n").returncode, 1)
        r = self.run_cmd(db, "reset-password", "boss", "--visible", text="Fresh#Pass12345\n")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(self.run_cmd(db, "test-login", "--visible", text="boss\nGood#Pass12345\n").returncode, 1)     # old password stops working
        self.assertEqual(self.run_cmd(db, "test-login", "--visible", text="boss\nFresh#Pass12345\n").returncode, 0)
        dup = self.run_cmd(db, "create-superadmin", "--visible", text="boss\nAgain\nboss2@example.com\nGood#Pass12345\n")
        self.assertNotEqual(dup.returncode, 0)                                   # a clear failure, not a crash trace
        self.assertNotIn("Traceback", dup.stderr)


class Integrity(Base):
    def approved(self, **over):
        cid = self.new_candidate("recruiter1", **over)
        self.call("hrhead", "post", f"/api/candidates/{cid}/decision", json={"decision": "approve"})
        return cid

    def test_database_itself_refuses_duplicate_employee_codes_and_emails(self):
        a = self.approved()
        b = self.approved(email_id="b@example.com", mobile_number="9000000071")
        self.call("hradmin1", "post", f"/api/candidates/{a}/employee-code", json={"employee_code": "EMP-1"})
        with self.assertRaises(Exception):                                         # bypass the API: the rule must still hold
            self.raw("INSERT INTO employee_records(candidate_id,employee_code,created_by,created_at) VALUES(?,?,1,'t')", (b, "EMP-1"))
        with self.assertRaises(Exception):
            self.raw("INSERT INTO employee_records(candidate_id,employee_code,created_by,created_at) VALUES(?,?,1,'t')", (a, "EMP-2"))   # one active record each
        self.call("hradmin1", "post", f"/api/candidates/{b}/employee-code", json={"employee_code": "EMP-2"})
        e = self.call("itadmin", "get", "/api/email-tasks").get_json()["items"]
        self.call("itadmin", "put", f"/api/email-tasks/{e[0]['id']}", json={"official_email": "dup@company.com"})
        with self.assertRaises(Exception):
            self.raw("UPDATE email_creation_records SET official_email='dup@company.com' WHERE id=?", (e[1]["id"],))

    def test_asset_unique_per_candidate_is_enforced_in_the_database(self):
        cid = self.approved()
        cats = {c["key"]: c["id"] for c in self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]}
        self.call("recruiter1", "post", f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": cats["mouse"], "required": True}]})
        with self.assertRaises(Exception):
            self.raw("INSERT INTO asset_request_items(request_id,candidate_id,category_id,asset_name,created_at,updated_at) VALUES(1,?,?,'Mouse','t','t')", (cid, cats["mouse"]))

    def test_a_failed_request_leaves_no_half_written_data(self):
        cid = self.approved()
        cats = {c["key"]: c["id"] for c in self.call("recruiter1", "get", "/api/asset-categories").get_json()["items"]}
        self.call("recruiter1", "post", f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": cats["laptop"], "required": True}, {"category_id": cats["mouse"], "required": True}]})
        ids = {i["asset_name"]: i["id"] for i in self.call("itadmin", "get", "/api/assets/items").get_json()["items"]}
        before = len(self.raw("SELECT 1 FROM candidate_activity"))
        r = self.call("itadmin", "put", f"/api/candidates/{cid}/assets", json={"items": [{"id": ids["Mouse"], "status": "arranged"}, {"id": ids["Laptop"], "status": "provided"}]})
        self.assertEqual(r.status_code, 422)                                       # laptop needs a serial number
        self.assertEqual(len(self.raw("SELECT 1 FROM candidate_activity")), before)
        self.assertEqual(self.raw("SELECT status FROM asset_request_items WHERE id=?", (ids["Mouse"],))[0]["status"], "requested")

    def test_parallel_requests_do_not_break_each_other(self):
        for u in ("recruiter1", "hrhead"):
            self.as_(u)
        self.new_candidate()
        errors, lock = [], threading.Lock()

        def worker(user):
            c = self.app.test_client()
            c.post("/api/login", json={"username": user, "password": DEV_PASSWORD}, headers=H)
            for _ in range(8):
                for url in ("/api/candidates", "/api/dashboard", "/api/notifications", "/api/reports/recruiter_wise", "/api/dashboard/charts"):
                    r = c.get(url)
                    if r.status_code >= 500:
                        with lock:
                            errors.append((user, url, r.status_code))
        ts = [threading.Thread(target=worker, args=(u,)) for u in ("recruiter1", "hrhead", "hradmin1", "admin")]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(errors, [])


class FirstSignIn(Base):
    """A person whose password an administrator set must choose their own before doing anything else."""
    TEMP = "Temp#Pass12345"
    BLOCKED = {"/api/me", "/api/logout", "/api/change-password", "/api/login"}

    def make_user(self, username="newhire", role="hr_recruiter"):
        r = self.call("admin", "post", "/api/users", json={"username": username, "full_name": "New Hire", "email": f"{username}@example.test",
                                                          "role_key": role, "password": self.TEMP})
        self.assertEqual(r.status_code, 201, r.get_json())
        c = self.app.test_client()
        self.assertEqual(c.post("/api/login", json={"username": username, "password": self.TEMP}, headers=H).status_code, 200)
        return c

    def test_new_user_can_do_nothing_until_they_choose_a_password(self):
        c = self.make_user()
        self.assertTrue(c.get("/api/me").get_json()["user"]["must_change_password"])
        for url in ("/api/candidates", "/api/dashboard", "/api/notifications", "/api/reports", "/api/asset-categories", "/api/form/candidate"):
            r = c.get(url)
            self.assertEqual((r.status_code, r.get_json().get("code")), (403, "password_change_required"), url)
        r = c.post("/api/candidates", json={"values": candidate_values()}, headers=H)
        self.assertEqual((r.status_code, r.get_json()["code"]), (403, "password_change_required"))
        self.assertEqual(self.raw("SELECT 1 FROM candidates"), [])                         # nothing was saved
        ch = lambda cur, new: c.post("/api/change-password", json={"current": cur, "new": new}, headers=H)  # noqa: E731
        self.assertEqual(ch("wrong", "Fresh#Pass12345").status_code, 400)
        self.assertEqual(ch(self.TEMP, self.TEMP).status_code, 400)                         # must be a different password
        self.assertEqual(ch(self.TEMP, "weak").status_code, 400)
        self.assertEqual(c.get("/api/candidates").status_code, 403)                         # still blocked after failed tries
        self.assertEqual(ch(self.TEMP, "Fresh#Pass12345").status_code, 200)
        self.assertFalse(c.get("/api/me").get_json()["user"]["must_change_password"])
        self.assertEqual(c.get("/api/candidates").status_code, 200)                         # the same browser carries on, no new sign-in
        self.assertEqual(self.raw("SELECT must_change_password FROM users WHERE username=?", ("newhire",))[0]["must_change_password"], 0)
        c2 = self.app.test_client()
        self.assertEqual(c2.post("/api/login", json={"username": "newhire", "password": self.TEMP}, headers=H).status_code, 401)
        self.assertEqual(c2.post("/api/login", json={"username": "newhire", "password": "Fresh#Pass12345"}, headers=H).status_code, 200)
        self.assertFalse(c2.get("/api/me").get_json()["user"]["must_change_password"])

    def test_every_api_route_is_blocked_for_a_person_who_must_change(self):
        c, wrong = self.make_user(), []
        rules = [(m, u) for m, u in api_rules(self.app) if u not in self.BLOCKED]
        self.assertGreater(len(rules), 60)
        for m, url in rules:
            r = c.open(url, method=m, headers=H, json={} if m != "GET" else None)
            if r.status_code != 403 or (r.get_json() or {}).get("code") != "password_change_required":
                wrong.append((m, url, r.status_code))
        self.assertEqual(wrong, [], "routes that a person who must change their password can still reach")

    def test_they_can_sign_out_without_changing(self):
        c = self.make_user()
        self.assertEqual(c.post("/api/logout", headers=H).status_code, 200)
        self.assertFalse(c.get("/api/me").get_json()["loggedIn"])

    def test_admin_reset_forces_a_new_change_but_other_edits_do_not(self):
        c = self.make_user()
        c.post("/api/change-password", json={"current": self.TEMP, "new": "Mine#Pass12345"}, headers=H)
        uid = c.get("/api/me").get_json()["user"]["id"]
        self.assertEqual(self.call("admin", "put", f"/api/users/{uid}", json={"full_name": "New Hire Renamed"}).status_code, 200)
        self.assertEqual(self.raw("SELECT must_change_password FROM users WHERE id=?", (uid,))[0]["must_change_password"], 0)   # a rename does not force anything
        self.assertEqual(self.call("admin", "put", f"/api/users/{uid}", json={"password": "Reset#Pass12345"}).status_code, 200)
        self.assertEqual(self.raw("SELECT must_change_password FROM users WHERE id=?", (uid,))[0]["must_change_password"], 1)
        c3 = self.app.test_client()
        self.assertEqual(c3.post("/api/login", json={"username": "newhire", "password": "Reset#Pass12345"}, headers=H).status_code, 200)
        self.assertEqual(c3.get("/api/candidates").status_code, 403)

    def test_existing_and_development_users_are_not_forced(self):
        for u in ("admin", "hrhead", "recruiter1"):
            c = self.app.test_client()
            c.post("/api/login", json={"username": u, "password": DEV_PASSWORD}, headers=H)
            self.assertFalse(c.get("/api/me").get_json()["user"]["must_change_password"], u)
            self.assertEqual(c.get("/api/dashboard").status_code, 200, u)


if __name__ == "__main__":
    unittest.main(verbosity=2)
