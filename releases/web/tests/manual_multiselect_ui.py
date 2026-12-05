"""Manual browser check (Firefox, selenium), throw-away engine: Ctrl-click and Shift-click select several jobs, right-click keeps the selection, bulk resume resumes only the PAUSED ones."""
import os, sys, time, socket, tempfile, copy
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(here, "..")); sys.path.insert(0, os.path.join(here, "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tok = auth.new_token(); configure_server(port, threads=4)
eng, _ = build_app(tempfile.mkdtemp(prefix="multi-"), port, tok, phonebook_interval=0)
resumed = []; eng.resume = lambda job_id: resumed.append(job_id) or setattr(eng._jobs[job_id], "status", "RUNNING") or {"job_id": job_id}     # records the call; nothing is fetched
DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "", "bin": "m.bin", "primary_tags": ["X"], "color": "cyan", "description": "t", "crawl": {"seeds": [{"tag": "W", "url": "https://example.org/x"}]}}
ids = {}
for name, status in (("A paused", "PAUSED"), ("B queued", "QUEUED"), ("C paused", "PAUSED"), ("D paused", "PAUSED"), ("E done", "DONE")):
    d = copy.deepcopy(DOC); d["name"] = name; j = eng.add(d)["job_id"]; eng._jobs[j].status = status; ids[name] = j
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = webdriver.FirefoxOptions(); o.add_argument("-headless"); drv = webdriver.Firefox(options=o); drv.set_window_size(1400, 900)
try:
    drv.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(3)
    drv.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    for b in drv.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): drv.execute_script("arguments[0].click()", b); break
    time.sleep(1); drv.execute_script("location.hash='jobs'"); time.sleep(2)
    row = lambda n: [r for r in drv.find_elements(By.CSS_SELECTOR, "#main .vrow") if n in r.text][0]
    marked = lambda: sorted(r.text.split("\n")[0][:8] for r in drv.find_elements(By.CSS_SELECTOR, "#main .vrow.marked"))
    clear = lambda: drv.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    def mod(key, name): clear(); ActionChains(drv).key_down(key).click(row(name)).key_up(key).perform(); time.sleep(0.4)
    clear(); row("A paused").click(); time.sleep(0.4); mod(Keys.CONTROL, "B queued"); mod(Keys.CONTROL, "C paused")
    print("ctrl-click A, B, C ->", marked())
    clear(); ActionChains(drv).context_click(row("B queued")).perform(); time.sleep(0.5)
    menu = drv.find_element(By.CSS_SELECTOR, ".ctxmenu button"); print("right-click menu:", menu.text, "| selection kept:", len(marked()) == 3)
    menu.click(); time.sleep(1.5)
    print("resumed:", sorted(n for n, j in ids.items() if j in resumed), "(expected A paused, C paused only)")
    clear(); row("A paused").click(); time.sleep(0.4); print("plain click clears ->", marked())
    row("C paused").click(); time.sleep(0.3); mod(Keys.SHIFT, "E done"); print("shift-click C..E ->", marked())
    mod(Keys.SHIFT, "D paused"); print("shift-click again to D (anchor stays at C) ->", marked())
    clear(); row("A paused").click(); time.sleep(0.3); mod(Keys.CONTROL, "E done"); clear()
    ActionChains(drv).key_down(Keys.CONTROL).key_down(Keys.SHIFT).click(row("C paused")).key_up(Keys.SHIFT).key_up(Keys.CONTROL).perform(); time.sleep(0.4); print("A, ctrl E, then ctrl+shift C ->", marked())
finally:
    drv.quit(); cherrypy.engine.exit()
