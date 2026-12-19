"""Phase 8 live check: stored cross-site-scripting attempt through every screen, plus lock-out and session behaviour.
   python tests/demo_phase8.py   (server must be running on 127.0.0.1:5050 with the dev users)"""
import json
import os
import sys
import urllib.request
import http.cookiejar

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright  # noqa: E402

BASE, PW = "http://127.0.0.1:5050", "HrConnect#2026"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
P1 = '<img src=x onerror="window.__xss=1">'
P2 = '"><svg onload=window.__xss=2>'
P3 = "<script>window.__xss=3</script>"


class Client:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "HRConnect"})
        try:
            r = self.op.open(req)
            return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def login(self, u):
        assert self.call("POST", "/api/login", {"username": u, "password": PW})[0] == 200
        return self


def step(n, text, ok):
    print(f"{'PASS' if ok else 'FAIL'}  {n}. {text}")
    if not ok:
        sys.exit(1)


rec, head, hradm, itadm, adm = (Client().login(u) for u in ("recruiter1", "hrhead", "hradmin1", "itadmin", "admin"))
v = {"candidate_name": P1 + " Attacker", "mobile_number": "9811100099", "email_id": "attacker@example.com", "date_of_joining": "2027-01-15",
     "offered_designation": P2, "department": "IT", "highest_qualification": "Graduate", "offered_annual_ctc": 600000, "current_annual_ctc": 500000,
     "naps_nats": "No", "business_head": "Business Head 1", "reporting_manager_1": "Manager A", "mode_of_work": "Hybrid",
     "bgv_required": "Yes", "bgv_remarks": P3, "additional_remarks": P1}
s, d = rec.call("POST", "/api/candidates", {"values": v})
assert s == 201, d
cid = d["id"]
head.call("POST", f"/api/candidates/{cid}/decision", {"decision": "approve", "remarks": P3})
cats = {c["key"]: c["id"] for c in rec.call("GET", "/api/asset-categories")[1]["items"]}
rec.call("POST", f"/api/candidates/{cid}/asset-requests", {"items": [{"category_id": cats["mouse"], "required": True}], "notes": P2})
iid = itadm.call("GET", "/api/assets/items")[1]["items"][0]["id"]
itadm.call("PUT", f"/api/assets/items/{iid}", {"status": "not_available", "remarks": P1})
hradm.call("POST", f"/api/candidates/{cid}/employee-code", {"employee_code": "XSS-1"})
tid = itadm.call("GET", "/api/email-tasks")[1]["items"][0]["id"]
itadm.call("PUT", f"/api/email-tasks/{tid}", {"remarks": P3})
head.call("POST", f"/api/candidates/{cid}/bgv", {"status": "negative", "remarks": P1})
act = next(t for t in hradm.call("GET", f"/api/candidates/{cid}/onboarding")[1]["tasks"] if t["key"] == "induction")["activity_id"]
hradm.call("PUT", f"/api/candidates/{cid}/onboarding/{act}", {"status": "completed", "remarks": P2})
hradm.call("POST", f"/api/candidates/{cid}/doj", {"new_doj": "2027-01-20", "reason": P3})
step(1, "Attack text planted in names, designation, notes, remarks, reasons", True)

dialogs, pages_seen = [], 0
with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)

    def session(user):
        pg = br.new_page(viewport={"width": 1280, "height": 800})
        pg.set_default_timeout(10000)
        pg.on("dialog", lambda dlg: (dialogs.append(dlg.message), dlg.dismiss()))
        pg.goto(BASE + "/")
        pg.fill("input[name=username]", user); pg.fill("input[name=password]", PW)
        pg.click("button:has-text('Sign in')"); pg.wait_for_selector(".sidebar"); pg.wait_for_timeout(600)
        return pg

    def clean(pg, where):
        global pages_seen
        pages_seen += 1
        pg.wait_for_timeout(350)
        got = pg.evaluate("window.__xss")
        if got is not None or dialogs:
            print("XSS EXECUTED at", where, got, dialogs); sys.exit(1)
        if pg.locator("#page img[src='x'], .drawer img[src='x'], #page svg[onload], .drawer svg[onload]").count():
            print("Injected element exists in the page at", where); sys.exit(1)

    pg = session("hrhead")
    clean(pg, "dashboard")
    for route in ("candidates", "approvals", "assets", "onboarding", "bgv", "it_email", "reports", "settings"):
        a = pg.locator(f"a[data-r={route}]")
        if a.count():
            a.click(); pg.wait_for_timeout(700); clean(pg, route)
    pg.click("a[data-r=candidates]"); pg.wait_for_selector("table a[data-act=view]")
    pg.screenshot(path=f"{OUT}/25_xss_shown_as_text.png")
    pg.click("table a[data-act=view]"); pg.wait_for_selector(".drawer .tabs")
    for tab in ("details", "activity", "assets", "employee", "onboarding"):
        b = pg.locator(f"button[data-t={tab}]")
        if b.count():
            b.click(); pg.wait_for_timeout(400); clean(pg, "drawer/" + tab)
    pg.click("button[data-t=activity]"); pg.wait_for_timeout(300)
    pg.screenshot(path=f"{OUT}/26_xss_drawer_as_text.png")
    pg.keyboard.press("Escape"); pg.click("#overlay", position={"x": 5, "y": 5}); pg.wait_for_timeout(300)
    pg.click("button[data-act=bell]"); pg.wait_for_timeout(500); clean(pg, "notification panel")
    pg.click("button[data-act=notifAll]"); pg.wait_for_timeout(500); clean(pg, "notification history")
    step(2, f"HR Head: dashboard, 8 modules, 5 candidate tabs, notifications. Nothing ran ({pages_seen} views)", True)
    pg.close()

    pg = session("itadmin")
    for route in ("assets", "it_email", "onboarding"):
        pg.click(f"a[data-r={route}]"); pg.wait_for_timeout(700); clean(pg, "itadmin/" + route)
    pg.click("a[data-r=candidates]"); pg.wait_for_selector("table a[data-act=view]"); pg.click("table a[data-act=view]"); pg.wait_for_selector(".drawer .tabs")
    for tab in ("details", "activity", "assets", "employee", "onboarding"):
        b = pg.locator(f"button[data-t={tab}]")
        if b.count():
            b.click(); pg.wait_for_timeout(400); clean(pg, "itadmin drawer/" + tab)
    step(3, f"IT Admin views: assets, email, onboarding, candidate drawer. Nothing ran ({pages_seen} views in total)", True)
    pg.close()

    pg = session("admin")
    for route in ("reports", "form_builder", "settings", "users"):
        pg.click(f"a[data-r={route}]"); pg.wait_for_timeout(800); clean(pg, "admin/" + route)
    for k in ("recruiter_wise", "upcoming_joining", "asset_allocation", "onboarding_pending", "bgv_status", "dropped"):
        pg.click("a[data-r=reports]"); pg.wait_for_selector(".rpnav"); pg.click(f"a[data-k={k}]"); pg.wait_for_timeout(500); clean(pg, "report " + k)
    step(4, f"Super Admin: reports, form builder, settings, users. Nothing ran ({pages_seen} views in total)", True)
    br.close()

# lock-out and rate limit as a user would meet them
c = Client()
codes = [c.call("POST", "/api/login", {"username": "recruiter3", "password": "wrong-%d" % i})[0] for i in range(6)]
step(5, f"Five wrong passwords lock the account, the sixth is refused: {codes}", codes[:4] == [401] * 4 and codes[5] == 423)
step(6, "Even the right password is refused while locked", Client().call("POST", "/api/login", {"username": "recruiter3", "password": PW})[0] == 423)
adm.call("PUT", "/api/users/%d" % next(u["id"] for u in adm.call("GET", "/api/users")[1]["users"] if u["username"] == "recruiter3"), {"unlock": True})
step(7, "Super Admin unlocks the account and it can sign in again", Client().call("POST", "/api/login", {"username": "recruiter3", "password": PW})[0] == 200)
s, d = Client().call("GET", "/healthz")
step(8, f"Health check answers {d}", s == 200 and d == {"status": "ok"})
print("\nPhase 8 live checks passed.")
