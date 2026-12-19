"""Live check of the redesigned dashboard and the drop-reasons editor.  python tests/demo_dashboard_drops.py [port=5070]
Needs a server on that port with the dev users (HrConnect#2026) on a throw-away database."""
import json
import os
import sys
import urllib.request
import http.cookiejar
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "5070"
BASE, PW = f"http://127.0.0.1:{PORT}", "HrConnect#2026"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
os.makedirs(OUT, exist_ok=True)


def step(n, text, ok):
    print(f"{'PASS' if ok else 'FAIL'}  {n}. {text}")
    if not ok:
        sys.exit(1)


class Api:
    def __init__(self, user):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        assert self.call("POST", "/api/login", {"username": user, "password": PW})[0] == 200

    def call(self, method, path, body=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "HRConnect"})
        try:
            r = self.op.open(req)
            return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


rec, head, hradm, adm = Api("recruiter1"), Api("hrhead"), Api("hradmin1"), Api("admin")
day = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731


def cand(name, dept, doj, n):
    v = {"candidate_name": name, "mobile_number": f"98000000{n:02d}", "email_id": f"dash{n}@example.com", "date_of_joining": doj,
         "offered_designation": "Executive", "department": dept, "highest_qualification": "Graduate", "offered_annual_ctc": 480000,
         "current_annual_ctc": 400000, "naps_nats": "No", "business_head": "Business Head 1", "reporting_manager_1": "Manager A",
         "mode_of_work": "Hybrid", "bgv_required": "Yes"}
    s, d = rec.call("POST", "/api/candidates", {"values": v})
    assert s == 201, d
    return d["id"]


a, b, c = cand("Asha Verma", "IT", day(0), 1), cand("Bilal Khan", "Sales", day(3), 2), cand("Chitra Rao", "Finance", day(20), 3)
for x in (a, b):
    head.call("POST", f"/api/candidates/{x}/decision", {"decision": "approve"})
cats = {k["key"]: k["id"] for k in rec.call("GET", "/api/asset-categories")[1]["items"]}
rec.call("POST", f"/api/candidates/{a}/asset-requests", {"items": [{"category_id": cats["laptop"], "required": True}, {"category_id": cats["mouse"], "required": True}]})
hradm.call("POST", f"/api/candidates/{a}/employee-code", {"employee_code": "EMP-DASH-1"})
step(1, "Demo data: 3 candidates (2 approved, 1 waiting), assets and a code for one", True)

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)

    def session(user, w=1280, h=900):
        pg = br.new_page(viewport={"width": w, "height": h}); pg.set_default_timeout(10000)
        pg.goto(BASE + "/"); pg.fill("input[name=username]", user); pg.fill("input[name=password]", PW)
        pg.click("button:has-text('Sign in')"); pg.wait_for_selector(".hero"); pg.wait_for_timeout(700)
        return pg

    # ---- HR Head
    pg = session("hrhead")
    hello = pg.locator(".hello").inner_text()
    step(2, f"Greeting uses the first name: '{hello.strip()}'", "Hema" in hello and ("Good" in hello))
    chips = pg.locator(".attn-chip").all_inner_texts()
    step(3, f"'Needs your attention' chips: {[x.replace(chr(10), ' ') for x in chips]}", any("to approve" in x for x in chips) and any("joining today" in x for x in chips))
    step(4, "Tiles are grouped into 4 compact sections", pg.locator(".dsec").count() == 4)
    step(5, "Empty tiles are shown muted, not hidden", pg.locator(".tile.zero").count() > 0 and pg.locator(".tile:not(.zero)").count() > 0)
    step(6, "Charts: 3 cards, 9 month columns, this month highlighted",
         pg.locator(".chart").count() == 3 and pg.locator(".cols .col").count() == 9 and pg.locator(".col.now").count() == 1)
    pg.screenshot(path=f"{OUT}/36_dashboard_hrhead.png", full_page=True)
    pg.locator(".attn-chip", has_text="to approve").click(); pg.wait_for_selector("table"); pg.wait_for_timeout(600)
    step(7, "Clicking the 'to approve' chip opens the waiting candidates", pg.locator("tbody tr").count() == 1 and "Chitra" in pg.locator("tbody").inner_text())
    pg.locator("a[data-r=dashboard]").click(timeout=30000); pg.wait_for_selector(".hero"); pg.wait_for_timeout(500)
    pg.locator(".tile", has_text="Total Candidates").click(); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    step(8, "Clicking a tile opens the matching list (all 3 candidates)", pg.locator("tbody tr").count() == 3)

    # ---- other roles see their own work only
    rp = session("recruiter1")
    rchips = " ".join(rp.locator(".attn-chip").all_inner_texts())
    step(9, f"Recruiter is not told to approve; sees only own charts: chips='{rchips.replace(chr(10), ' ')}'",
         "to approve" not in rchips and rp.locator(".chart").count() == 2)
    ip = session("itadmin")
    ichips = " ".join(ip.locator(".attn-chip").all_inner_texts())
    step(10, f"IT Admin is asked about new asset requests: '{ichips.replace(chr(10), ' ')}'", "new asset requests" in ichips and "to approve" not in ichips)
    ip.screenshot(path=f"{OUT}/37_dashboard_itadmin.png", full_page=True)
    sp = session("itassoc1")
    step(11, "IT Associate has no charts and no approval chip", sp.locator(".chart").count() == 0 and "approve" not in sp.locator(".attn").inner_text())
    ap = session("admin")
    step(12, "Super Admin sees 3 charts; the empty IT-workload chart is hidden, so nothing says 'No data yet'",
         ap.locator(".chart").count() == 3 and ap.locator(".chart .empty").count() == 0)

    # ---- phone
    ph = session("hrhead", 390, 800)
    over = ph.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    ph.screenshot(path=f"{OUT}/38_dashboard_phone.png", full_page=True)
    step(13, f"Phone 390 px: no sideways scroll ({over}px)", over <= 1)
    ph.close()

    # ---- drop reasons editor
    pg = ap
    pg.click("a[data-r=settings]"); pg.wait_for_selector("#dropCard .dropr"); pg.wait_for_timeout(500)
    base = pg.locator("#dropCard .drin").evaluate_all("els => els.map(e => e.value)")
    step(14, f"Drop reasons card lists the current {len(base)} reasons; Save is off until something changes",
         len(base) >= 5 and pg.locator("[data-act=drSave]").is_disabled())
    pg.fill("#drNew", "Salary mismatch"); pg.click("button[data-act=drAdd]"); pg.wait_for_timeout(200)
    step(15, "A reason can be added, and Save turns on", pg.locator("#dropCard .drin").count() == len(base) + 1 and pg.locator("[data-act=drSave]").is_enabled())
    pg.fill("#drNew", "salary MISMATCH"); pg.click("button[data-act=drAdd]"); pg.wait_for_timeout(300)
    step(16, "The same reason in other capitals is refused", pg.locator("#dropCard .drin").count() == len(base) + 1 and "already" in pg.locator("#toast").inner_text())
    pg.click(f"#dropCard [data-act=drMove][data-i='{len(base)}'][data-d='-1']"); pg.wait_for_timeout(200)
    pg.locator("#dropCard .drin").nth(0).fill("Candidate declined the offer (changed)")
    pg.click("#dropCard [data-act=drDel][data-i='1']"); pg.wait_for_timeout(200)
    pg.screenshot(path=f"{OUT}/39_drop_reasons_editing.png")
    shown = pg.locator("#dropCard .drin").evaluate_all("els => els.map(e => e.value)")
    pg.locator("#dropCard .drin").nth(2).fill("x")
    pg.click("button[data-act=drSave]"); pg.wait_for_timeout(500)
    step(17, "A 1-letter reason is refused and nothing is saved", "2 to 80" in pg.locator("#toast").inner_text() and adm.call("GET", "/api/drop-reasons")[1]["items"] == base)
    pg.locator("#dropCard .drin").nth(2).fill(shown[2])
    pg.click("button[data-act=drSave]"); pg.wait_for_selector("text=Drop reasons saved"); pg.wait_for_timeout(500)
    saved = adm.call("GET", "/api/drop-reasons")[1]["items"]
    step(18, f"Saved in the server, in the order shown ({len(saved)} reasons, new one at position {saved.index('Salary mismatch') + 1})",
         saved == shown and "Salary mismatch" in saved and saved[0].endswith("(changed)"))
    pg.click("a[data-r=dashboard]"); pg.wait_for_selector(".hero"); pg.click("a[data-r=settings]"); pg.wait_for_selector("#dropCard .dropr")
    step(19, "It is still there after leaving the page", pg.locator("#dropCard .drin").evaluate_all("els => els.map(e => e.value)") == saved)
    pg.locator("#dropCard .drin").nth(0).fill("Temporary edit"); pg.click("button[data-act=drReset]"); pg.wait_for_timeout(200)
    step(20, "Discard changes puts the saved list back", pg.locator("#dropCard .drin").nth(0).input_value() == saved[0])
    pg.screenshot(path=f"{OUT}/40_drop_reasons_saved.png")

    # ---- the new list is what HR sees when dropping
    hp = session("hrhead")
    hp.click("a[data-r=candidates]"); hp.wait_for_selector("tbody tr"); hp.locator("tbody tr").first.locator("button[data-act=menu]").click()
    hp.locator("button[data-act=dropDialog]:visible").first.click(); hp.wait_for_selector("form[data-form=drop]")
    opts = hp.locator("form[data-form=drop] select[name=reason] option").all_inner_texts()
    step(21, "HR Head's drop dialog shows the new list", "Salary mismatch" in opts and "Candidate declined the offer (changed)" in opts)
    step(22, "HR Head cannot see the Settings screen or the editor", hp.locator("a[data-r=settings]").count() == 0)
    br.close()
print("\nDashboard and drop-reasons checks passed.")
