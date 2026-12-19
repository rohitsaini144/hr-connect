"""Open every main screen at phone and tablet width and fail if the page scrolls sideways or the menu cannot be opened.
   python tests/responsive_check.py   (server on 127.0.0.1:5050 with dev users and at least one candidate)"""
import os
import sys

from playwright.sync_api import sync_playwright

PW, OUT = "HrConnect#2026", os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
BASE = "http://127.0.0.1:" + (sys.argv[1] if len(sys.argv) > 1 else "5050") + "/"
SIZES = [("phone", 390, 800), ("tablet", 768, 900)]
bad = []


def menu_open(pg):
    box = pg.locator(".sidebar").bounding_box()          # off-screen menus still count as "visible", so test the position
    return bool(box) and box["x"] >= -1

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)
    for name, w, h in SIZES:
        pg = br.new_page(viewport={"width": w, "height": h})
        pg.set_default_timeout(10000)

        def overflow(where):
            over = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            tag = "OK " if over <= 1 else "WIDE"
            print(f"{tag} {name:6s} {w}px  {where}" + ("" if over <= 1 else f"  (+{over}px sideways)"))
            if over > 1:
                bad.append((name, where, over))

        pg.goto(BASE)
        overflow("login")
        pg.fill("input[name=username]", "admin"); pg.fill("input[name=password]", PW)
        pg.click("button:has-text('Sign in')"); pg.wait_for_selector(".sidebar"); pg.wait_for_timeout(700)
        overflow("dashboard")
        if w < 760:
            pg.click("button[data-act=toggleNav]"); pg.wait_for_timeout(300)
            visible = menu_open(pg)
            print(("OK  " if visible else "FAIL") + f" {name:6s} {w}px  menu opens with the button")
            if not visible:
                bad.append((name, "menu", 0))
            if name == "phone":
                pg.screenshot(path=f"{OUT}/27_phone_menu.png")
        for route in ("candidates", "assets", "onboarding", "it_email", "bgv", "reports", "form_builder", "settings", "users"):
            if w < 760 and not menu_open(pg):
                pg.click("button[data-act=toggleNav]"); pg.wait_for_timeout(250)
            pg.click(f"a[data-r={route}]"); pg.wait_for_timeout(900)
            overflow(route)
            if route == "candidates" and name == "phone":
                pg.screenshot(path=f"{OUT}/28_phone_candidates.png")
        if w < 760 and not menu_open(pg):
            pg.click("button[data-act=toggleNav]"); pg.wait_for_timeout(250)
        pg.click("a[data-r=candidates]")
        pg.wait_for_selector("table a[data-act=view]"); pg.click("table a[data-act=view]"); pg.wait_for_selector(".drawer .tabs"); pg.wait_for_timeout(500)
        overflow("candidate drawer")
        if name == "phone":
            pg.screenshot(path=f"{OUT}/29_phone_drawer.png")
        pg.close()
    br.close()
print("\nRESPONSIVE: " + ("all screens fit" if not bad else f"{len(bad)} screen(s) scroll sideways: {bad}"))
sys.exit(1 if bad else 0)
