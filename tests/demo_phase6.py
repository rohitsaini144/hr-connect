"""Phase 6 live demo: Super Admin changes the form and notification rules through the real UI.  python tests/demo_phase6.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright  # noqa: E402
import demo_walkthrough as w  # noqa: E402  (creates candidate 1 and its history first)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
BASE = "http://127.0.0.1:5050/"


def login(page, user):
    page.goto(BASE)
    page.fill("input[name=username]", user); page.fill("input[name=password]", w.PW)
    page.click("button:has-text('Sign in')"); page.wait_for_selector(".sidebar"); page.wait_for_timeout(500)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1280, "height": 760})
    login(pg, "admin")
    pg.click("a[data-r=form_builder]"); pg.wait_for_selector("text=Version history"); pg.wait_for_timeout(400)
    pg.screenshot(path=f"{OUT}/16_form_builder.png")

    # add a required text field with a max length
    pg.click("button[data-act=fbAdd]"); pg.wait_for_selector("form[data-form=field]")
    pg.fill("input[name=label]", "PAN Number"); pg.check("input[name=is_required]"); pg.fill("input[name=max_length]", "10")
    pg.click("button:has-text('Apply to draft')"); pg.wait_for_selector("text=unpublished changes")
    w.step(37, "New field 'PAN Number' added to the draft form", pg.locator("tr:has-text('pan_number')").count() == 1)

    # replace the sample Business Head list with real names
    pg.click("tr:has-text('business_head') button[data-act=fbEdit]"); pg.wait_for_selector("textarea[name=options]")
    pg.fill("textarea[name=options]", "Real Head One\nReal Head Two")
    pg.click("button:has-text('Apply to draft')"); pg.wait_for_timeout(300)
    pg.screenshot(path=f"{OUT}/17_form_builder_draft.png")
    pg.click("button[data-act=fbPublish]"); pg.wait_for_selector("text=v2"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/18_form_builder_published.png")
    w.step(38, "Published as version 2 (version history shows v2 current)", pg.locator("tr:has-text('v2') .pill:has-text('current')").count() == 1)

    # a recruiter now sees the new field and the new options
    rp = b.new_page(viewport={"width": 1280, "height": 760})
    login(rp, "recruiter1")
    rp.click("a[data-r=candidates]"); rp.wait_for_selector("button[data-act=addCand]"); rp.click("button[data-act=addCand]")
    rp.wait_for_selector("form[data-form=candidate]"); rp.wait_for_timeout(400)
    opts = rp.locator("select[name=business_head] option").all_inner_texts()
    w.step(39, f"Recruiter's form shows PAN Number and the new Business Head list {opts[1:]}",
           rp.locator("input[name=pan_number]").count() == 1 and opts[1:] == ["Real Head One", "Real Head Two"])
    rp.locator("input[name=pan_number]").scroll_into_view_if_needed()
    rp.screenshot(path=f"{OUT}/19_recruiter_form_new_field.png")
    s, d = w.rec.call("POST", "/api/candidates", {"values": {"candidate_name": "X Y"}})
    w.step(40, "Server enforces the new required field (422 lists pan_number)", s == 422 and "pan_number" in d["fields"])
    rp.close()

    # notification rules: turn one event off in the UI, then read it back from the API
    pg.click("a[data-r=settings]"); pg.wait_for_selector("#ruleCard table"); pg.wait_for_timeout(500)
    pg.locator("#ruleCard").scroll_into_view_if_needed()
    pg.locator("#ruleCard").screenshot(path=f"{OUT}/20_notification_rules.png")
    pg.uncheck("tr[data-ev=candidate_approved] .rl-on"); pg.wait_for_selector("text=Rule saved"); pg.wait_for_timeout(300)
    s, d = w.admin.call("GET", "/api/notification-rules")
    w.step(41, "Turning 'Candidate approved' off in the UI saved the rule", not next(i for i in d["items"] if i["event"] == "candidate_approved")["enabled"])
    pg.close()

    # notification history for HR Head
    hp = b.new_page(viewport={"width": 1280, "height": 700})
    login(hp, "hrhead")
    hp.click("button[data-act=bell]"); hp.wait_for_selector("button[data-act=notifAll]"); hp.click("button[data-act=notifAll]")
    hp.wait_for_selector("text=Notification history"); hp.wait_for_timeout(400)
    hp.screenshot(path=f"{OUT}/21_notification_history.png")
    b.close()
print("\nPhase 6 steps passed. Screens saved.")
