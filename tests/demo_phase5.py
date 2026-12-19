"""Phase 3 (asset rows) + Phase 5 live demo and screenshots against a running server.  python tests/demo_phase5.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright  # noqa: E402
import demo_walkthrough as w  # noqa: E402  (steps 1-21: candidate 1 approved, assets raised, laptop provided)

C, step, tag = w.Client, w.step, w.tag
hradm, itadm, rec, head, admin = C().login("hradmin1"), C().login("itadmin"), C().login("recruiter1"), C().login("hrhead"), C().login("admin")
cid = w.cid


def acts(cand):
    s, d = hradm.call("GET", f"/api/candidates/{cand}/onboarding")
    return d, {t["key"]: t for t in d["tasks"]}


# --- asset page: update ALL assets of one candidate in one save, no dates typed
s, d = itadm.call("GET", f"/api/candidates/{cid}/assets")
rows = [{"id": i["id"], "status": "provided", **({"serial_number": "SIM-" + tag} if i["needs_serial"] else {})} for i in d["items"]]
s, d = itadm.call("PUT", f"/api/candidates/{cid}/assets", {"items": rows})
step(22, f"IT Admin saves all of candidate 1's assets in one go (updated {d.get('updated')})", s == 200)
s, d = rec.call("GET", f"/api/candidates/{cid}/assets")
step(23, "Every asset is Provided and the date was captured automatically", d["ready"] and all(i["provided_date"] for i in d["items"]))

# --- code + email
step(24, "HR Admin enters Employee Code", hradm.call("POST", f"/api/candidates/{cid}/employee-code", {"employee_code": "EMP-" + tag})[0] == 201)
s, d = itadm.call("GET", "/api/email-tasks")
step(25, "IT creates the official email", itadm.call("PUT", f"/api/email-tasks/{d['items'][0]['id']}", {"official_email": f"demo{tag}@company.com"})[0] == 200)
t, _ = acts(cid)
step(26, f"Still under process; pending: {t['pending']}", t["status"] == "under_process" and len(t["pending"]) == 3)
for key, who in (("induction", hradm), ("hr_one", hradm)):
    step(27, f"{key} marked completed by HR", who.call("PUT", f"/api/candidates/{cid}/onboarding/{acts(cid)[1][key]['activity_id']}", {"status": "completed"})[0] == 200)
step(28, "HR Admin cannot mark TalentRecruit (Super Admin only)", hradm.call("PUT", f"/api/candidates/{cid}/onboarding/{acts(cid)[1]['talentrecruit']['activity_id']}", {"status": "completed"})[0] == 403)
step(29, "Super Admin completes TalentRecruit", admin.call("PUT", f"/api/candidates/{cid}/onboarding/{acts(cid)[1]['talentrecruit']['activity_id']}", {"status": "completed"})[0] == 200)
t, _ = acts(cid)
step(30, f"Onboarding COMPLETE while BGV is still pending (bgv task: {t['tasks'][-1]['status']})", t["status"] == "complete")
step(31, "HR Head records a Negative BGV (remarks required)", head.call("POST", f"/api/candidates/{cid}/bgv", {"status": "negative"})[0] == 422)
step(32, "HR Head records Negative BGV with remarks", head.call("POST", f"/api/candidates/{cid}/bgv", {"status": "negative", "remarks": "Degree could not be verified"})[0] == 200)
t, _ = acts(cid)
step(33, "The completed employee is now BLOCKED, history kept", t["status"] == "blocked")

# --- second candidate: still being worked on; third: dropped
def new_cand(name, email, mobile):
    v = {"candidate_name": name, "mobile_number": mobile, "email_id": email, "date_of_joining": "2027-01-04", "offered_designation": "Executive",
         "department": "Sales", "highest_qualification": "Graduate", "offered_annual_ctc": 480000, "current_annual_ctc": 400000, "naps_nats": "No",
         "business_head": "Business Head 2", "reporting_manager_1": "Manager B", "mode_of_work": "Work from Office", "bgv_required": "No"}
    s, d = rec.call("POST", "/api/candidates", {"values": v})
    head.call("POST", f"/api/candidates/{d['id']}/decision", {"decision": "approve"})
    return d["id"]


c2 = new_cand("Second Joiner " + tag, f"second{tag}@example.com", "97" + tag + "02")
cats = {c["key"]: c["id"] for c in rec.call("GET", "/api/asset-categories")[1]["items"]}
rec.call("POST", f"/api/candidates/{c2}/asset-requests", {"items": [{"category_id": cats[k], "required": True} for k in ("laptop", "mouse", "headphone", "flowace")]})
s, d = itadm.call("GET", f"/api/candidates/{c2}/assets")
lap = next(i for i in d["items"] if i["asset_name"] == "Laptop")
itadm.call("PUT", f"/api/candidates/{c2}/assets", {"items": [{"id": lap["id"], "status": "arranged"}]})
c3 = new_cand("Third Joiner " + tag, f"third{tag}@example.com", "96" + tag + "03")
rec.call("POST", f"/api/candidates/{c3}/asset-requests", {"items": [{"category_id": cats["mouse"], "required": True}]})
step(34, "Recruiter cannot drop a candidate", rec.call("POST", f"/api/candidates/{c3}/drop", {"reason": "Not reachable", "remarks": "no answer"})[0] == 403)
step(35, "HR Head drops candidate 3 with reason and remarks", head.call("POST", f"/api/candidates/{c3}/drop", {"reason": "Accepted another offer", "remarks": "Joined a competitor"})[0] == 200)
s, d = itadm.call("GET", "/api/assets/candidates")
names = [c["candidate_name"] for c in d["candidates"]]
step(36, f"Dropped candidate left the asset queue; asset rows: {names}", len(names) == 2 and not any("Third" in n for n in names))
print("\nPhase 5 steps passed.")

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def login(page, user):
    page.goto("http://127.0.0.1:5050/")
    page.fill("input[name=username]", user); page.fill("input[name=password]", w.PW)
    page.click("button:has-text('Sign in')"); page.wait_for_selector(".sidebar"); page.wait_for_timeout(600)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1280, "height": 720})
    login(pg, "itadmin")
    pg.click("a[data-r=assets]"); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/11_assets_one_row_per_candidate.png")
    pg.click("button[data-act=assetUpdate] >> nth=1"); pg.wait_for_selector(".astrow"); pg.wait_for_timeout(300)
    pg.screenshot(path=f"{OUT}/12_assets_update_dialog.png")
    pg.close()
    pg = b.new_page(viewport={"width": 1280, "height": 760})
    login(pg, "hrhead")
    pg.click("a[data-r=onboarding]"); pg.wait_for_selector("table"); pg.wait_for_timeout(400)
    pg.click("button[data-s=blocked]"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/13_onboarding_blocked_tab.png")
    pg.click("a[data-act=view]"); pg.wait_for_selector(".drawer .tabs"); pg.click("button[data-t=onboarding]"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/14_onboarding_checklist_blocked.png")
    pg.close()
    pg = b.new_page(viewport={"width": 1280, "height": 620})
    login(pg, "hrhead")
    pg.click("a[data-r=candidates]"); pg.wait_for_selector("table"); pg.click("button[data-act=showDropped]"); pg.wait_for_timeout(600)
    pg.screenshot(path=f"{OUT}/15_dropped_candidates.png")
    b.close()
print("screens saved")
