"""Manual browser check (needs Firefox and selenium): a queued, a running and a done job are each CLICKED; the selected row must show the selection colour whatever its status tint,
with the status colour kept as a bar on the left edge. Run:  .venv/bin/python releases/web/tests/manual_selection_ui.py   (screenshots go to the temp folder).
Regression for 2026-11-30: tinted rows (running, done, files missing) did not look selected because `.cols.tint-run` and `.vrow.sel` are two classes on ONE element and the tint came later."""
import os, tempfile; S = tempfile.mkdtemp(prefix="selshots-"); os.makedirs(S + "/shot", exist_ok=True)
import sys, time, tempfile, socket, copy
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.common.by import By
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tok = auth.new_token(); configure_server(port, threads=4)
eng, _ = build_app(tempfile.mkdtemp(prefix="seltest-"), port, tok, phonebook_interval=0)
DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "", "bin": "m.bin", "primary_tags": ["X"], "color": "cyan", "description": "t",
       "crawl": {"seeds": [{"tag": "W", "url": "https://en.wikipedia.org/wiki/Wave_equation"}]}}
ids = {}
for name, status in (("A queued job", "QUEUED"), ("B running job", "RUNNING"), ("C done job", "DONE")):
    d = copy.deepcopy(DOC); d["name"] = name; jid = eng.add(d)["job_id"]; eng._jobs[jid].status = status; ids[name] = jid
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = Options(); o.add_argument("-headless"); drv = webdriver.Firefox(options=o); drv.set_window_size(1400, 900)
try:
    drv.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(3)
    drv.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    for b in drv.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): drv.execute_script("arguments[0].click()", b); break
    time.sleep(1); drv.execute_script("location.hash='jobs'"); time.sleep(2)
    for name in ids:
        drv.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())"); time.sleep(0.3)
        row = [r for r in drv.find_elements(By.CSS_SELECTOR, ".vrow") if name in r.text][0]; row.click(); time.sleep(0.6)
        print("rows:", drv.execute_script("return [...document.querySelectorAll('.vrow')].map(e=>e.className+'|'+e.textContent.slice(0,14))"))
        r = drv.execute_script("""const v=document.querySelector('.vrow.sel'); const g=(e,p)=>getComputedStyle(e)[p];
            return {row_bg:g(v,'backgroundColor'), bar:g(v,'boxShadow'), cls:v.className}""")
        print(f"{name:15} selected -> row bg {r['row_bg']:22} left bar: {r['bar'][:44] if r['bar']!='none' else '-'}")
        drv.save_screenshot(f"{S}/shot/sel_{name[0]}.png")
finally:
    drv.quit(); cherrypy.engine.exit()
