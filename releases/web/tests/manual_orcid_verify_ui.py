"""Manual check against the LIVE site (needs Firefox, selenium): Users & identity > Verify must start the ORCID OAuth, from http://localhost as well as from the https redirect origin.
Stops at orcid.org's sign-in page (nothing is typed there).  .venv/bin/python releases/web/tests/manual_orcid_verify_ui.py"""
import os, time
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
tok = open(os.path.expanduser("~/.config/ptorrent/ptorrentd.token")).read().strip()
o = Options(); o.add_argument("-headless"); o.accept_insecure_certs = True
d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
try:
    d.get(f"http://localhost/PTorrent/#token={tok}"); time.sleep(3)
    for b in d.find_elements(By.CSS_SELECTOR, "button"):                      # a fresh browser profile starts in the setup wizard: skip it
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(1); d.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove()); location.hash='jobs'"); time.sleep(1)
    [e for e in d.find_elements(By.CSS_SELECTOR, "#nav a, #nav button, nav a, nav button, .side a, .side button, aside a, aside button, li") if e.text.strip().startswith("Users")][0].click(); time.sleep(3)
    d.save_screenshot("/tmp/orcid_users.png"); print("url:", d.current_url[:80], "| main:", d.execute_script("return (document.querySelector(\"#main\")||document.body).innerText.slice(0,160)").replace("\n"," "))
    v = [b for b in d.find_elements(By.CSS_SELECTOR, "button") if b.text.strip() == "Verify"][0]
    d.execute_script("arguments[0].click()", v)
    for _ in range(20):
        time.sleep(1)
        if "orcid.org" in d.current_url: break
    print("landed on:", d.current_url.split("&state=")[0][:150])
    print("PASS" if "orcid.org" in d.current_url else "FAIL")
finally:
    d.quit()
