"""One bad page must not kill a 10,000-page job, and N jobs aimed at one host must share that host's delay (both were real failures on 2026-11-30)."""
import http.client
import threading
import time

import pytest

from ptorrent_core import Engine, crawl, net, ptfile
from ptorrent_core.crawl import Crawler

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "Resilience", "bin": "r.bin", "color": "blue", "primary_tags": ["X"],
       "crawl": {"seeds": [{"tag": "T", "url": f"https://page{i}.example/x"} for i in range(3)], "scope": {"max_pages": 10},
                 "politeness": {"respect_robots": False, "default_delay_s": 0.0, "global_concurrency": 1, "jitter": False,
                                "backoff": {"give_up_after": 1, "base_s": 0, "max_s": 0, "on": [429, 503]}}}}


class R:
    status, via, text, rows, sha256 = 200, "html", "a plain page of text " * 40, None, "x" * 64


@pytest.fixture
def eng(tmp_path):
    net.reset_shared_host_state()
    e = Engine(str(tmp_path / "eng"))
    yield e
    e.close()


def test_incomplete_read_marks_that_item_error_and_the_crawl_continues(eng, monkeypatch):
    calls = []
    def fake_resolve(url, **kw):
        calls.append(url)
        if "page0" in url:
            raise http.client.IncompleteRead(b"x" * 100)
        return R()
    monkeypatch.setattr(crawl._resolve, "resolve", fake_resolve)
    monkeypatch.setattr(crawl.time, "sleep", lambda s: None)
    pf = ptfile.parse(__import__("json").dumps(DOC))
    c = Crawler(pf, db=eng.db, event=lambda k, p: None, cancel=threading.Event(), pause=threading.Event(), trusted=True)
    c.gate = type("Gate", (), {"wait": lambda self, cancel=None: None})()                      # no network probe in a unit test
    results = list(c.run("jx"))
    assert len(results) == 2 and any("page2" in u for u in calls)                              # the job went on to the next pages
    rows = {r["idx"]: r for r in eng.db.query("SELECT idx,status,detail FROM items WHERE job_id='jx'")}
    assert rows[0]["status"] == "ERROR" and "IncompleteRead" in rows[0]["detail"]               # the failure is kept, with its reason
    assert rows[1]["status"] == "OK" and rows[2]["status"] == "OK"


def test_a_page_that_cannot_be_requested_is_skipped_at_once_and_the_crawl_continues(eng, monkeypatch):
    """2026-12-01: a UnicodeEncodeError ('ń' in an address) was not a network error, so it escaped and stopped Prime Directive III part 4 with 1,495 pages left."""
    calls = []
    def fake_resolve(url, **kw):
        calls.append(url)
        if "page0" in url:
            "Śleszyński".encode("ascii")                                                         # raises UnicodeEncodeError, as the request line did
        return R()
    monkeypatch.setattr(crawl._resolve, "resolve", fake_resolve)
    monkeypatch.setattr(crawl.time, "sleep", lambda s: None)
    pf = ptfile.parse(__import__("json").dumps(DOC))
    c = Crawler(pf, db=eng.db, event=lambda k, p: None, cancel=threading.Event(), pause=threading.Event(), trusted=True)
    c.gate = type("Gate", (), {"wait": lambda self, cancel=None: None})()
    results = list(c.run("jx"))
    assert len(results) == 2 and sum("page0" in u for u in calls) == 1                           # not retried: it would fail the same way every time
    rows = {r["idx"]: r for r in eng.db.query("SELECT idx,status,detail FROM items WHERE job_id='jx'")}
    assert rows[0]["status"] == "ERROR" and "UnicodeEncodeError" in rows[0]["detail"] and rows[1]["status"] == rows[2]["status"] == "OK"


def test_two_jobs_on_one_host_share_its_delay():
    net.reset_shared_host_state()
    a, b = net.HostQueue(default_delay_s=0.3, jitter=False), net.HostQueue(default_delay_s=0.3, jitter=False)
    t0 = time.time()
    for q in (a, b, a, b):                                                                     # alternating, as two jobs would
        with q.slot("https://wikipedia.example/x"):
            pass
    assert time.time() - t0 >= 0.85                                                            # four requests: three gaps of 0.3 s, not four free ones
    t0 = time.time()
    with a.slot("https://other.example/x"):
        pass
    assert time.time() - t0 < 0.2                                                              # another host is not held up
    net.reset_shared_host_state()


def test_the_slowest_wish_for_a_host_wins():
    net.reset_shared_host_state()
    a, b = net.HostQueue(default_delay_s=0.0, jitter=False), net.HostQueue(default_delay_s=0.0, jitter=False)
    a.set_host_delay("https://h.example/x", 0.4)
    t0 = time.time()
    for q in (b, b):
        with q.slot("https://h.example/x"):
            pass
    assert time.time() - t0 >= 0.35                                                            # b asked for no delay, a's 0.4 s still holds for the host
    net.reset_shared_host_state()


def test_an_evaluation_job_with_a_source_and_no_crawl_section_does_not_raise_keyerror_and_is_not_faked(eng):
    """2026-12-01: the 2MASS all-sky job (type evaluation, source mode tap_adql, no crawl block) died with KeyError: 'politeness' when started. Politeness now has defaults; and because no adapter exists for this source mode (tap_adql now has one: test_tap.py), the job says so and records NO result, instead of 'finishing' on zero rows."""
    doc = {"ptorrent_version": "1.0", "type": "evaluation", "name": "All-sky", "requires_bin": "monad_physics.bin", "output": "allsky.peval", "primary_tags": ["2MASS"], "color": "orange",
           "description": "t", "source": {"mode": "hdf5", "path": "https://data.example/cube.h5"}, "evaluation": {"fn": "sigma_face_multiband", "bin_hash": ""}}
    jid = eng.add(doc)["job_id"]
    eng.start(jid)
    j = eng._jobs[jid]
    j.future.result(timeout=20)
    assert j.status == "ERROR" and "KeyError" not in (j.error or "") and "hdf5" in j.error and "NOT run" in j.error
    from ptorrent_core.ptfile import normalise_crawl
    p = normalise_crawl(None)["politeness"]
    assert p["respect_robots"] is True and p["default_delay_s"] > 0                              # the defaults are the polite ones
