"""Graceful thread stopping (Cody 2026-12-12). Qt aborts the whole process if a QThread is destroyed while it still runs; the suite found that in the full run
(Fatal Python error: Aborted, with a Call thread still inside an HTTP read). These tests hold the lifecycle: a call is released only after its thread has really
ended, a window's shutdown() ends every thread in order, the event reader stops within seconds even against a daemon that never answers, and nothing starts
after shutdown."""
import socket
import threading
import time

import pytest

from conftest import wait_for
from ptorrent_qt.client import Call, CallGroup, Daemon, EventThread
from ptorrent_qt.face import PAGES, PTorrentFace


@pytest.fixture
def g():
    grp = CallGroup()
    yield grp
    assert grp.drain(5000)


def test_a_call_delivers_and_is_released_only_after_its_thread_ended(app, g):
    got = []
    c = Call(lambda: 41 + 1, got.append, group=g)
    assert wait_for(app, lambda: got == [42])
    t = c._t
    assert wait_for(app, lambda: c not in g.live)
    assert not t.isRunning(), "a call was released while its thread still ran"


def test_a_failing_call_reports_and_ends(app, g):
    errs = []
    Call(lambda: 1 / 0, None, errs.append, group=g)
    assert wait_for(app, lambda: errs and "ZeroDivisionError" in errs[0])
    assert wait_for(app, lambda: not g.live)


def test_hundreds_of_quick_calls_never_destroy_a_running_thread(app, g):
    """The race behind the abort: finished() is emitted while the OS thread still unwinds. Stress it."""
    n, got = 400, []
    for i in range(n):
        Call(lambda i=i: i, got.append, group=g)
        if i % 7 == 0:
            app.processEvents()
    assert wait_for(app, lambda: len(got) == n, 20)
    assert g.drain(10000) and wait_for(app, lambda: not g.live)


def test_drain_waits_for_slow_calls_and_reports_a_stuck_one(app, g):
    ev = threading.Event()
    Call(lambda: time.sleep(0.4), group=g)
    Call(lambda: time.sleep(0.2), group=g)
    assert g.in_flight()
    assert g.drain(5000) is True and not g.in_flight()
    Call(lambda: ev.wait(3), group=g)
    assert g.drain(150) is False                            # a call that outlives the wait is REPORTED, not killed
    ev.set()
    assert g.drain(5000)


def test_nothing_starts_after_close(app, g):
    g.close()
    ran = []
    c = Call(lambda: ran.append(1), ran.append, group=g)
    time.sleep(0.2)
    app.processEvents()
    assert ran == [] and c._t is None and not g.live


def test_one_windows_shutdown_does_not_touch_another_windows_calls(app, g):
    """PtolemyDesktop runs several faces in one process: closing one must never refuse or wait for another's work."""
    other = CallGroup()
    got = []
    g.close()
    Call(lambda: 1, got.append, group=g)                    # refused
    Call(lambda: 2, got.append, group=other)                # not
    assert wait_for(app, lambda: got == [2])
    assert other.drain(5000) and not other.closed


def test_the_event_reader_stops_promptly_when_the_daemon_answers(app, daemon):
    ev = EventThread(daemon)
    got = []
    ev.snapshot.connect(got.append)
    ev.start()
    assert wait_for(app, lambda: got)
    t0 = time.monotonic()
    assert ev.stop_and_wait(6000) and not ev.isRunning()
    assert time.monotonic() - t0 < 3, "the reader took too long to notice the stop"


def test_the_event_reader_stops_even_if_the_daemon_never_replies(app):
    """A listener that accepts and says nothing: the reader is blocked in a read; it must still end within its socket timeout."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    conns = []
    stop = threading.Event()

    def accept():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conns.append(srv.accept()[0])
            except OSError:
                pass
    th = threading.Thread(target=accept, daemon=True)
    th.start()
    try:
        ev = EventThread(Daemon(base=f"http://127.0.0.1:{port}", token="t" * 43), downloads_every=999)
        ev.start()
        wait_for(app, lambda: bool(conns), 3)
        t0 = time.monotonic()
        assert ev.stop_and_wait(20000), "the reader never ended against a silent daemon"
        assert time.monotonic() - t0 < 16
    finally:
        stop.set()
        th.join(1)
        for c in conns:
            c.close()
        srv.close()


def test_restart_after_stop_works_as_pgui_minimize_restore_needs(app, daemon):
    ev = EventThread(daemon)
    got = []
    ev.snapshot.connect(got.append)
    for _ in range(3):
        got.clear()
        ev.start()
        assert wait_for(app, lambda: got)
        assert ev.stop_and_wait(6000)


def test_window_shutdown_ends_every_thread_timer_and_card(app, daemon):
    f = PTorrentFace(daemon=daemon, first_run=False)
    f.show()
    for name, _ in PAGES:                                    # every window starts its own work: a burst of calls in flight
        f.show_page(name)
        app.processEvents()
    page = f.pages["Friends"]
    page.chat({"id": "f1", "name": "F", "email": "f@x.org", "safety_code": "1-2"})
    chat = f.cards.top
    assert chat.view.timer.isActive()
    assert f.shutdown() is True
    assert not f.events.isRunning() and not f.calls.in_flight() and not f.calls.live
    from PyQt6.QtCore import QTimer
    assert not any(t.isActive() for t in f.findChildren(QTimer)) and not chat.view.timer.isActive()
    assert f.shutdown() is True                              # idempotent
    f.hide_on_close = False
    f.close()


def test_calls_made_after_shutdown_are_refused_not_started(app, daemon):
    f = PTorrentFace(daemon=daemon, first_run=False)
    f.shutdown()
    f.heartbeat()
    f.reload_downloads()
    app.processEvents()
    assert not f.calls.live and not f.calls.in_flight()
    f.close()


def test_a_window_with_calls_in_flight_closes_without_a_crash(app, daemon):
    """Open, ask for everything at once, close at once. The process must survive and every thread must be gone."""
    for _ in range(3):
        f = PTorrentFace(daemon=daemon, first_run=False)
        f.show()
        for name, _p in PAGES:
            f.show_page(name)
        f.heartbeat()
        f.reload_downloads()
        f.hide_on_close = False
        f.close()
        assert not f.events.isRunning() and not f.calls.in_flight()


def test_an_answer_for_a_deleted_widget_is_discarded_not_fatal(app, g):
    """The abort found 2026-12-12: a call finished after the chat card that asked had been deleted; its callback raised RuntimeError ('wrapped C/C++ object has been deleted'),
    and PyQt6 aborts the whole process on an exception in a slot. It must be a counted discard."""
    from ptorrent_qt.qt import PLabel
    lab = PLabel("x")
    gate = threading.Event()
    before = Call.discarded
    Call(lambda: (gate.wait(3), 1)[1], lambda _r: lab.setText("never"), lambda m: lab.setText(m), group=g)
    lab.deleteLater()
    from PyQt6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    gate.set()
    assert wait_for(app, lambda: Call.discarded == before + 1), "the late answer was not discarded"
    assert not Call.errors


def test_any_other_callback_error_is_recorded_with_its_traceback_and_not_fatal(app, g):
    Call(lambda: 1, lambda _r: 1 / 0, group=g)
    assert wait_for(app, lambda: Call.errors)
    assert "ZeroDivisionError" in Call.errors[0] and "test_threads" in Call.errors[0]
    Call.errors.clear()                                  # this test owns the recorded error, so the suite's guard does not fail it


def test_the_excepthook_logs_and_survives(tmp_path, monkeypatch):
    from ptorrent_qt import diagnostics
    monkeypatch.setattr(diagnostics, "LOG", str(tmp_path / "e.log"))
    monkeypatch.setattr(diagnostics, "collected", [])
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        diagnostics.hook(*sys.exc_info())
    assert "ValueError: boom" in (tmp_path / "e.log").read_text() and len(diagnostics.collected) == 1
