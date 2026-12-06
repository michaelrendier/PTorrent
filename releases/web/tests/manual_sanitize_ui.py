"""Manual browser check (Firefox, selenium): the Sanitize step lists every rule with check boxes in a scrolling list; several can be ticked; the saved JSON carries them in catalogue order."""
import os, sys, time, socket, tempfile, json
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(here, "..")); sys.path.insert(0, os.path.join(here, "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from selenium import webdriver
from selenium.webdriver.common.by import By
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tok = auth.new_token(); configure_server(port, threads=8); build_app(tempfile.mkdtemp(prefix="san-"), port, tok, phonebook_interval=0)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = webdriver.FirefoxOptions(); o.add_argument("-headless"); d = webdriver.Firefox(options=o); d.set_window_size(1300, 950)
try:
    d.get(f"http://127.0.0.1:{port}/create.html"); time.sleep(2)
    d.execute_script("localStorage.clear()"); d.get(f"http://127.0.0.1:{port}/create.html"); time.sleep(2)
    d.execute_script("arguments[0].click()", [b for b in d.find_elements(By.CSS_SELECTOR, "#steps button") if "Sanitize" in b.text][0]); time.sleep(0.8)
    boxes = d.find_elements(By.CSS_SELECTOR, ".sanlist input[type=checkbox]")
    print("check boxes:", len(boxes), "| radio buttons:", len(d.find_elements(By.CSS_SELECTOR, ".sanlist input[type=radio]")), "| regex blocks:", len(d.find_elements(By.CSS_SELECTOR, "pre.sanre")))
    print("list scrolls on its own:", d.execute_script("const e=document.querySelector('.sanlist'); return e.scrollHeight>e.clientHeight && getComputedStyle(e).overflowY==='auto'"))
    for rid in ("usage", "tags", "menus"):
        e = d.find_element(By.ID, f"san-{rid}"); d.execute_script("arguments[0].scrollIntoView({block:'center'}); arguments[0].click()", e); time.sleep(0.2)
    d.execute_script("arguments[0].click()", [b for b in d.find_elements(By.CSS_SELECTOR, "#steps button") if "Basics" in b.text][0]); time.sleep(0.5)
    n = d.find_elements(By.CSS_SELECTOR, "#view input[type=text]")[0]; n.send_keys("Sanitize probe"); time.sleep(0.5)
    d.execute_script("arguments[0].click()", [b for b in d.find_elements(By.CSS_SELECTOR, "#steps button") if "Sanitize" in b.text][0]); time.sleep(0.5)
    d.execute_script("const t=document.querySelector('textarea.code'); t.value='# my own'; t.dispatchEvent(new Event('input'))"); time.sleep(0.5)
    prev = lambda: json.loads(d.find_element(By.CSS_SELECTOR, "#side pre.json").get_attribute("textContent")).get("sanitize")
    print("names in document:", list(prev()["regex"]), "| actions:", list(prev()["action"].values()))
    time.sleep(7); d.refresh(); time.sleep(2.5)
    [b for b in d.find_elements(By.CSS_SELECTOR, "button") if b.text == "Continue the draft"][0].click(); time.sleep(1); print("after reload and Continue:", list(prev()["regex"]))
    d.execute_script("arguments[0].click()", [b for b in d.find_elements(By.CSS_SELECTOR, "#steps button") if "Sanitize" in b.text][0]); time.sleep(0.5)
    d.save_screenshot(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sanitize.png")
finally:
    d.quit(); cherrypy.engine.exit()
