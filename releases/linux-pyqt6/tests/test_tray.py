"""Tray behaviour (Cody 2026-12-12): closing the window leaves the daemon and the seeds alone; only the tray's Exit stops the daemon.
The tray icon is built offscreen (no real tray here); the daemon stop and the question are injected."""
from ptorrent_qt import daemonctl
from ptorrent_qt.face import PTorrentFace
from ptorrent_qt.tray import TrayController


def make(app, daemon, stopper, answers):
    face = PTorrentFace(daemon=daemon, first_run=False)
    asked = []
    t = TrayController(face, app, stopper=stopper, ask=lambda text: (asked.append(text), answers.pop(0))[1])
    return face, t, asked


def test_closing_the_window_hides_it_and_stops_nothing(app, daemon):
    calls = []
    face, t, _ = make(app, daemon, lambda: calls.append(1) or (True, ""), [])
    face.show(); assert face.isVisible()
    face.close()
    assert not face.isVisible() and face.events.isRunning() and not calls and daemon.alive()
    t.show_face(); assert face.isVisible()
    face.hide_on_close = False; face.close(); face.events.wait(5000)


def test_exit_asks_then_stops_the_daemon(app, daemon):
    calls = []
    face, t, asked = make(app, daemon, lambda: calls.append(1) or (True, "stopped"), [True])
    t.seeding = 3
    assert t.exit_all() is True and calls == [1] and "3 seed" in asked[0]
    assert not face.isVisible() and face.hide_on_close is False


def test_exit_declined_changes_nothing(app, daemon):
    calls = []
    face, t, _ = make(app, daemon, lambda: calls.append(1) or (True, ""), [False])
    assert t.exit_all() is False and not calls and face.hide_on_close
    face.hide_on_close = False; face.close(); face.events.wait(5000)


def test_stop_failure_is_reported_and_the_user_decides(app, daemon):
    face, t, asked = make(app, daemon, lambda: (False, "not managed"), [True, False])
    assert t.exit_all() is False and "not managed" in asked[1] and face.hide_on_close
    face.hide_on_close = False; face.close(); face.events.wait(5000)


def test_tray_status_counts(app, daemon):
    face, t, _ = make(app, daemon, lambda: (True, ""), [])
    t.on_snapshot({"jobs": [{"status": "SEEDING"}, {"status": "SEEDING"}, {"status": "DONE"}]})
    assert t.act_status.text() == "2 seeding · 3 jobs"
    face.hide_on_close = False; face.close(); face.events.wait(5000)


def test_daemonctl_never_kills_a_daemon_it_does_not_own():
    seen = []
    def run(cmd):
        seen.append(cmd)
        return (3, "inactive", "")                                  # systemd says the unit is not active
    ok, msg = daemonctl.stop(run)
    assert not ok and "by hand" in msg and all("stop" not in c for c in seen)


def test_daemonctl_stops_the_unit_and_does_not_disable_it():
    seen = []
    def run(cmd):
        seen.append(cmd)
        return (0, "active" if cmd[2] == "is-active" else "", "")
    assert daemonctl.stop(run)[0] and ["systemctl", "--user", "stop", "ptorrentd"] in seen and not any("disable" in c for c in seen)


def test_tray_announces_only_real_transitions(app, daemon):
    face, t, _ = make(app, daemon, lambda: (True, ""), [])
    shown = []
    t.icon.showMessage = lambda title, text, *a: shown.append((title, text))
    j = lambda i, st, err="": {"id": i, "name": f"job {i}", "status": st, "error": err}  # noqa: E731
    t.on_snapshot({"jobs": [j("a", "RUNNING"), j("b", "DONE"), j("c", "QUEUED")]})
    assert shown == []                                           # the first snapshot announces nothing
    t.on_snapshot({"jobs": [j("a", "DONE"), j("b", "DONE"), j("c", "ERROR", "PRE-FLIGHT FAILED: no disk\nmore")]})
    assert shown == [("PTorrent: done", "job a"), ("PTorrent: error", "job c\nPRE-FLIGHT FAILED: no disk")]
    shown.clear()
    t.on_snapshot({"jobs": [j("a", "DONE"), j("b", "DONE"), j("c", "ERROR")]})
    assert shown == []                                           # no change, no message
    face.hide_on_close = False; face.close(); face.events.wait(5000)
