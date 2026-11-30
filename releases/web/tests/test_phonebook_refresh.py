"""The daemon's regular phonebook re-verification (ptorrentd/phonebook_refresh.py): which entries are due, the batch limit, ordering, overlap, failures kept, switched off."""
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrentd.phonebook_refresh import PhonebookRefresher  # noqa: E402

TODAY = "2026-11-30"


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng"))
    def put(key, status, last):
        e.phonebook._write(key, {"name": key, "verify_status": status, "last_verified": last}, seen_inc=False)
    put("never", "UNKNOWN", "")
    put("unknown_but_dated", "UNKNOWN", "2026-11-29")           # UNKNOWN is always due: nobody has actually checked it
    put("fresh", "LIVE", "2026-11-28")                          # 2 days old: not due
    put("edge", "LIVE", "2026-11-23")                           # exactly 7 days: due
    put("old", "LIVE", "2026-10-01")
    put("dead_old", "DEAD", "2026-09-01")                       # dead entries are re-checked too
    put("bad_date", "LIVE", "not-a-date")                       # unreadable: treated as never verified
    yield e
    e.close()


def refresher(eng, **kw):
    calls = []
    r = PhonebookRefresher(eng, today=lambda: TODAY, verify=lambda k: calls.append(k), **kw)
    return r, calls


def test_due_set_and_order(eng):
    r, _ = refresher(eng)
    d = r.due()
    assert set(d) == {"never", "unknown_but_dated", "bad_date", "edge", "old", "dead_old"} and "fresh" not in d
    assert set(d[:3]) == {"never", "unknown_but_dated", "bad_date"}                         # never-verified first
    assert d[3:] == ["dead_old", "old", "edge"]                                             # then the oldest first


def test_a_pass_checks_at_most_batch_and_reports(eng):
    r, calls = refresher(eng, batch=2)
    assert r.tick() == {"checked": 2} and len(calls) == 2 and set(calls) <= {"never", "unknown_but_dated", "bad_date"}
    s = r.status()
    assert s["runs"] == 1 and s["checked_total"] == 2 and s["last_checked"] == 2 and s["last_run"] and s["enabled"] is True and s["due"] == 6


def test_every_due_entry_is_reached_over_successive_passes(eng):
    seen = set()
    r = PhonebookRefresher(eng, today=lambda: TODAY, batch=2, verify=lambda k: (seen.add(k), eng.phonebook._write(k, {"name": k, "verify_status": "LIVE", "last_verified": TODAY}, seen_inc=False)))
    for _ in range(5):
        r.tick()
    assert seen == {"never", "unknown_but_dated", "bad_date", "edge", "old", "dead_old"} and r.due() == []


def test_a_failing_entry_is_counted_and_kept_not_fatal(eng):
    def verify(k):
        if k == "never":
            raise RuntimeError("boom")
    r = PhonebookRefresher(eng, today=lambda: TODAY, batch=3, verify=verify)
    assert r.tick()["checked"] == 2 and "never: RuntimeError: boom" in r.status()["last_error"]


def test_a_pass_never_overlaps_another(eng):
    gate, started, release = threading.Event(), threading.Event(), threading.Event()
    def slow(k):
        started.set(); release.wait(5)
    r = PhonebookRefresher(eng, today=lambda: TODAY, batch=1, verify=slow)
    t = threading.Thread(target=r.tick); t.start(); started.wait(5)
    assert r.tick() == {"skipped": True}                                                    # the second pass is refused while the first runs
    release.set(); t.join(5)
    assert r.status()["runs"] == 1


def test_interval_zero_switches_it_off(eng):
    r, calls = refresher(eng, interval=0)
    assert r.tick() == {"skipped": True} and calls == [] and r.status()["enabled"] is False and r.status()["due"] is None


def test_the_real_engine_verify_is_used_by_default(eng, monkeypatch):
    r = PhonebookRefresher(eng, today=lambda: TODAY, batch=1)
    assert r.verify == eng.phonebook_verify
