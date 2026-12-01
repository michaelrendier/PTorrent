"""Move Seed (ptorrentd/seedmove.py): same drive and another drive, no overwriting, verified before the source goes, location updated only when all is in place."""
import hashlib
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrentd import seedmove as sm  # noqa: E402
from ptorrentd.downloads import Downloads  # noqa: E402
from ptorrentd.seedmove import SeedMover, SeedMoveError  # noqa: E402

CORPUS = {"ptorrent_version": "1.0", "type": "corpus", "name": "Tiny corpus", "bin": "monad_tiny.bin", "txt": "tiny.txt", "color": "blue", "primary_tags": ["X"]}


@pytest.fixture
def mv(tmp_path):
    eng = Engine(str(tmp_path / "eng"))
    d = Downloads(str(tmp_path / "eng"), eng, str(tmp_path / "Downloads"))
    src = tmp_path / "Downloads" / "seeds"; src.mkdir(parents=True)
    (src / "monad_tiny.bin").write_bytes(os.urandom(3000)); (src / "tiny.txt").write_text("hello " * 50)
    jid = eng.add(CORPUS)["job_id"]
    m = SeedMover(d, eng)
    yield m, d, eng, jid, src, tmp_path
    eng.close()


def run(m, jid, dest, create=True):
    m.start(jid, str(dest), create=create)
    t0 = time.time()
    while m.status(jid)["state"] == "running" and time.time() - t0 < 20:
        time.sleep(0.02)
    return m.status(jid)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_same_drive_is_a_rename_and_the_location_follows(mv):
    m, d, eng, jid, src, tmp = mv
    before = {n: sha(src / n) for n in ("monad_tiny.bin", "tiny.txt")}
    s = run(m, jid, tmp / "newhome")
    assert s["state"] == "done" and s["bytes_done"] == s["bytes_total"] == 3000 + 300
    assert not (src / "monad_tiny.bin").exists() and {n: sha(tmp / "newhome" / n) for n in before} == before
    st = d.status()["jobs"][jid]
    assert st["location"] == str(tmp / "newhome") and st["complete"] is True and st["moving"] is False       # the application now looks in the new place
    assert [e for e in eng.events(0, 1000) if e["kind"] == "SEED_MOVED"][-1]["payload"]["to"] == str(tmp / "newhome")


def test_another_drive_is_copied_verified_then_the_source_is_removed(mv, monkeypatch):
    m, d, eng, jid, src, tmp = mv
    monkeypatch.setattr(SeedMover, "_same_device", staticmethod(lambda a, b: False))
    before = sha(src / "monad_tiny.bin")
    s = run(m, jid, tmp / "other_drive")
    assert s["state"] == "done" and sha(tmp / "other_drive" / "monad_tiny.bin") == before and not (src / "monad_tiny.bin").exists()
    assert not [f for f in os.listdir(tmp / "other_drive") if f.endswith(".part")]                           # no half-copy is left behind


def test_a_bad_copy_keeps_the_original_and_the_location(mv, monkeypatch):
    m, d, eng, jid, src, tmp = mv
    monkeypatch.setattr(SeedMover, "_same_device", staticmethod(lambda a, b: False))
    real = sm._sha256
    monkeypatch.setattr(sm, "_sha256", lambda p, progress=None: "0" * 64 if str(p).startswith(str(tmp / "other_drive")) else real(p, progress))      # the read-back of the copy disagrees
    s = run(m, jid, tmp / "other_drive")
    assert s["state"] == "error" and "did not match" in s["error"]
    assert (src / "monad_tiny.bin").exists() and not (tmp / "other_drive" / "monad_tiny.bin").exists()      # original kept, the bad copy removed
    assert d.status()["jobs"][jid]["location"] == str(src) and jid not in d.moving


def test_encrypted_copies_move_too_and_nothing_is_overwritten(mv):
    m, d, eng, jid, src, tmp = mv
    (src / "tiny.txt.ptenc").write_bytes(b"sealed")
    dest = tmp / "dest"; dest.mkdir(); (dest / "tiny.txt").write_text("someone else's different file")
    s = run(m, jid, dest, create=False)
    assert s["state"] == "error" and "different" in s["error"] and (dest / "tiny.txt").read_text() == "someone else's different file"   # never overwritten
    assert d.status()["jobs"][jid]["location"] == str(src)                                                    # location unchanged after a failure
    (dest / "tiny.txt").unlink()
    s = run(m, jid, dest, create=False)
    assert s["state"] == "done" and (dest / "tiny.txt.ptenc").read_bytes() == b"sealed" and (dest / "tiny.txt").exists()


def test_a_repeat_after_a_partial_move_carries_on_because_identical_files_are_accepted(mv):
    m, d, eng, jid, src, tmp = mv
    dest = tmp / "dest"; dest.mkdir()
    (dest / "monad_tiny.bin").write_bytes((src / "monad_tiny.bin").read_bytes())                              # a first attempt got this far
    s = run(m, jid, dest, create=False)
    assert s["state"] == "done" and not (src / "monad_tiny.bin").exists() and (dest / "tiny.txt").exists()


def test_refusals(mv, tmp_path):
    m, d, eng, jid, src, tmp = mv
    with pytest.raises(SeedMoveError, match="already in that folder"):
        m.plan(jid, str(src))
    with pytest.raises(SeedMoveError, match="no such job"):
        m.plan("nope", str(tmp / "x"), create=True)
    eng._jobs[jid].status = "RUNNING"
    with pytest.raises(SeedMoveError, match="running"):
        m.plan(jid, str(tmp / "x"), create=True)
    eng._jobs[jid].status = "QUEUED"
    with pytest.raises(SeedMoveError, match="being evaluated"):
        SeedMover(d, eng, busy=lambda j: True).plan(jid, str(tmp / "x"), create=True)
    for f in os.listdir(src):
        os.remove(src / f)
    with pytest.raises(SeedMoveError, match="none of this job's files"):
        m.plan(jid, str(tmp / "y"), create=True)
    with pytest.raises(SeedMoveError, match="is not a folder"):
        (src / "a.txt").write_text("x"); m.plan(jid, str(tmp / "missing_no_create"), create=False)


def test_while_moving_the_job_is_never_missing_or_requeued(mv):
    m, d, eng, jid, src, tmp = mv
    eng._jobs[jid].status = "DONE"
    assert d.reconcile() == [] and d._read()["had"] == {jid: True}                                            # seen complete
    for f in os.listdir(src):
        os.rename(src / f, tmp / f)                                                                             # files are "in transit"
    d.moving.add(jid)
    st = d.status()["jobs"][jid]
    assert st["moving"] is True and st["problem"] is False and d.reconcile() == [] and str(eng._jobs[jid].status) == "DONE"
    d.moving.discard(jid)
    assert d.reconcile() == [jid]                                                                               # if it were really deleted, it would be requeued as before
