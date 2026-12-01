"""Manual browser check (Firefox + selenium): the presence light and its click cycle, the Friends page (add form, ORCID search button, My address), the verified-email controls on the profile,
the presence settings.   .venv/bin/python releases/web/tests/manual_people_ui.py   (screenshots in the temp folder)"""
import os, socket, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from ptorrentd.profile import Profile
from ptorrentd.settings import Settings
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tmp = tempfile.mkdtemp(prefix="peopleui-"); tok = auth.new_token(); configure_server(port, threads=4)
Profile(tmp + "/eng").save({"name": "Alice Example", "emails": ["alice@lab.example.org"], "school_emails": ["alice@uni.example.edu"]}); Settings(tmp + "/eng").patch({"my_address": "100.64.0.1:8801"})
build_app(tmp + "/eng", port, tok, download_dir=tmp + "/dl", phonebook_interval=0)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = Options(); o.add_argument("-headless"); d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
ok = True
def check(label, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label)
def nav(text):
    for e in d.find_elements(By.CSS_SELECTOR, "#sidebar a"):
        if e.text.strip().startswith(text): e.click(); time.sleep(1.5); return
    raise SystemExit("no sidebar entry " + text)
try:
    d.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(3)
    for b in d.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(2)
    lab = lambda: d.find_element(By.ID, "light-label").text
    check(f"the light and its label are in the top right ({lab()})", d.find_element(By.ID, "light").is_displayed() and lab() in ("ONLINE", "PASSIVE", "OFFLINE"))
    r = d.find_element(By.ID, "light").rect; u = d.find_element(By.ID, "usermenu").rect
    check("the light is under the profile button", r["y"] > u["y"] + u["height"] - 4 and abs((r["x"] + r["width"] / 2) - (u["x"] + u["width"] / 2)) < 40)
    seen = []
    for _ in range(4):
        d.find_element(By.ID, "light").click(); time.sleep(0.6); seen.append((lab(), "green" in d.find_element(By.ID, "light").get_attribute("class") and "g" or "yellow" in d.find_element(By.ID, "light").get_attribute("class") and "y" or "r"))
    check(f"one click cycles red, yellow, green, then automatic {seen}", [x[0] for x in seen[:3]] == ["OFFLINE", "PASSIVE", "ONLINE"] and [x[1] for x in seen[:3]] == ["r", "y", "g"])
    d.save_screenshot(tmp + "/light.png")
    nav("Friends")
    page = d.find_element(By.ID, "main").text
    check("Friends page: My address, Add a friend, how friends reach me", all(t in page for t in ("My address", "Add a friend", "How do friends reach me", "Friends (0)")))
    check("no stray 'null' text on the page", "null" not in d.find_element(By.ID, "main").text.split())
    check("My address is filled from settings", d.find_elements(By.CSS_SELECTOR, "input[aria-label='my address']")[0].get_attribute("value") == "100.64.0.1:8801")
    d.execute_script("window.open = (u) => { window.__opened = u; }")
    d.find_element(By.CSS_SELECTOR, "input[aria-label=\"friend's email\"]").send_keys("bob@lab.example.org")
    [b for b in d.find_elements(By.TAG_NAME, "button") if b.text.startswith("Search ORCID")][0].click()
    check("Search ORCID opens orcid.org's search for what was typed", d.execute_script("return window.__opened") == "https://orcid.org/orcid-search/search?searchQuery=bob%40lab.example.org")
    d.find_element(By.CSS_SELECTOR, "input[aria-label=\"friend's address\"]").send_keys("100.64.0.9")
    [b for b in d.find_elements(By.TAG_NAME, "button") if b.text.startswith("Send friend request")][0].click()
    for _ in range(20):                                                        # the request to an unreachable address takes its 6 s timeout
        time.sleep(0.5)
        if "Requests you sent" in d.find_element(By.ID, "main").text: break
    check("an unreachable friend: request kept, reason shown", "Requests you sent" in d.find_element(By.ID, "main").text and "not delivered" in d.find_element(By.ID, "main").text)
    d.save_screenshot(tmp + "/friends.png")
    d.execute_script("location.hash='profile'"); time.sleep(2.5)
    nav("Users")                                                               # make sure the page router is alive, then the profile through the user menu
    d.find_element(By.ID, "usermenu").click(); [b for b in d.find_elements(By.CSS_SELECTOR, "[data-act='profile']")][0].click(); time.sleep(2)
    main_text = d.find_element(By.ID, "main").text
    check("profile: each email has a Verify… button until verified", main_text.count("Verify…") == 2)
    d.save_screenshot(tmp + "/profile.png")
    nav("Settings")
    t = d.find_element(By.ID, "main").text
    check("settings: presence section with passive and offline times", "Presence (the light at the top right)" in t and "Passive after" in t and "Offline after" in t)
    inp = d.find_elements(By.CSS_SELECTOR, "input[aria-label='Offline after']")[0]
    check("offline default shows 5 minutes", inp.get_attribute("value") in ("5", "5.0"))
    print("screenshots:", tmp)
finally:
    d.quit(); cherrypy.engine.exit()
print("ALL PASS" if ok else "SOME FAILED")
