"""Manual browser check (Firefox + selenium): right-click ▸ Seed / Stop seeding on a DONE job switches the status DONE <-> SEEDING; Settings ▸ Auto-seed checkbox reaches the engine.
   .venv/bin/python releases/web/tests/manual_seed_ui.py"""
import os, socket, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options

s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tmp = tempfile.mkdtemp(prefix="seedtest-"); tok = auth.new_token(); configure_server(port, threads=4)
eng, _ = build_app(os.path.join(tmp, "eng"), port, tok, download_dir=os.path.join(tmp, "dl"), phonebook_interval=0)
doc = {"ptorrent_version": "1.0", "type": "corpus", "name": "Seedable corpus", "bin": "m.bin", "txt": "m.txt", "color": "cyan", "primary_tags": ["X"]}
jid = eng.add(doc)["job_id"]; j = eng._jobs[jid]
art = eng.artifacts.acquire(b"finished corpus", kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
j.status, j.progress = "DONE", {"artifact": art, "studied": 1}; eng._persist_job(j)
for i in range(70):                                                                # a long list, to have a position worth remembering
    eng.add({**doc, "name": f"Filler {i:02d}"})
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = Options(); o.add_argument("-headless"); d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
ok = True
def check(label, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label)
def menu():
    row = d.find_elements(By.CSS_SELECTOR, ".vrow")[0]; row.click(); time.sleep(.5)
    row = d.find_elements(By.CSS_SELECTOR, ".vrow")[0]; ActionChains(d).context_click(row).perform(); time.sleep(.4)
    return {b.text: b for b in d.find_elements(By.CSS_SELECTOR, ".ctxmenu button")}
try:
    d.get(f"http://127.0.0.1:{port}/#token={tok}"); time.sleep(3)
    d.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    for b in d.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(1); d.execute_script("location.hash='jobs'"); time.sleep(2)
    m = menu(); check(f"a DONE job's right-click menu has an enabled Seed {list(m)}", "Seed" in m and m["Seed"].is_enabled())
    m["Seed"].click(); time.sleep(2)
    check("engine status is SEEDING", j.status == "SEEDING" and eng.custody.seeders(art))
    check("the row says SEEDING", "SEEDING" in d.find_element(By.CSS_SELECTOR, ".vrow").text)
    m = menu(); check(f"the menu now offers Stop seeding {list(m)}", "Stop seeding" in m and "Seed" not in m)
    m["Stop seeding"].click(); time.sleep(2)
    check("back to DONE and unseeded", j.status == "DONE" and not eng.custody.seeders(art))
    # position of the list survives an update (leave the page and come back) and a browser refresh
    body = d.find_element(By.CSS_SELECTOR, "#main .top .vlist, #main .vlist")
    d.execute_script("arguments[0].scrollTop = 700", body); time.sleep(.5)
    rows = d.find_elements(By.CSS_SELECTOR, ".vrow"); pick = rows[3]; want = pick.text; pick.click(); time.sleep(.6)
    top0 = d.execute_script("return document.querySelector('#main .vlist').scrollTop")
    side = lambda t: [a for a in d.find_elements(By.CSS_SELECTOR, "#sidebar a") if a.text.startswith(t)][0].click()
    side("Friends"); time.sleep(1.5); check("really left the list (Friends page)", "Friends" in d.find_element(By.ID, "main").text and not d.find_elements(By.CSS_SELECTOR, ".vrow.sel"))
    side("All jobs"); time.sleep(2)
    top1 = d.execute_script("return document.querySelector('#main .vlist').scrollTop")
    sel1 = d.execute_script("const r=document.querySelector('.vrow.sel'); return r? r.innerText : ''")
    check(f"after leaving and coming back the list is where it was ({top0} -> {top1}) with the same row selected", abs(top1 - top0) <= 1 and want.split()[0] in sel1)
    d.refresh(); time.sleep(4)
    d.execute_script("document.querySelectorAll('.dlg-back').forEach(e=>e.remove())")
    top2 = d.execute_script("return document.querySelector('#main .vlist').scrollTop")
    sel2 = d.execute_script("const r=document.querySelector('.vrow.sel'); return r? r.innerText : ''")
    check(f"after a browser refresh the list is where it was ({top0} -> {top2}) with the same row selected", abs(top2 - top0) <= 1 and want.split()[0] in sel2)
    [a for a in d.find_elements(By.CSS_SELECTOR, "#sidebar a") if a.text.startswith("Settings")][0].click(); time.sleep(3)
    try: box = d.find_element(By.ID, "autoseed")
    except Exception:
        print("settings page text:", d.find_element(By.ID, "main").text[:600]); raise
    check("Settings has the Auto-seed checkbox, unchecked by default", box.is_displayed() and not box.is_selected() and eng.auto_seed is False)
    d.execute_script("arguments[0].click()", box); time.sleep(1.5)
    check("ticking it turns auto-seed on in the engine", eng.auto_seed is True)
    d.save_screenshot(os.path.join(tmp, "seed_settings.png")); print("screenshot", os.path.join(tmp, "seed_settings.png"))
finally:
    d.quit(); cherrypy.engine.exit()
print("ALL PASS" if ok else "SOME FAILED")
