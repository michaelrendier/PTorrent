"""The face run THROUGH PGui, as PtolemyDesktop would: Pharos.PGui imported with PHAROS_MODE=1, the face placed in a PWindow in a QGraphicsScene,
minimized (the event reader must stop) and restored (it must run again). Runs in a subprocess because ``ptorrent_qt.qt`` chooses its widget classes once, at import."""
import os
import subprocess
import sys
import textwrap

import pytest

PTOL = os.environ.get("PTOL_DESKTOP", os.path.expanduser("~/Projects/ThePlace/PtolemyDesktop"))
HERE = os.path.dirname(__file__)
pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(PTOL, "Pharos", "PGui.py")), reason="PtolemyDesktop not found (set PTOL_DESKTOP)")

SCRIPT = textwrap.dedent('''
    import os, sys, time
    os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["PTOLEMY_PHAROS"] = "1"
    sys.path[:0] = [{ptol!r}, {pkg!r}, {web!r}]
    from Pharos import PGui
    from PyQt6.QtWidgets import QApplication, QGraphicsScene
    app = QApplication([])
    import ptorrent_qt.qt as Q
    assert Q.PGUI is PGui, "the face did not pick up PGui"
    assert Q.PWidget is PGui.PWidget and Q.PMenu is PGui.PMenu and Q.PProgressBar is PGui.PProgressBar
    assert not Q.NOT_IN_PGUI, Q.NOT_IN_PGUI
    from ptorrent_qt.client import Daemon
    from ptorrent_qt.face import PTorrentFace
    import socket, tempfile, cherrypy
    from ptorrentd import auth
    from ptorrentd.app import build_app, configure_server
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); tok = auth.new_token()
    configure_server(port, threads=4); build_app(tempfile.mkdtemp(), port, tok); cherrypy.engine.start(); cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    scene = QGraphicsScene()
    face = PTorrentFace(daemon=Daemon(base="http://127.0.0.1:%d" % port, token=tok), first_run=False)
    win = PGui.PWindow(scene, face, title="PTorrent", w=1100, h=640, thread=face._ptol_thread, timers=face._ptol_timers)
    face.events.start()
    def pump(cond, s=8):
        end = time.monotonic() + s
        while time.monotonic() < end:
            app.processEvents()
            if cond(): return True
            time.sleep(0.02)
        return False
    assert pump(lambda: face.pages["Jobs"].side.item(0).text().startswith("All jobs")), "no data through PGui"
    assert face.events.isRunning()
    win._minimize()
    assert not face.events.isRunning(), "minimize did not stop the event reader"
    assert not any(t.isActive() for t in face._ptol_timers)
    win._restore()
    assert face.events.isRunning(), "restore did not start the event reader"
    got = []
    face.events.snapshot.connect(got.append)
    assert pump(lambda: got), "no snapshot after restore"
    win._close()
    assert not face.events.isRunning()
    assert face.shutdown() is True, "a thread outlived the window"
    cherrypy.engine.exit()
    print("PGUI-OK")
''')


def test_the_face_runs_inside_a_pharos_window_and_obeys_minimize_restore_close():
    code = SCRIPT.format(ptol=PTOL, pkg=os.path.abspath(os.path.join(HERE, "..")), web=os.path.abspath(os.path.join(HERE, "..", "..", "web")))
    r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    assert "PGUI-OK" in r.stdout, (r.stdout[-1500:], r.stderr[-3000:])
