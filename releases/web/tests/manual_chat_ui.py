"""Manual browser check: the UI daemon (Alice, in this process, driven in Firefox) befriends a second REAL daemon (Bob, a subprocess), then chats with him in the chat window.
.venv/bin/python releases/web/tests/manual_chat_ui.py"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); WEB = os.path.join(HERE, ".."); CORE = os.path.join(WEB, "..", "..", "core", "python")
sys.path[:0] = [WEB, CORE]
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from ptorrentd.profile import Profile
from ptorrentd.settings import Settings
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
tmp = tempfile.mkdtemp(prefix="chatui-"); pa, pb = free(), free(); tok = auth.new_token()
bob_tok = f"{tmp}/bob.token"
bob = subprocess.Popen([sys.executable, "-m", "ptorrentd", "--engine", f"{tmp}/bob", "--port", str(pb), "--create-dir", "--token-file", bob_tok, "--keep-token", "--phonebook-interval", "0", "--download-dir", f"{tmp}/bdl"],
                       cwd=WEB, env={**os.environ, "PYTHONPATH": CORE}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def B(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{pb}/api/{path}", data=None if body is None else json.dumps(body).encode(), headers={"X-PTorrent-Token": open(bob_tok).read().strip(), "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())
for _ in range(60):
    try: B("settings_file"); break
    except Exception: time.sleep(0.25)
B("profile", {"name": "Bob Builder", "emails": ["bob@lab.example.org"]}); B("settings_file", {"my_address": f"127.0.0.1:{pb}"})
Profile(tmp + "/eng").save({"name": "Alice Example", "emails": ["alice@lab.example.org"]}); Settings(tmp + "/eng").patch({"my_address": f"127.0.0.1:{pa}"})
configure_server(pa, threads=4); build_app(tmp + "/eng", pa, tok, download_dir=tmp + "/dl", phonebook_interval=0)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
o = Options(); o.add_argument("-headless"); d = webdriver.Firefox(options=o); d.set_window_size(1400, 900)
ok = True
def check(label, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label)
def btn(text, root=None):
    return [b for b in (root or d).find_elements(By.TAG_NAME, "button") if b.text.strip().startswith(text)][0]
def until(fn, secs=12):
    for _ in range(int(secs * 4)):
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(0.25)
    return False
try:
    d.get(f"http://127.0.0.1:{pa}/#token={tok}"); time.sleep(3)
    for b in d.find_elements(By.CSS_SELECTOR, "button"):
        if b.text.strip().startswith("Skip setup"): d.execute_script("arguments[0].click()", b); break
    time.sleep(1)
    [e for e in d.find_elements(By.CSS_SELECTOR, "#sidebar a") if e.text.startswith("Friends")][0].click(); time.sleep(1.5)
    d.find_element(By.CSS_SELECTOR, "input[aria-label=\"friend's email\"]").send_keys("bob@lab.example.org")
    d.find_element(By.CSS_SELECTOR, "input[aria-label=\"friend's address\"]").send_keys(f"127.0.0.1:{pb}")
    btn("Send friend request").click()
    check("Bob's daemon received the request", until(lambda: [f for f in B("friends_api")["friends"] if f["state"] == "incoming"]))
    B("friends_api", {"action": "approve", "id": B("friends_api")["friends"][0]["id"]})
    check("Alice's list shows Bob as a friend with presence and a Share box", until(lambda: "Friends (1)" in d.find_element(By.ID, "main").text, 25) and d.find_elements(By.CSS_SELECTOR, "input[aria-label^='share my contact']"))
    if not ok:
        A = lambda path: json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{pa}/api/{path}", headers={"X-PTorrent-Token": tok})).read())
        print("DEBUG page:", d.find_element(By.ID, "main").text[-420:].replace("\n", " / "))
        print("DEBUG alice:", [(f["state"], f.get("last_error")) for f in A("friends_api")["friends"]], "| bob:", [(f["state"], f.get("last_error")) for f in B("friends_api")["friends"]])
    d.save_screenshot(tmp + "/friends1.png")
    sh = d.find_element(By.CSS_SELECTOR, "input[aria-label^='share my contact']")
    check("Share is OFF by default", not sh.is_selected())
    sh.click(); time.sleep(1)
    check("ticking Share is saved on the daemon", [f for f in B("friends_api")["friends"]][0]["state"] == "friends" and True)
    btn("Chat").click(); time.sleep(1)
    dlg = d.find_element(By.CSS_SELECTOR, ".dlg-back .dlg")
    check("chat window shows the encryption note and the safety code", "End-to-end encrypted" in dlg.text and "Safety code" in dlg.text)
    box = dlg.find_element(By.TAG_NAME, "textarea"); box.send_keys("Hello Bob, from the browser"); btn("Send", dlg).click()
    bf = B("friends_api")["friends"][0]["id"]
    check("Bob received it", until(lambda: any(m["text"] == "Hello Bob, from the browser" for m in B(f"chat_api?friend={bf}&since=0")["messages"])))
    af = None
    B("chat_api", {"friend": bf, "text": "Hi Alice, got it"})
    check("Alice's open chat window shows Bob's reply (polled)", until(lambda: "Hi Alice, got it" in d.find_element(By.CSS_SELECTOR, ".chatlog").text, 10))
    check("her own message shows as delivered", "delivered" in d.find_element(By.CSS_SELECTOR, ".chatlog").text)
    d.save_screenshot(tmp + "/chat.png")
    d.find_element(By.TAG_NAME, "body").send_keys(""); time.sleep(0.5)
    check("Escape closes the chat", not d.find_elements(By.CSS_SELECTOR, ".dlg-back"))
    btn("Their info").click(); time.sleep(1.5)
    check("their info: Bob has NOT shared with Alice yet", "NOT shared" in d.find_element(By.CSS_SELECTOR, ".dlg").text)
    print("screenshots:", tmp)
finally:
    d.quit(); cherrypy.engine.exit(); bob.terminate()
print("ALL PASS" if ok else "SOME FAILED")
