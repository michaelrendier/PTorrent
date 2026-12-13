"""Test rig for the curses face: a REAL ptorrentd in a temporary engine directory (never ~/.ptorrent), a fake curses screen, and a driver that feeds keys and reads
back what was drawn. Run from the repository root:  .venv/bin/python -m pytest releases/curses/tests -q"""
import os
import socket
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CURSES = os.path.normpath(os.path.join(HERE, ".."))
WEB = os.path.normpath(os.path.join(HERE, "..", "..", "web"))
for p in (CURSES, WEB):
    if p not in sys.path:
        sys.path.insert(0, p)

import cherrypy  # noqa: E402
from ptorrentd import auth  # noqa: E402
from ptorrentd.app import build_app, configure_server  # noqa: E402

from ptorrent_gui.daemon import Daemon  # noqa: E402

DOC = {"ptorrent_version": "1.2", "type": "corpus", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


@pytest.fixture(scope="session")
def srv():
    port, token = free_port(), auth.new_token()
    tmp = tempfile.mkdtemp(prefix="pcurses-")
    configure_server(port, threads=8)
    engine, _ = build_app(tmp, port, token, ptorrent_dir=os.path.join(tmp, "ptorrents"), download_dir=os.path.join(tmp, "dl"))
    jid = engine.add(dict(DOC, name="Seed me"))["job_id"]
    art = engine.artifacts.acquire(b"seed me " * 200, kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}, file_name="seed.txt").file_hash
    j = engine._jobs[jid]
    j.status, j.progress = "DONE", {"artifact": art, "studied": 4, "items": {"OK": 4}}
    engine.add(dict(DOC, name="Queued one", crawl={"seeds": [{"tag": "A", "url": "https://example.org/a"}]}))
    cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    yield {"daemon": Daemon(f"http://127.0.0.1:{port}", token=token), "engine": engine, "tmp": tmp, "token": token, "port": port, "jid": jid, "art": art}
    cherrypy.engine.exit()


@pytest.fixture(scope="session")
def daemon(srv):
    return srv["daemon"]


@pytest.fixture(scope="session")
def engine(srv):
    return srv["engine"]
