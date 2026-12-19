"""Take screenshots of the running app with the locally installed Chrome. python tests/screenshots.py [outdir]"""
import os
import sys
from playwright.sync_api import sync_playwright

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
os.makedirs(OUT, exist_ok=True)
PW = "HrConnect#2026"


def login(page, user):
    page.goto("http://127.0.0.1:5050/")
    page.fill("input[name=username]", user)
    page.fill("input[name=password]", PW)
    page.click("button:has-text('Sign in')")
    page.wait_for_selector(".sidebar")
    page.wait_for_timeout(600)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    # IT Admin: dashboard + asset management
    pg = b.new_page(viewport={"width": 1280, "height": 760})
    login(pg, "itadmin")
    pg.screenshot(path=f"{OUT}/1_it_dashboard.png")
    pg.click("a[data-r=assets]"); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    pg.screenshot(path=f"{OUT}/2_it_assets.png")
    pg.close()
    # IT Associate: sees only own tasks
    pg = b.new_page(viewport={"width": 1280, "height": 600})
    login(pg, "itassoc1")
    pg.click("a[data-r=assets]"); pg.wait_for_selector("table"); pg.wait_for_timeout(500)
    pg.click("button[data-act=editAsset]"); pg.wait_for_selector("form[data-form=assetedit]")
    pg.screenshot(path=f"{OUT}/3_associate_update.png")
    pg.close()
    # Recruiter: candidate drawer with Assets tab
    pg = b.new_page(viewport={"width": 1280, "height": 760})
    login(pg, "recruiter1")
    pg.click("a[data-r=candidates]"); pg.wait_for_selector("table a[data-act=view]")
    pg.click("table a[data-act=view]"); pg.wait_for_selector(".drawer .tabs")
    pg.click("button[data-t=assets]"); pg.wait_for_timeout(400)
    pg.screenshot(path=f"{OUT}/4_recruiter_assets_tab.png")
    pg.click("button[data-t=activity]"); pg.wait_for_timeout(300)
    pg.screenshot(path=f"{OUT}/5_recruiter_activity.png")
    pg.close()
    # IT Associate: candidate timeline must not show HR Head remarks
    pg = b.new_page(viewport={"width": 1280, "height": 760})
    login(pg, "itassoc1")
    pg.click("a[data-r=candidates]"); pg.wait_for_selector("table a[data-act=view]")
    pg.click("table a[data-act=view]"); pg.wait_for_selector(".drawer .tabs")
    pg.click("button[data-t=activity]"); pg.wait_for_timeout(300)
    pg.screenshot(path=f"{OUT}/6_it_timeline_no_hr_remarks.png")
    b.close()
print("saved to", OUT)
