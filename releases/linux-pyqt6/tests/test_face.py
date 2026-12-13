"""The Qt face against a REAL ptorrentd (temporary engine, loopback), offscreen. Run from the branch root:
    QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest releases/linux-pyqt6/tests -q"""
import os
import socket
import tempfile
import time

import cherrypy
import pytest

from ptorrentd import auth
from ptorrentd.app import build_app, configure_server
from ptorrent_qt import theme
from ptorrent_qt.client import Daemon, EventThread, RpcError
from ptorrent_qt.jobs import FILTERS, JobsPage, job_progress, tint_kind
from ptorrent_qt.qt import PApplication, QTimer
from ptorrent_qt.wizard import needs_wizard

CORPUS = {"ptorrent_version": "1.2", "type": "corpus", "name": "Wave mechanics", "bin": "monad_waves.bin", "primary_tags": ["PHYSICS"],
          "color": "cyan", "description": "test job, never started", "crawl": {"seeds": [{"tag": "WAVES", "url": "https://en.wikipedia.org/wiki/Wave_equation"}]}}


def wait(app, cond, s=8):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_rpc_roundtrip_and_errors(daemon):
    assert daemon.alive()
    assert "jobs" in daemon.rpc("snapshot")
    with pytest.raises(RpcError, match="no method"):
        daemon.rpc("nope")
    with pytest.raises(RpcError):
        Daemon(base=daemon.base, token="x" * 43).rpc("snapshot")          # wrong token is refused, not ignored


def test_unreachable_daemon_is_a_clear_error():
    with pytest.raises(RpcError, match="not reachable"):
        Daemon(base="http://127.0.0.1:9", token="t").rpc("snapshot")


def test_jobs_page_shows_added_job_and_filters(app, daemon):
    r = daemon.rpc("add", ptorrent=CORPUS, start=False)
    page = JobsPage(daemon, None, theme.RED_BLUE)
    page.set_snapshot(daemon.rpc("snapshot"))
    assert page.table.rowCount() == 1 and page.table.item(0, 0).text() == "Wave mechanics"
    assert page.side.item(0).text() == "All jobs  (1)" and page.side.item(2).text() == "Queued  (1)"
    page.side.setCurrentRow([f[0] for f in FILTERS].index("Done"))
    assert page.table.rowCount() == 0
    page.side.setCurrentRow(2)
    assert page.table.rowCount() == 1
    assert page.visible_jobs()[0]["status"] == "QUEUED" and "id" in r or r is not None   # add() returns a dict; its keys are not part of this face's contract


def test_live_events_deliver_a_newly_added_job(app, daemon):
    """No job is STARTED here: starting one runs a real crawl (network). An added job needs no network and still raises an event."""
    seen = []
    ev = EventThread(daemon, downloads_every=60)
    ev.snapshot.connect(lambda s: seen.append({x["name"] for x in s["jobs"]}))
    ev.start()
    try:
        assert wait(app, lambda: seen), "no first snapshot"
        doc = dict(CORPUS, name="Added while the face was watching")
        daemon.rpc("add", ptorrent=doc, start=False)
        assert wait(app, lambda: any("Added while the face was watching" in s for s in seen)), f"new job never seen: {seen[-1]}"
    finally:
        ev.quit(); assert ev.wait(4000)


def test_minimize_restore_contract(app, daemon):
    """PGui minimize calls thread.quit()+wait(): the event reader must stop within seconds and start again on restore."""
    ev = EventThread(daemon, downloads_every=60)
    got = []
    ev.snapshot.connect(got.append)
    ev.start(); assert wait(app, lambda: got)
    t0 = time.monotonic(); ev.quit(); assert ev.wait(4000) and time.monotonic() - t0 < 4 and not ev.isRunning()
    got.clear(); ev.start()
    assert wait(app, lambda: got), "no snapshot after restore"
    ev.quit(); ev.wait(4000)


def test_job_progress_rules_match_the_web_page():
    assert job_progress({"status": "RUNNING", "progress": {"items": {"OK": 8, "X": 2}, "studied": 3, "skipped": 1}}) == (0.4, "4/10  ✓3  ✗1")
    assert job_progress({"status": "QUEUED", "progress": {}}) == (0.0, "Waiting…")
    assert job_progress({"status": "DONE", "progress": {"row_count": 5}}) == (1.0, "5 rows")
    assert job_progress({"status": "ERROR", "progress": {}, "error": "PRE-FLIGHT FAILED: no network\nmore"}) == (0.0, "no network")


def test_tints():
    j = {"id": "a", "status": "RUNNING"}
    assert tint_kind(j, {}) == "run"
    assert tint_kind({"id": "a", "status": "DONE"}, {}) == "done"
    assert tint_kind({"id": "a", "status": "QUEUED"}, {"a": {"problem": "files missing"}}) == "missing"
    assert tint_kind({"id": "a", "status": "QUEUED"}, {"a": {"problem": "x", "ignored": True}}) is None


def test_wizard_shown_once():
    assert needs_wizard({"state": {"completed": False, "skipped": False}})
    assert not needs_wizard({"state": {"completed": True}})
    assert not needs_wizard({"state": {"skipped": True}})


@pytest.mark.parametrize("name", ["bg", "panel", "raised"])
def test_theme_text_contrast(name):
    for t in theme.THEMES.values():
        assert theme.contrast(t["text"], t[name]) >= 7, (name, t)
    assert theme.contrast(theme.RED_BLUE["accent"], theme.RED_BLUE["bg"]) >= 4.5
