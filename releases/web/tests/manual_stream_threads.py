"""Throw-away daemon with the default 8 threads: how many open event streams (tabs) before an ordinary request (the page's refresh) stops being answered?"""
import os, sys, socket, tempfile, json, urllib.request
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(here, "..")); sys.path.insert(0, os.path.join(here, "..", "..", "..", "core", "python"))
import cherrypy
from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
tok = auth.new_token(); N = int(sys.argv[1]) if len(sys.argv) > 1 else 8; configure_server(port, threads=N); build_app(tempfile.mkdtemp(prefix="thr-"), port, tok, phonebook_interval=0)
cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
def snap():
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/rpc", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "snapshot", "params": {}}).encode(), headers={"Content-Type": "application/json", "X-PTorrent-Token": tok})
    try: urllib.request.urlopen(r, timeout=4).read(); return "answered"
    except Exception as e: return f"NOT answered ({type(e).__name__})"
held = []
try:
    for n in range(1, 13):
        try:
            c = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/events?since=0&named=0&token={tok}", timeout=4); c.readline(); held.append(c)
        except Exception as e: print(f"stream {n}: not opened ({type(e).__name__})"); break
        if n >= 6: print(f"{n} open streams: page refresh {snap()}")
finally:
    for c in held: c.close()
    sys.stdout.flush(); os._exit(0)
