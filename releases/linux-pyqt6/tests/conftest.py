import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "web"))

import socket
import tempfile

import cherrypy
import pytest

from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from ptorrent_qt.client import Daemon
from ptorrent_qt.qt import PApplication


@pytest.fixture(scope="session")
def app():
    return PApplication.instance() or PApplication([])


@pytest.fixture(scope="session")
def daemon():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    token = auth.new_token()
    configure_server(port, threads=6)
    engine, _ = build_app(tempfile.mkdtemp(prefix="pqt-"), port, token)
    cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    yield Daemon(base=f"http://127.0.0.1:{port}", token=token)
    cherrypy.engine.exit()


