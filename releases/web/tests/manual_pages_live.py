"""Manual check of the LIVE Pages app (Firefox + selenium): https://michaelrendier.github.io/PTorrent/app/ asks which daemon is mine, connects to the daemon on THIS machine cross-origin
(Origin allow-list, CORS, https page -> http loopback), shows the presence light and the Friends page.  Needs the user's ptorrentd running with the new code.
.venv/bin/python releases/web/tests/manual_pages_live.py"""
import os, tempfile, time
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
tok = open(os.path.expanduser("~/.config/ptorrent/ptorrentd.token")).read().strip(); shots = tempfile.mkdtemp(prefix="pageslive-")
o = Options(); o.add_argument("-headless"); o.set_preference("network.lna.enabled", False)      # a real browser ASKS the user to allow local-network access; headless cannot answer, so the prompt is switched off here
_ = None; d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
ok = True
def check(label, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label)
def until(fn, secs=15):
    for _ in range(int(secs * 4)):
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(0.25)
    return False
try:
    d.get("https://michaelrendier.github.io/PTorrent/"); time.sleep(2)
    a = d.find_element(By.ID, "open-app")
    check(f"landing button points at the Pages app ({a.get_attribute('href')})", a.get_attribute("href") == "https://michaelrendier.github.io/PTorrent/app/")
    d.get("https://michaelrendier.github.io/PTorrent/app/"); time.sleep(3)
    check("the app asks where your daemon is", "Connect to your daemon" in d.find_element(By.ID, "main").text)
    d.find_element(By.CSS_SELECTOR, "input[aria-label='daemon address']").send_keys("127.0.0.1:8801")
    d.find_element(By.CSS_SELECTOR, "input[aria-label='session token']").send_keys(tok)
    [b for b in d.find_elements(By.TAG_NAME, "button") if b.text == "Connect"][0].click()
    time.sleep(3); print("DEBUG message:", d.find_element(By.ID, "main").text[-300:].replace("\n", " / "))
    check("connects cross-origin and loads the app (menu bar present)", until(lambda: d.find_elements(By.ID, "menubar") and "Tools" in d.find_element(By.ID, "menubar").text and d.find_elements(By.ID, "light"), 25))
    time.sleep(3)
    for b in d.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(1.5)
    st = d.find_element(By.ID, "light-label").text
    check(f"the presence light reports the daemon's state ({st})", st in ("ONLINE", "PASSIVE", "OFFLINE"))
    check("connection chip shows live", "live" in d.find_element(By.ID, "conn").text)
    [e for e in d.find_elements(By.CSS_SELECTOR, "#sidebar a") if e.text.startswith("Friends")][0].click(); time.sleep(2)
    check("Friends page loads from the live daemon", "Add a friend" in d.find_element(By.ID, "main").text and "My address" in d.find_element(By.ID, "main").text)
    print("stored daemon:", d.execute_script("return localStorage.getItem('ptorrent.daemon')"), "| token in localStorage:", d.execute_script("return Object.keys(localStorage).filter(k => /token/i.test(k))"))
    d.save_screenshot(shots + "/live_friends.png"); print("screenshots:", shots)
finally:
    d.quit()
print("ALL PASS" if ok else "SOME FAILED")
