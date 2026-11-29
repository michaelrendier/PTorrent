"""MANUAL browser walkthrough of site/create.html (not collected by pytest: it needs the live ptorrentd, its token file, Firefox and geckodriver).
Builds an evaluation file at phone size, asks the core to check it, opens a real .ptorrent, and reports any JS error.
Run:  .venv/bin/python -I releases/web/tests/manual_create_page_ui.py <existing output directory for screenshots>"""
import sys, time, os, json
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.support.ui import Select
out = sys.argv[1]; tok = open(os.path.expanduser("~/.config/ptorrent/ptorrentd.token")).read().strip()
o = Options(); o.add_argument("-headless"); o.accept_insecure_certs = True
d = webdriver.Firefox(options=o); d.set_window_size(390, 844)
X = lambda p: d.find_element(By.XPATH, p)
def lab(t, tag="input"): return X(f"//label[starts-with(normalize-space(.),'{t}')]//{tag}")
def next_(): d.find_element(By.ID, "next").click(); time.sleep(0.4)
def shot(n): d.save_screenshot(f"{out}/{n}.png")
HOOK = "window.__errs=[]; addEventListener('error',e=>__errs.push('error: '+e.message)); addEventListener('unhandledrejection',e=>__errs.push('rejection: '+(e.reason&&e.reason.message||e.reason)));"
try:
    d.get("https://127.0.0.1/PTorrent/#token=" + tok); time.sleep(2)          # puts the session token in this tab
    d.get("https://127.0.0.1/PTorrent/create.html"); time.sleep(1.5); d.execute_script(HOOK)
    print("title:", d.title, "| horizontal overflow:", d.execute_script("return document.documentElement.scrollWidth > innerWidth"))
    shot("1_basics_empty")
    X("//button[contains(@class,'pick')][.//b[text()='Evaluation']]").click(); time.sleep(0.3)
    lab("Name").send_keys("Photometric ratio")
    lab("One sentence", "textarea").send_keys("J from two photometric bands.")
    tag = X("//input[@placeholder='add a tag…']"); tag.send_keys("SIGMA", Keys.ENTER); tag.send_keys("PHOT", Keys.ENTER)
    lab("Requires bin").send_keys("monad_physics.bin")
    X("//button[@class='sw'][@title='orange']").click(); time.sleep(0.2); shot("2_basics_filled")
    next_()
    Select(d.find_element(By.XPATH, "//label[starts-with(normalize-space(.),'Access mode')]//select")).select_by_value("tap_adql")
    d.execute_script("document.querySelector('select').dispatchEvent(new Event('change'))"); time.sleep(0.4)
    lab("Endpoint").send_keys("https://example.org/tap"); lab("ADQL query", "textarea").send_keys("SELECT a, b FROM t")
    shot("3_source"); next_()
    lab("Methodology", "textarea").send_keys("a over b, looking for the half face")
    ta = lab("Expression", "textarea"); ta.send_keys("1e-3 * a"); time.sleep(0.3)
    print("exponent msg   :", X("//div[contains(@class,'msg')][contains(.,'exponent')]").text[:110])
    ta.clear(); ta.send_keys("a / b"); time.sleep(0.4)
    ins = d.find_elements(By.XPATH, "//div[@class='try']//input"); ins[0].send_keys("3"); ins[1].send_keys("2"); time.sleep(0.3)
    print("try-it (3,2)   :", X("//div[@class='try']").text.replace("\n", " | ")[-120:])
    ins[1].clear(); ins[1].send_keys("0"); time.sleep(0.3); print("try-it (3,0)   :", X("//div[@class='try']//span[@class='face']").text)
    ins[1].clear(); ins[1].send_keys("2"); time.sleep(0.2)
    lab("Prediction", "textarea").send_keys("I expect a spread across the half and one faces.")
    shot("4_evaluate"); next_(); shot("5_safety"); next_(); next_()
    time.sleep(0.5); shot("6_review")
    j = json.loads(d.find_element(By.ID, "json").text); open(f"{out}/built.json", "w").write(json.dumps(j, indent=2, ensure_ascii=False))
    print("built keys     :", list(j)); print("j_expr_cols    :", j["evaluation"]["j_expr_cols"], "| status:", d.find_element(By.ID, "status").text)
    X("//button[text()='Check with the core']").click(); time.sleep(1.5)
    print("core says      :", X("//div[contains(@class,'msg')][contains(.,'core')]").text[:200])
    # open a real file made earlier by the project
    f = os.path.expanduser("~/Projects/ThePlace/PTorrent/ptorrents/eht_m87_σface.ptorrent")
    d.find_element(By.ID, "open").send_keys(f); time.sleep(1)
    print("opened toast   :", [t.text for t in d.find_elements(By.CLASS_NAME, "toast")])
    print("title/status   :", d.find_element(By.ID, "status").text)
    print("JS errors      :", d.execute_script("return __errs"))
    d.set_window_size(1280, 900); d.get("https://127.0.0.1/PTorrent/create.html"); time.sleep(1.5)
    d.find_element(By.XPATH, "//button[text()='Continue the draft']").click(); time.sleep(0.8); shot("7_wide")
finally:
    d.quit()
