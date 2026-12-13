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
def srv():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    token = auth.new_token()
    configure_server(port, threads=8)
    engine, _ = build_app(tempfile.mkdtemp(prefix="pqt-"), port, token)
    cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    yield {"daemon": Daemon(base=f"http://127.0.0.1:{port}", token=token), "engine": engine}
    cherrypy.engine.exit()


@pytest.fixture(scope="session")
def daemon(srv):
    return srv["daemon"]


@pytest.fixture(scope="session")
def engine(srv):
    return srv["engine"]


class Scripted:
    """Stands in for ``widgets.D``: answers are queued per method; an unscripted question fails the test (nothing waits for a human)."""

    def __init__(self):
        self.q, self.asked = {}, []

    def will(self, name, *answers):
        self.q.setdefault(name, []).extend(answers)

    def _ans(self, name, *args):
        self.asked.append((name, args))
        if not self.q.get(name):
            raise AssertionError(f"unscripted dialog: {name}{args}")
        return self.q[name].pop(0)

    def confirm(self, parent, title, text):
        return self._ans("confirm", title, text)

    def info(self, parent, title, text):
        return self._ans("info", title, text)

    def prompt(self, parent, title, label, default="", password=False):
        return self._ans("prompt", title, label)

    def multiline(self, parent, title, label, default=""):
        return self._ans("multiline", title)

    def choose_dir(self, parent, title, start=""):
        return self._ans("choose_dir", title)

    def open_file(self, parent, title, start="", filt=""):
        return self._ans("open_file", title)

    def save_file(self, parent, title, start="", filt=""):
        return self._ans("save_file", title)

    def choose(self, parent, title, text, options):
        return self._ans("choose", title, text)

    def folder(self, parent, title, note="", initial=""):
        return self._ans("folder", title, initial)

    def crypt(self, parent, mode, name, n):
        return self._ans("crypt", mode, name, n)

    def missing(self, parent, name, location, files_text):
        return self._ans("missing", name, location)

    def move(self, parent, daemon, job_id, name, location):
        return self._ans("move", job_id)


@pytest.fixture
def D(monkeypatch):
    from ptorrent_qt import widgets
    d = Scripted()
    monkeypatch.setattr(widgets, "D", d)
    return d


@pytest.fixture
def face(app, daemon):
    from ptorrent_qt.face import PTorrentFace
    f = PTorrentFace(daemon=daemon, first_run=False)
    yield f
    f.hide_on_close = False
    assert f.shutdown(), "a thread outlived the window"
    f.close()


def wait_for(app, cond, s=8):
    import time
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(autouse=True)
def _no_hidden_failures(monkeypatch):
    """A slot that raises would abort the process under PyQt6; here it is collected instead and FAILS the test that caused it (failures stay visible)."""
    import sys
    from ptorrent_qt.client import Call
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: seen.append("".join(__import__("traceback").format_exception(t, v, tb))))
    Call.errors.clear()
    yield
    assert not Call.errors, "a call's callback raised:\n" + "\n".join(Call.errors)
    assert not seen, "an exception was raised inside a Qt slot:\n" + "\n".join(seen)
