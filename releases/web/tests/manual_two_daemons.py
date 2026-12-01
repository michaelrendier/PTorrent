"""Manual end-to-end check: TWO real ptorrentd processes (own engine dirs, own ports) become friends over real HTTP, chat (sealed), share contact info, show presence, and a message
sent while one is stopped is delivered after it comes back.   .venv/bin/python releases/web/tests/manual_two_daemons.py"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.request, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__)); WEB = os.path.join(HERE, ".."); PY = sys.executable
tmp = tempfile.mkdtemp(prefix="twod-")
def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
class D:
    def __init__(s, who, email):
        s.who, s.email, s.port, s.eng = who, email, free(), f"{tmp}/{who}"; s.tokf = f"{tmp}/{who}.token"; s.proc = None
    def start(s):
        s.proc = subprocess.Popen([PY, "-m", "ptorrentd", "--engine", s.eng, "--port", str(s.port), "--create-dir", "--token-file", s.tokf, "--keep-token", "--phonebook-interval", "0", "--download-dir", f"{tmp}/{s.who}_dl"],
                                  cwd=WEB, env={**os.environ, "PYTHONPATH": os.path.join(WEB, "..", "..", "core", "python")}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try: s.token = open(s.tokf).read().strip(); s.call("settings_file"); return
            except Exception: time.sleep(0.25)
        raise SystemExit(f"{s.who} did not start")
    def stop(s): s.proc.terminate(); s.proc.wait(10)
    @property
    def addr(s): return f"127.0.0.1:{s.port}"
    def call(s, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{s.port}/api/{path}", data=None if body is None else json.dumps(body).encode(), headers={"X-PTorrent-Token": s.token, "Content-Type": "application/json"})
        try: return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except urllib.error.HTTPError as e: raise RuntimeError(f"{path}: HTTP {e.code} {e.read()[:200]}")
ok = True
def check(label, cond, extra=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label + (f"  {extra}" if extra and not cond else ""))
A, B = D("alice", "alice@lab.example.org"), D("bob", "bob@lab.example.org")
try:
    for d in (A, B):
        d.start(); d.call("profile", {"name": d.who.title(), "emails": [d.email], "school_emails": [f"{d.who}@uni.example.edu"], "phones": ["+1 555 0100"], "bio": f"{d.who} bio"})
        d.call("settings_file", {"my_address": d.addr})
    r = A.call("friends_api", {"action": "add", "email": B.email, "name": "Bob", "address": B.addr})
    check("friend request delivered over HTTP", r["delivered"], r)
    inc = [f for f in B.call("friends_api")["friends"] if f["state"] == "incoming"]
    check("Bob sees the request with Alice's address", inc and inc[0]["email"] == A.email and inc[0]["address"] == f"http://{A.addr}")
    B.call("friends_api", {"action": "approve", "id": inc[0]["id"]})
    fa, fb = A.call("friends_api")["friends"][0], B.call("friends_api")["friends"][0]
    check("both are friends with the same safety code", fa["state"] == fb["state"] == "friends" and fa["safety_code"] == fb["safety_code"], (fa.get("safety_code"), fb.get("safety_code")))
    m = A.call("chat_api", {"friend": fa["id"], "text": "hello Bob: the third harmonic is missing"})
    check("message sent and delivered", m["delivered"])
    got = B.call(f"chat_api?friend={fb['id']}&since=0")["messages"]
    check("Bob reads it, decrypted", got and got[0]["text"].startswith("hello Bob") and got[0]["dir"] == "in")
    c = A.call("friends_api", {"action": "contact", "id": fa["id"]})
    check("contact not shared by default", c["shared"] is False and "emails" not in c["profile"])
    B.call("friends_api", {"action": "share", "id": fb["id"], "share": True})
    c = A.call("friends_api", {"action": "contact", "id": fa["id"]})
    check("contact visible after Bob ticks Share", c["shared"] and c["profile"]["emails"] == [B.email] and c["profile"]["phones"] == ["+1 555 0100"])
    B.call("presence_api", {"action": "heartbeat", "focused": True, "idle_s": 0})
    p = A.call("friends_api", {"action": "presence", "force": True})["presence"][fa["id"]]
    check("A sees Bob ONLINE (green)", p["color"] == "green", p)
    B.stop()
    p = A.call("friends_api", {"action": "presence", "force": True})["presence"][fa["id"]]
    check("A sees Bob OFFLINE (red) when his daemon is down", p["color"] == "red" and p["reachable"] is False, p)
    q = A.call("chat_api", {"friend": fa["id"], "text": "are you back yet?"})
    check("message to a stopped daemon is queued, not lost", q["delivered"] is False and q["message"]["state"] == "queued")
    B.start()
    for _ in range(45):
        time.sleep(1)
        msgs = A.call(f"chat_api?friend={fa['id']}&since=0")["messages"]
        if msgs[-1]["state"] == "delivered": break
    check("queued message delivered after Bob returns (within the 30 s retry)", msgs[-1]["state"] == "delivered")
    check("Bob has both messages", [x["text"] for x in B.call(f"chat_api?friend={fb['id']}&since=0")["messages"]] == ["hello Bob: the third harmonic is missing", "are you back yet?"])
    A.call("friends_api", {"action": "remove", "id": fa["id"]})
    check("removing ends it on both sides", B.call("friends_api")["friends"][0]["state"] == "removed")
finally:
    for d in (A, B):
        try: d.stop()
        except Exception: pass
print("ALL PASS" if ok else "SOME FAILED"); sys.exit(0 if ok else 1)
