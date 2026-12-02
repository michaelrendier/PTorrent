"""A finished job that is being seeded shows SEEDING; Settings ▸ auto-seed seeds on finish; right-click ▸ Seed does it by hand (2026-12-02)."""
import pytest

from ptorrent_core import Engine
from ptorrent_core.errors import PtError

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "Seed me", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng"))
    yield e
    e.close()


def _finished(eng, marking=None, payload=b"corpus bytes"):
    jid = eng.add(DOC)["job_id"]; j = eng._jobs[jid]
    art = eng.artifacts.acquire(payload, kind="corpus", job_id=jid, producer_orcid="anon:x", marking=marking or {"tlp": "CLEAR"}).file_hash
    j.status, j.progress = "DONE", {"artifact": art, "studied": 3}
    return jid, j, art


def test_manual_seed_switches_done_to_seeding_and_unseed_back(eng):
    jid, j, art = _finished(eng)
    assert eng.auto_seed is False                                  # the default is manual
    eng.seed(art)
    assert j.status == "SEEDING" and eng.job(jid)["status"] == "SEEDING"
    assert eng.custody.seeders(art)                                # the chain says so too
    assert eng.start(jid)["status"] == "SEEDING"                   # start() leaves a finished job alone
    eng.unseed(art)
    assert j.status == "DONE" and not eng.custody.seeders(art)
    kinds = [e["kind"] for e in eng.events(0, 1000) if e["job_id"] == jid]
    assert "JOB_SEEDING" in kinds and kinds.count("JOB_DONE") >= 1


def test_seeding_status_survives_a_restart(tmp_path):
    e = Engine(str(tmp_path / "eng")); jid, j, art = _finished(e); e.seed(art); e.close()
    e2 = Engine(str(tmp_path / "eng"))
    try:
        assert e2._jobs[jid].status == "SEEDING"
    finally:
        e2.close()


def test_auto_seed_on_finish_and_manual_leaves_it_done(eng, monkeypatch):
    for auto, want in ((False, "DONE"), (True, "SEEDING")):
        jid = eng.add({**DOC, "name": f"auto {auto}"})["job_id"]; j = eng._jobs[jid]
        art = eng.artifacts.acquire(f"bytes {auto}".encode(), kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        monkeypatch.setattr(eng, "_run_crawl", lambda jj, a=art: jj.progress.update({"artifact": a}))
        j.progress = {}; eng.auto_seed = auto
        eng._run_job(j)
        assert j.status == want, (auto, j.status)


def test_auto_seed_refused_leaves_the_job_done_and_says_why(eng, monkeypatch):
    jid = eng.add(DOC)["job_id"]; j = eng._jobs[jid]
    art = eng.artifacts.acquire(b"red bytes", kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "RED"}).file_hash
    monkeypatch.setattr(eng, "_run_crawl", lambda jj: jj.progress.update({"artifact": art}))
    j.progress = {}; eng.auto_seed = True
    eng._run_job(j)
    assert j.status == "DONE" and "RED" in j.progress["seed_note"] and j.error == ""              # refused, not an error
    assert any(e["kind"] == "SEED_REFUSED" for e in eng.events(0, 1000))


def test_requeue_of_a_seeding_job_unseeds_first(eng):
    jid, j, art = _finished(eng); eng.seed(art)
    v = eng.requeue(jid, "fetch again")
    assert v["status"] == "QUEUED" and not eng.custody.seeders(art)
