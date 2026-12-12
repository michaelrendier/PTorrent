"""A crawl is resumable: fetched items are spooled as they arrive, so a restart or a crash does not throw the fetching away (before 2026-11-30 the pages lived only in memory)."""
import json
import os

import pytest

from ptorrent_core import Engine, engine as engine_mod
from ptorrent_core.crawl import CrawlItem, CrawlResult

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "Resume me", "bin": "r.bin", "color": "blue", "primary_tags": ["X"],
       "crawl": {"seeds": [{"tag": "T", "url": f"https://x.example/{i}"} for i in range(5)]}}


class FakeCrawler:
    """Stands in for Crawler: yields one text per non-skipped seed; can be told to die after n results; records what it was asked to skip."""
    die_after = None
    asked_skip = []
    def __init__(self, pf, db=None, event=None, cancel=None, pause=None, trusted=True, login=None, host_rates=None):
        self.pf, self.cancel = pf, cancel
    def run(self, job_id, skip=frozenset()):
        FakeCrawler.asked_skip.append(set(skip))
        n = 0
        for i, s in enumerate(self.pf.crawl_seeds()):
            if i in skip:
                continue
            if FakeCrawler.die_after is not None and n >= FakeCrawler.die_after:
                raise RuntimeError("the daemon died")
            n += 1
            yield CrawlResult(CrawlItem(i, s["tag"], s["url"]), text=f"page {i}")
    def summary_counts(self, job_id):
        return {}


@pytest.fixture
def eng(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "Crawler", FakeCrawler)
    FakeCrawler.die_after, FakeCrawler.asked_skip = None, []
    e = Engine(str(tmp_path / "eng"))
    yield e
    e.close()


def run(eng, jid):
    eng._jobs[jid].status = "RUNNING"                                                          # what start() does before it hands the job to the pool
    eng._run_job(eng._jobs[jid])
    return eng._jobs[jid]


def test_a_crash_keeps_the_fetched_pages_and_the_restart_fetches_only_the_rest(eng):
    jid = eng.add(DOC)["job_id"]
    FakeCrawler.die_after = 3
    j = run(eng, jid)
    assert j.status == "ERROR" and "died" in j.error
    spool = eng._spool_path(jid)
    assert os.path.isfile(spool) and len(open(spool).read().splitlines()) == 3                 # three pages survived the crash
    FakeCrawler.die_after = None
    j = run(eng, jid)                                                                          # the restart
    assert j.status == "DONE" and FakeCrawler.asked_skip[-1] == {0, 1, 2}                      # only items 3 and 4 were fetched
    assert j.progress["studied"] == 5 and "artifact" in j.progress
    assert not os.path.exists(spool)                                                           # the artifact holds everything: the spool is gone
    a = eng.artifact(j.progress["artifact"])
    assert a["size"] == len("\n\n".join(f"page {i}" for i in range(5)).encode())              # all five pages, in order, none twice


def test_a_torn_last_line_is_ignored_and_that_item_is_fetched_again(eng):
    jid = eng.add(DOC)["job_id"]
    os.makedirs(os.path.dirname(eng._spool_path(jid)), exist_ok=True)
    with open(eng._spool_path(jid), "w") as f:
        f.write(json.dumps({"idx": 0, "text": "page 0"}) + "\n" + '{"idx": 1, "te')            # the process died mid-write
    j = run(eng, jid)
    assert FakeCrawler.asked_skip[-1] == {0} and j.status == "DONE" and j.progress["studied"] == 5


def test_requeue_means_fetch_again_from_the_start(eng):
    jid = eng.add(DOC)["job_id"]
    j = run(eng, jid)
    assert j.status == "DONE"
    os.makedirs(os.path.dirname(eng._spool_path(jid)), exist_ok=True)
    open(eng._spool_path(jid), "w").write(json.dumps({"idx": 0, "text": "stale"}) + "\n")
    eng.requeue(jid, "data set deleted")
    assert not os.path.exists(eng._spool_path(jid))                                            # a stale spool must not make a refetch skip everything
    j = run(eng, jid)
    assert FakeCrawler.asked_skip[-1] == set() and j.progress["studied"] == 5


def test_resume_after_a_restart_starts_a_worker_instead_of_only_changing_the_label(eng):
    jid = eng.add(DOC)["job_id"]
    j = eng._jobs[jid]
    j.status, j.future = "PAUSED", None                                                        # what a restored job looks like: PAUSED, no worker
    v = eng.resume(jid)
    assert v["status"] in ("RUNNING", "DONE") and j.future is not None                         # a worker was submitted
    j.future.result(timeout=10)
    assert j.status == "DONE" and j.progress["studied"] == 5                                   # and it really ran the job


def test_resume_of_a_job_whose_worker_is_alive_does_not_start_a_second_one(eng):
    import concurrent.futures as cf
    jid = eng.add(DOC)["job_id"]
    j = eng._jobs[jid]
    alive = cf.Future()                                                                        # not done: a live worker
    j.status, j.future = "PAUSED", alive
    eng.resume(jid)
    assert j.future is alive and j.status == "RUNNING"
