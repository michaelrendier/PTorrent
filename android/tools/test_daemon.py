#!/usr/bin/env python3
"""A throwaway ptorrentd for the Android instrumented tests: a temporary engine, a known token, some jobs and one seed, on 127.0.0.1:PORT.
The emulator reaches the host's loopback at 10.0.2.2:PORT. Run from the repository root with the repository's own venv:

    .venv/bin/python android/tools/test_daemon.py --port 18801 --token <43 url-safe chars> [--jobs N]

It prints ``READY <port> <token>`` when it is up and runs until it is killed (SIGTERM stops it cleanly). Nothing here touches ~/.ptorrent.
"""
import argparse
import os
import signal
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "releases", "web"))

import cherrypy  # noqa: E402
from ptorrentd import auth  # noqa: E402
from ptorrentd.app import build_app, configure_server  # noqa: E402

DOC = {"ptorrent_version": "1.2", "type": "corpus", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18801)
    ap.add_argument("--token", default=auth.new_token())
    ap.add_argument("--jobs", type=int, default=3, help="extra queued jobs (for scrolling tests)")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    configure_server(a.port, threads=8)
    cherrypy.config.update({"server.socket_host": a.host})
    tmp = tempfile.mkdtemp(prefix="pt-android-test-")
    engine, _ = build_app(tmp, a.port, a.token, ptorrent_dir=os.path.join(tmp, "ptorrents"), download_dir=os.path.join(tmp, "dl"))
    # one finished job with a seed, one queued job per requested extra
    jid = engine.add(dict(DOC, name="Seed me"))["job_id"]
    art = engine.artifacts.acquire(b"seed me " * 200, kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}, file_name="seed.txt").file_hash
    j = engine._jobs[jid]
    j.status, j.progress = "DONE", {"artifact": art, "studied": 4, "items": {"OK": 4}}
    engine.add(dict(DOC, name="Queued one", crawl={"seeds": [{"tag": "A", "url": "https://example.org/a"}]}))
    for i in range(a.jobs):
        engine.add(dict(DOC, name=f"Filler job {i:03d}", crawl={"seeds": [{"tag": "F", "url": f"https://example.org/{i}"}]}))
    cherrypy.engine.start()
    cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    print(f"READY {a.port} {a.token}", flush=True)
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    while not stop:
        time.sleep(0.2)
    cherrypy.engine.exit()


if __name__ == "__main__":
    main()
