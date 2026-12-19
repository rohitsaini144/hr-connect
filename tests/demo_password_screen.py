"""Live check of the profile menu, the Change password screen and the forced first-sign-in change.
   python tests/demo_password_screen.py [port=5070]
Needs a server on that port with the dev users (HrConnect#2026). Use a throw-away database, never the real one.
(Do not use port 5060 or 5061: Chrome refuses them.)"""
import json
import os
import sys
import urllib.request
import http.cookiejar

from playwright.sync_api import sync_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "5070"
BASE, OLD, NEW = f"http://127.0.0.1:{PORT}", "HrConnect#2026", "Brand#NewPass2027"
TEMP, MINE = "Temp#Pass12345", "Mine#Pass2027xy"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
os.makedirs(OUT, exist_ok=True)


def step(n, text, ok):
    print(f"{'PASS' if ok else 'FAIL'}  {n}. {text}")
    if not ok:
        sys.exit(1)


def api(op, method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Requested-With": "HRConnect"})
    try:
        r = op.open(req)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def admin_creates(username, role="hr_recruiter"):
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    assert api(op, "POST", "/api/login", {"username": "admin", "password": OLD})[0] == 200
    s, d = api(op, "POST", "/api/users", {"username": username, "full_name": "New Hire " + username, "email": f"{username}@example.test",
                                          "role_key": role, "password": TEMP})
    assert s == 201, d


def login(pg, user, pw):
    pg.goto(BASE + "/")
    pg.fill("input[name=username]", user); pg.fill("input[name=password]", pw)
    pg.click("button:has-text('Sign in')")


def open_change_dialog(pg):
    pg.click("button[data-act=profileMenu]"); pg.wait_for_selector("#profileMenu:not(.hidden)")
    pg.click("#profileMenu button[data-act=pwDialog]"); pg.wait_for_selector("form[data-form=password]")


with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome", headless=True)
    other = br.new_context().new_page()                      # a second browser: must be signed out after the change
    other.set_default_timeout(10000)
    login(other, "recruiter1", OLD); other.wait_for_selector(".sidebar")

    pg = br.new_page(viewport={"width": 1100, "height": 760})
    pg.set_default_timeout(10000)
    login(pg, "recruiter1", OLD); pg.wait_for_selector(".sidebar")

    # ---- profile menu
    step(1, "The menu is closed until the profile button is clicked", not pg.locator("#profileMenu").is_visible())
    pg.click("button[data-act=profileMenu]"); pg.wait_for_selector("#profileMenu:not(.hidden)")
    menu = pg.locator("#profileMenu").inner_text()
    pg.screenshot(path=f"{OUT}/33_profile_menu.png")
    step(2, "Profile menu shows name, username, role, Change password and Sign out",
         all(x in menu for x in ("Ravi Recruiter", "recruiter1", "HR Recruiter", "Change password", "Sign out")))
    pg.click("body", position={"x": 5, "y": 400}); pg.wait_for_timeout(200)
    step(3, "Clicking elsewhere closes the menu", not pg.locator("#profileMenu").is_visible())
    step(4, "A normal user (not new) is not asked to change anything", pg.locator("form[data-form=password]").count() == 0)

    # ---- change password screen
    open_change_dialog(pg)
    f = "form[data-form=password] "
    pg.fill(f + "input[name=current]", OLD)
    pg.fill(f + "input[name=new]", "short"); pg.fill(f + "input[name=again]", "shorX")
    pg.screenshot(path=f"{OUT}/30_password_rules_live.png")
    step(5, "Rule list ticks live as the person types",
         pg.locator("#pwRules [data-r='1']").inner_text().startswith("○") and pg.locator("#pwRules [data-r='2']").inner_text().startswith("✔"))
    step(6, "A mismatch is shown at once", "different" in pg.locator("#pwMatch").inner_text())
    pg.click(f + "button:has-text('Change password')")
    step(7, "Weak or mismatched entry is stopped on the page", pg.locator("#pwErr").inner_text() != "")
    pg.fill(f + "input[name=new]", NEW); pg.fill(f + "input[name=again]", NEW); pg.fill(f + "input[name=current]", "WrongCurrent#1")
    pg.click(f + "button:has-text('Change password')"); pg.wait_for_timeout(800)
    step(8, f"Wrong current password is refused: '{pg.locator('#pwErr').inner_text()}'", "current" in pg.locator("#pwErr").inner_text().lower())
    pg.fill(f + "input[name=current]", NEW)
    pg.click(f + "button:has-text('Change password')")
    step(9, "Same as current password is refused", "different" in pg.locator("#pwErr").inner_text().lower())
    pg.check("#pwShow")
    step(10, "'Show what I type' reveals the fields", pg.locator(f + "input[name=new]").get_attribute("type") == "text")
    pg.uncheck("#pwShow")
    pg.fill(f + "input[name=current]", OLD)
    pg.click(f + "button:has-text('Change password')"); pg.wait_for_selector("text=Password changed"); pg.wait_for_timeout(500)
    step(11, "Password changed, and this browser stays signed in", pg.locator(".sidebar").count() == 1 and pg.locator("form[data-form=password]").count() == 0)
    other.reload(); other.wait_for_timeout(1200)
    step(12, "The other browser was signed out", other.locator("form[data-form=login]").count() == 1)
    pg.click("button[data-act=profileMenu]"); pg.click("#profileMenu button[data-act=logout]"); pg.wait_for_selector("form[data-form=login]")
    login(pg, "recruiter1", OLD); pg.wait_for_timeout(1000)
    step(13, "Old password no longer signs in", pg.locator("#loginErr").inner_text() != "")
    login(pg, "recruiter1", NEW); pg.wait_for_selector(".sidebar")
    step(14, "New password signs in, with no forced screen", pg.locator("form[data-form=password]").count() == 0)

    # ---- first sign-in of a brand-new person
    admin_creates("newhire1")
    n = br.new_page(viewport={"width": 1100, "height": 760}); n.set_default_timeout(10000)
    login(n, "newhire1", TEMP); n.wait_for_selector("form[data-form=password]"); n.wait_for_timeout(500)
    n.screenshot(path=f"{OUT}/34_first_signin_forced.png")
    step(15, "New person is taken straight to 'Choose your own password'", "Choose your own password" in n.locator("#overlay").inner_text())
    step(16, "The dialog has no close (✕) or Cancel button", n.locator("#overlay .drawer-h button").count() == 0 and n.locator("#overlay button:has-text('Cancel')").count() == 0)
    n.click("#overlay", position={"x": 5, "y": 5}); n.wait_for_timeout(300)
    step(17, "Clicking outside does not close it", n.locator("form[data-form=password]").count() == 1)
    n.keyboard.press("Escape"); n.wait_for_timeout(300)
    step(18, "Pressing Escape does not close it", n.locator("form[data-form=password]").count() == 1)
    step(19, "Nothing from the system is shown behind it", "Total Candidates" not in n.locator("#page").inner_text())
    g = "form[data-form=password] "
    n.fill(g + "input[name=current]", TEMP); n.fill(g + "input[name=new]", TEMP); n.fill(g + "input[name=again]", TEMP)
    n.click(g + "button:has-text('Change password')")
    step(20, "The temporary password cannot be kept", "different" in n.locator("#pwErr").inner_text().lower() and n.locator(g).count() == 1)
    n.fill(g + "input[name=new]", MINE); n.fill(g + "input[name=again]", MINE)
    n.click(g + "button:has-text('Change password')"); n.wait_for_selector(".stat"); n.wait_for_timeout(500)
    step(21, "After choosing a password the dashboard opens at once", n.locator("form[data-form=password]").count() == 0 and n.locator(".stat").count() > 0)
    n.click("button[data-act=profileMenu]"); n.wait_for_selector("#profileMenu:not(.hidden)")
    step(22, "Change password is in the profile menu afterwards", n.locator("#profileMenu button[data-act=pwDialog]").is_visible())
    n.click("#profileMenu button[data-act=logout]"); n.wait_for_selector("form[data-form=login]")
    login(n, "newhire1", TEMP); n.wait_for_timeout(1000)
    step(23, "The temporary password no longer works", n.locator("#loginErr").inner_text() != "")
    login(n, "newhire1", MINE); n.wait_for_selector(".sidebar"); n.wait_for_timeout(500)
    step(24, "Their own password works and nothing is forced again", n.locator("form[data-form=password]").count() == 0)

    admin_creates("newhire2")
    s = br.new_page(viewport={"width": 1100, "height": 760}); s.set_default_timeout(10000)
    login(s, "newhire2", TEMP); s.wait_for_selector("form[data-form=password]")
    s.click("#overlay button:has-text('Sign out')"); s.wait_for_selector("form[data-form=login]")
    step(25, "A new person can sign out without choosing yet", True)
    login(s, "newhire2", TEMP); s.wait_for_selector("form[data-form=password]")
    step(26, "…and is asked again next time", s.locator("#overlay").inner_text().count("Choose your own password") >= 1)

    # ---- phone width
    m = br.new_page(viewport={"width": 390, "height": 800}); m.set_default_timeout(10000)
    login(m, "recruiter1", NEW); m.wait_for_selector(".sidebar"); m.wait_for_timeout(500)
    m.click("button[data-act=profileMenu]"); m.wait_for_timeout(300)
    over = m.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    box = m.locator("#profileMenu").bounding_box()
    m.screenshot(path=f"{OUT}/35_profile_menu_phone.png")
    step(27, f"Phone 390 px: no sideways scroll ({over}px) and the menu fits on screen (x={box['x']:.0f}..{box['x'] + box['width']:.0f})",
         over <= 1 and box["x"] >= 0 and box["x"] + box["width"] <= 391)
    br.close()
print("\nProfile menu and first-sign-in checks passed.")
