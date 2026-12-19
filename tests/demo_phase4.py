"""Phase 4 live demo data + screenshots against a running server (after demo_walkthrough.py).
   python tests/demo_phase4.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright  # noqa: E402
import demo_walkthrough as w  # noqa: E402,F401  (runs phase 1-3 flow, creates one approved candidate)

c = w.Client
hradm, itadm, it, rec = c().login("hradmin1"), c().login("itadmin"), c().login("itassoc1"), c().login("recruiter1")
cid = w.cid
w.step(22, "HR Admin enters Employee Code", hradm.call("POST", f"/api/candidates/{cid}/employee-code", {"employee_code": "emp-" + w.tag})[0] == 201)
s, d = itadm.call("GET", "/api/email-tasks")
tid = d["items"][0]["id"]
s, me = it.call("GET", "/api/me")
w.step(23, "IT Admin sees the email task and assigns it", itadm.call("POST", "/api/email-tasks/assign", {"task_ids": [tid], "assignee_id": me["user"]["id"]})[0] == 200)
w.step(24, "IT Associate creates the email ID", it.call("PUT", f"/api/email-tasks/{tid}", {"official_email": f"demo.candidate{w.tag}@company.com", "remarks": "Mailbox ready"})[0] == 200)
s, d = hradm.call("GET", f"/api/candidates/{cid}/employee")
w.step(25, f"HR Admin sees the email: {d['email']['official_email']} ({d['email']['status']})", d["email"]["status"] == "created")
w.step(26, "IT Associate edits the email ID (change is recorded)", it.call("PUT", f"/api/email-tasks/{tid}", {"official_email": f"d.candidate{w.tag}@company.com"})[0] == 200)
w.step(27, "Recruiter changes the joining date with a reason", rec.call("POST", f"/api/candidates/{cid}/doj", {"new_doj": "2027-01-11", "reason": "Notice period extended"})[0] == 200)
print("\nPhase 4 steps passed.")

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def login(page, user):
    page.goto("http://127.0.0.1:5050/")
    page.fill("input[name=username]", user); page.fill("input[name=password]", w.PW)
    page.click("button:has-text('Sign in')"); page.wait_for_selector(".sidebar"); page.wait_for_timeout(600)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1280, "height": 700})
    login(pg, "hradmin1")
    pg.screenshot(path=f"{OUT}/7_hradmin_dashboard.png")
    pg.click("a[data-r=onboarding]"); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/8_onboarding_queue.png")
    pg.click("a[data-act=view]"); pg.wait_for_selector(".drawer .tabs"); pg.click("button[data-t=employee]"); pg.wait_for_timeout(400)
    pg.screenshot(path=f"{OUT}/9_employee_email_doj.png")
    pg.close()
    pg = b.new_page(viewport={"width": 1280, "height": 620})
    login(pg, "itadmin")
    pg.click("a[data-r=it_email]"); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/10_it_email_queue.png")
    b.close()
print("screens saved")
