"""Engine.requeue: a DONE job whose data set was deleted can be fetched again (start() on a DONE job is a no-op by design)."""
import pytest

from ptorrent_core import Engine
from ptorrent_core.errors import PtError

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "Requeue me", "bin": "r.bin", "txt": "r.txt", "color": "blue", "primary_tags": ["X"]}


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng"))
    yield e
    e.close()


def test_start_on_done_is_a_noop_but_requeue_then_start_runs_again(eng):
    jid = eng.add(DOC)["job_id"]
    j = eng._jobs[jid]
    j.status, j.progress, j.error = "DONE", {"artifact": "ab" * 32, "studied": 3}, ""
    eng.db.execute("INSERT INTO items(job_id,idx,tag,url,status) VALUES(?,?,?,?,?)", (jid, 0, "T", "https://x.example/", "OK"))
    assert eng.start(jid)["status"] == "DONE"                                                  # why "fetch again" did nothing
    v = eng.requeue(jid, "its data set was deleted")
    assert v["status"] == "QUEUED" and j.progress == {} and j.error == ""
    assert eng.db.query("SELECT 1 FROM items WHERE job_id=?", (jid,)) == []                    # items cleared; the chain and events keep the history
    ev = [e for e in eng.events(0, 1000) if e["kind"] == "JOB_REQUEUED"]
    assert ev and ev[-1]["payload"]["was"] == "DONE" and ev[-1]["payload"]["artifact"] == "ab" * 32 and "deleted" in ev[-1]["payload"]["reason"]


def test_requeue_refuses_a_running_job_and_survives_a_restart(eng, tmp_path):
    jid = eng.add(DOC)["job_id"]
    eng._jobs[jid].status = "RUNNING"
    with pytest.raises(PtError):
        eng.requeue(jid)
    eng._jobs[jid].status = "ERROR"; eng._jobs[jid].error = "boom"
    eng.requeue(jid)
    row = eng.db.query_one("SELECT status, state FROM jobs WHERE id=?", (jid,))
    assert row["status"] == "QUEUED" and '"error": ""' in row["state"]                         # persisted, so a daemon restart keeps it queued


def test_an_old_error_does_not_survive_a_new_attempt_that_finishes(eng, monkeypatch):
    jid = eng.add(DOC)["job_id"]; j = eng._jobs[jid]
    j.status, j.error = "PAUSED", "UnicodeEncodeError: 'ascii' codec can't encode character"      # failed once, paused, then fixed in code
    monkeypatch.setattr(eng._pool, "submit", lambda f, *a, **k: None)
    eng.resume(jid)
    assert j.status == "RUNNING" and j.error == ""                                              # the attempt starts clean
    monkeypatch.setattr(eng, "_run_crawl", lambda jj: None)
    j.error = "stale"; eng._run_job(j)
    assert j.status == "DONE" and j.error == ""                                                 # and a finished job carries no error
