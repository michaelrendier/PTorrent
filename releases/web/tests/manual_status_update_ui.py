"""Manual browser check (Firefox, selenium), throw-away engine with a long event log (N events, as on the development machine): how soon does a status change show on a freshly loaded page,
and does a change that came with no event (as after a daemon restart) show when the stream reconnects or within the safety poll?"""
import os, sys, time, socket, tempfile, copy
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(here, "..")); sys.path.insert(0, os.path.join(here, "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.common.by import By
N = int(sys.argv[1]) if len(sys.argv) > 1 else 87000
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tok = auth.new_token(); configure_server(port, threads=8)
eng, _ = build_app(tempfile.mkdtemp(prefix="stat-"), port, tok, phonebook_interval=0)
DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "STATUS PROBE", "bin": "m.bin", "primary_tags": ["X"], "color": "cyan", "description": "t", "crawl": {"seeds": [{"tag": "W", "url": "https://example.org/x"}]}}
jid = eng.add(copy.deepcopy(DOC))["job_id"]
for i in range(N): eng.db.append_event("ITEM_OK", {"idx": i, "url": "https://example.org/x", "bytes": 1000}, jid)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = webdriver.FirefoxOptions(); o.add_argument("-headless"); drv = webdriver.Firefox(options=o); drv.set_window_size(1400, 900); drv.set_script_timeout(600)
def shows(word, limit=300):
    t = time.time()
    while time.time() - t < limit:
        if any("STATUS PROBE" in r.text and word in r.text for r in drv.find_elements(By.CSS_SELECTOR, "#main .vrow")): return time.time() - t
        time.sleep(0.2)
    return None
try:
    drv.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(1.5)
    drv.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove()); location.hash='jobs'")
    for b in drv.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): drv.execute_script("arguments[0].click()", b); break
    print("first listing:", shows("QUEUED"))
    t = time.time(); eng._jobs[jid].status = "PAUSED"; eng._emit("JOB_PAUSED", {"job_id": jid}, jid); d = shows("PAUSED")
    print(f"{N} events in the log: a status change right after page load shows after {d if d is None else round(d, 1)} s")
    eng._jobs[jid].status = "ERROR"; d = shows("ERROR", 40)
    print("a status change with NO event shows after", None if d is None else round(d, 1), "s")
finally:
    drv.quit(); cherrypy.engine.exit()
