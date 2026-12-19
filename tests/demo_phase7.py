"""Phase 7 live demo: dashboards with charts, reports with filters, real Excel download.  python tests/demo_phase7.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
import demo_walkthrough as w  # noqa: E402  (candidate 1: approved, assets raised, history)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
rec2, head = w.C().login("recruiter2") if hasattr(w, "C") else w.Client().login("recruiter2"), w.head


def cand(name, dept, bh, doj, email, mobile, who):
    v = {"candidate_name": name, "mobile_number": mobile, "email_id": email, "date_of_joining": doj, "offered_designation": "Executive",
         "department": dept, "highest_qualification": "Graduate", "offered_annual_ctc": 480000, "current_annual_ctc": 400000, "naps_nats": "No",
         "business_head": bh, "reporting_manager_1": "Manager B", "mode_of_work": "Hybrid", "bgv_required": "Yes", "bgv_remarks": "standard"}
    s, d = who.call("POST", "/api/candidates", {"values": v})
    assert s == 201, d
    return d["id"]


from datetime import date, timedelta  # noqa: E402
day = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731
a = cand("Meera Nair " + w.tag, "US Staffing", "Business Head 2", day(9), f"meera{w.tag}@example.com", "95" + w.tag + "11", rec2)
b = cand("Karan Shah " + w.tag, "Sales", "Business Head 1", day(35), f"karan{w.tag}@example.com", "94" + w.tag + "12", rec2)
c = cand("Divya Rao " + w.tag, "Finance", "Business Head 1", day(20), f"divya{w.tag}@example.com", "93" + w.tag + "13", rec2)
for x in (a, b, c):
    head.call("POST", f"/api/candidates/{x}/decision", {"decision": "approve"})
head.call("POST", f"/api/candidates/{a}/bgv", {"status": "negative", "remarks": "Employment dates do not match"})
head.call("POST", f"/api/candidates/{c}/drop", {"reason": "Accepted another offer", "remarks": "Took a higher offer elsewhere"})
w.step(37, "Demo data: 4 candidates across 2 recruiters, one BGV negative, one dropped", True)

s, d = head.call("GET", "/api/reports")
w.step(38, f"HR Head can open {len(d['reports'])} of 15 reports (IT-only report hidden)", len(d["reports"]) == 14)
s, d = w.itadm.call("GET", "/api/reports/bgv_status") if hasattr(w, "itadm") else w.Client().login("itadmin").call("GET", "/api/reports/bgv_status")
w.step(39, "IT Admin is refused the BGV report (403)", s == 403)

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)
    pg = br.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)

    def login(page, user):
        page.goto("http://127.0.0.1:5050/")
        page.fill("input[name=username]", user); page.fill("input[name=password]", w.PW)
        page.click("button:has-text('Sign in')"); page.wait_for_selector(".sidebar"); page.wait_for_timeout(700)

    login(pg, "hrhead")
    pg.wait_for_selector(".chart"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/22_dashboard_charts.png")
    pg.click("a[data-r=reports]"); pg.wait_for_selector(".rpwrap table"); pg.wait_for_timeout(400)
    pg.click("a[data-k=department_wise]"); pg.wait_for_selector("text=Department-wise joining"); pg.wait_for_timeout(400)
    pg.screenshot(path=f"{OUT}/23_report_department.png")
    pg.click("a[data-k=bgv_status]"); pg.wait_for_selector("text=BGV status"); pg.wait_for_timeout(400)
    pg.select_option("select[name=bgv]", "negative"); pg.click("button:has-text('Apply filters')"); pg.wait_for_selector("text=BGV: Negative"); pg.wait_for_timeout(400)
    pg.screenshot(path=f"{OUT}/24_report_bgv_filtered.png")
    with pg.expect_download() as dl:
        pg.click("button[data-act=rpExport]")
    path = os.path.join(OUT, dl.value.suggested_filename)
    dl.value.save_as(path)
    ws = load_workbook(path)["Report"]
    w.step(40, f"Excel downloaded: {dl.value.suggested_filename}, {ws.max_row - 1} row(s), columns {[c.value for c in ws[1]][:4]}", ws.max_row - 1 == 1 and ws["D2"].value == "Negative")
    br.close()
print("\nPhase 7 steps passed. Screens saved.")
