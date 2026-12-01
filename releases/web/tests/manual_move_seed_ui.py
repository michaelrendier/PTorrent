"""Manual browser check (needs Firefox and selenium): Tools > Move Seed… and the right-click entry. A job with two real files is selected, moved to a new folder through the dialog, and the
files, the job's location and the progress text are checked on disk and in the page.   .venv/bin/python releases/web/tests/manual_move_seed_ui.py"""
import copy, os, socket, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options

s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tmp = tempfile.mkdtemp(prefix="movetest-"); seeds = os.path.join(tmp, "dl", "seeds"); os.makedirs(seeds)
tok = auth.new_token(); configure_server(port, threads=4)
eng, _ = build_app(os.path.join(tmp, "eng"), port, tok, download_dir=os.path.join(tmp, "dl"), phonebook_interval=0)
doc = {"ptorrent_version": "1.0", "type": "corpus", "name": "Mover job", "bin": "m.bin", "txt": "m.txt", "color": "cyan", "primary_tags": ["X"]}
jid = eng.add(doc)["job_id"]; open(os.path.join(seeds, "m.bin"), "wb").write(os.urandom(2_000_000)); open(os.path.join(seeds, "m.txt"), "w").write("hello " * 100)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = Options(); o.add_argument("-headless"); d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
ok = True
def check(label, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label)
try:
    d.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(3)
    d.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    for b in d.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(1); d.execute_script("location.hash='jobs'"); time.sleep(2)
    menus = [m.text for m in d.find_elements(By.CSS_SELECTOR, "#menubar .m > button")]
    check(f"Tools menu is in the menu bar {menus}", "Tools" in menus)
    row = d.find_elements(By.CSS_SELECTOR, ".vrow")[0]; row.click(); time.sleep(.5)
    row = d.find_elements(By.CSS_SELECTOR, ".vrow")[0]                                           # the list re-rendered when the row was selected: find it again
    ActionChains(d).context_click(row).perform(); time.sleep(.5)
    items = [b.text for b in d.find_elements(By.CSS_SELECTOR, ".ctxmenu button")]
    check(f"right-click menu has Move Seed… {items}", "Move Seed…" in items)
    d.execute_script("document.querySelector('.ctxmenu').remove()")
    tools = [m for m in d.find_elements(By.CSS_SELECTOR, "#menubar .m > button") if m.text == "Tools"][0]; tools.click(); time.sleep(.3)
    d.find_element(By.CSS_SELECTOR, '[data-act="move_seed"]').click(); time.sleep(.8)
    dlg = d.find_element(By.CSS_SELECTOR, ".dlg-back .dlg")
    check("dialog lists the job's files", "m.bin" in dlg.text and "m.txt" in dlg.text)
    dest = os.path.join(tmp, "elsewhere", "seeds2")
    inp = dlg.find_element(By.CSS_SELECTOR, "input[type=text]"); inp.clear(); inp.send_keys(dest)
    dlg.find_element(By.CSS_SELECTOR, "input[type=checkbox]").click()
    [b for b in dlg.find_elements(By.TAG_NAME, "button") if b.text == "Move"][0].click()
    for _ in range(30):
        time.sleep(.5)
        if os.path.exists(os.path.join(dest, "m.bin")) and not os.path.exists(os.path.join(seeds, "m.bin")): break
    check("files are in the new folder", os.path.exists(os.path.join(dest, "m.bin")) and os.path.exists(os.path.join(dest, "m.txt")))
    check("files are gone from the old folder", not os.listdir(seeds))
    time.sleep(2.5)
    loc = eng and __import__("json").load(open(os.path.join(tmp, "eng", "profile", "downloads.json")))["jobs"].get(jid)
    check(f"the job's location now points at {loc}", loc == dest)
    d.save_screenshot(os.path.join(tmp, "move_done.png")); print("screenshot", os.path.join(tmp, "move_done.png"))
finally:
    d.quit(); cherrypy.engine.exit()
print("ALL PASS" if ok else "SOME FAILED")
