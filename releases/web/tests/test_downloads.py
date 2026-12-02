"""Where a job's files live (ptorrentd/downloads.py): per-job location, default folder, red when files move, adopt the folder's .ptorrents as jobs."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrentd.downloads import Downloads, DownloadsError, expected_names  # noqa: E402

CORPUS = {"ptorrent_version": "1.0", "type": "corpus", "name": "Tiny corpus", "bin": "monad_tiny.bin", "txt": "tiny.txt", "color": "blue", "primary_tags": ["X"]}
EVAL = {"ptorrent_version": "1.0", "type": "evaluation", "name": "Tiny eval", "output": "tiny.peval", "color": "gold", "evaluation": {"j_col": "a"}}


@pytest.fixture
def dl(tmp_path):
    eng = Engine(str(tmp_path / "eng"))
    d = Downloads(str(tmp_path / "eng"), eng, str(tmp_path / "Downloads"))
    yield d, eng, tmp_path
    eng.close()


def test_expected_names_are_plain_file_names_only():
    assert expected_names({"bin": "a.bin", "txt": "b.txt", "output": "c.peval"}) == ["a.bin", "b.txt", "c.peval"]
    assert expected_names({"bin": "../x.bin", "txt": "d/e.txt", "output": ".."}) == []
    assert expected_names({"bin": "a/../../x", "txt": "..\\y", "output": "a\x00b"}) == []
    assert expected_names({"bin": 5, "txt": None}) == [] and expected_names("not a dict") == []


def test_state_ok_missing_none_and_red_only_when_it_matters(dl):
    d, eng, tmp = dl
    (tmp / "Downloads" / "seeds").mkdir(parents=True)
    a = eng.add(CORPUS)["job_id"]
    st = d.status()["jobs"][a]
    assert st["state"] == "missing" and st["seen"] is False and st["problem"] is False          # never downloaded: not an error
    (tmp / "Downloads" / "seeds" / "monad_tiny.bin").write_bytes(b"x")
    st = d.status()["jobs"][a]
    assert st["state"] == "missing" and st["seen"] is True and st["problem"] is True            # one of two there: something moved
    (tmp / "Downloads" / "seeds" / "tiny.txt").write_text("t")
    st = d.status()["jobs"][a]
    assert st["state"] == "ok" and st["problem"] is False and [f["size"] for f in st["files"]] == [1, 1]
    os.remove(tmp / "Downloads" / "seeds" / "monad_tiny.bin"); os.remove(tmp / "Downloads" / "seeds" / "tiny.txt")
    eng._jobs[a].status = "DONE"
    assert d.status()["jobs"][a]["problem"] is True                                            # finished, files gone: red


def test_job_with_its_own_location_and_default_folder(dl):
    d, eng, tmp = dl
    a = eng.add(EVAL)["job_id"]
    other = tmp / "elsewhere"; other.mkdir()
    (other / "tiny.peval").write_text("p")
    assert d.status()["jobs"][a]["state"] == "missing"
    s = d.set_location(a, str(other))
    assert s["jobs"][a]["state"] == "ok" and s["jobs"][a]["own"] is True and s["jobs"][a]["location"] == str(other)
    os.rename(other / "tiny.peval", tmp / "tiny.peval")                                       # moved: it knows where it was
    assert d.status()["jobs"][a]["location"] == str(other) and d.status()["jobs"][a]["state"] == "missing"
    assert d.default_dir() == str(tmp / "Downloads") and d.status()["default_is_set"] is False
    d.set_default(str(tmp), create=False)
    assert d.status()["default"] == str(tmp) and d.status()["default_is_set"] is True


def test_folders_must_exist_unless_told_to_create_them(dl):
    d, eng, tmp = dl
    a = eng.add(EVAL)["job_id"]
    with pytest.raises(DownloadsError) as e:
        d.set_location(a, str(tmp / "nope"))
    assert e.value.status == 404 and not (tmp / "nope").exists()
    d.set_location(a, str(tmp / "made"), create=True)
    assert (tmp / "made").is_dir()
    with pytest.raises(DownloadsError):
        d.set_location("jnosuch", str(tmp))
    for bad in ["", "   ", None, 5, "a\x00b"]:
        with pytest.raises(DownloadsError):
            d.set_default(bad)
    f = tmp / "afile"; f.write_text("x")
    with pytest.raises(DownloadsError):
        d.set_default(str(f))


def test_adopt_adds_each_valid_file_once_never_starts_and_links_existing_jobs(dl):
    d, eng, tmp = dl
    folder = tmp / "Downloads"; folder.mkdir()
    (folder / "corpus.ptorrent").write_text(json.dumps(CORPUS))
    (folder / "eval.ptorrent").write_text(json.dumps(EVAL))
    (folder / "bad.ptorrent").write_text(json.dumps({"type": "corpus", "name": "x"}))
    (folder / "junk.ptorrent").write_text("{{")
    (folder / "notes.txt").write_text("ignored")
    existing = eng.add(EVAL)["job_id"]                                                           # same name as eval.ptorrent
    r = d.adopt()
    assert [x["file"] for x in r["added"]] == ["corpus.ptorrent"]
    assert [x["file"] for x in r["linked"]] == ["eval.ptorrent"] and r["linked"][0]["job"] == existing
    assert sorted(x["file"] for x in r["refused"]) == ["bad.ptorrent", "junk.ptorrent"]
    assert len(eng._jobs) == 2 and all(j.status in ("QUEUED", "BLOCKED") for j in eng._jobs.values())
    again = d.adopt()
    assert again["added"] == [] and len(eng._jobs) == 2                                         # idempotent
    assert all(v["location"] == str(folder / "seeds") and not v["own"] and v["ptorrent_file"].endswith(".ptorrent") for v in d.status()["jobs"].values())   # seeds are looked for in <folder>/seeds


def test_adopt_refuses_links_out_of_the_folder(dl):
    d, eng, tmp = dl
    folder = tmp / "Downloads"; folder.mkdir()
    out = tmp / "o.ptorrent"; out.write_text(json.dumps(CORPUS))
    os.symlink(out, folder / "link.ptorrent")
    r = d.adopt()
    assert r["added"] == [] and r["refused"][0]["file"] == "link.ptorrent"


def test_state_file_is_private_and_survives_garbage(dl):
    d, eng, tmp = dl
    d.set_default(str(tmp))
    assert oct(os.stat(d.path).st_mode & 0o777) == "0o600"
    open(d.path, "w").write("[1,2")
    assert d.status()["default"] == str(tmp / "Downloads")                                      # unreadable state falls back, never raises


def test_seeds_folder_is_its_own_setting_and_defaults_beside_the_ptorrents(dl):
    d, eng, tmp = dl
    a = eng.add(CORPUS)["job_id"]
    assert d.status()["seeds"] == str(tmp / "Downloads" / "seeds") and d.status()["seeds_is_set"] is False
    s = tmp / "elsewhere"; s.mkdir(); (s / "monad_tiny.bin").write_bytes(b"x"); (s / "tiny.txt").write_text("t")
    r = d.set_seeds(str(s))
    assert r["seeds"] == str(s) and r["seeds_is_set"] is True and r["jobs"][a]["state"] == "ok" and r["jobs"][a]["own"] is False
    d.set_default(str(tmp))                                                                     # moving the .ptorrent folder does not move an explicit seeds folder
    assert d.status()["seeds"] == str(s)
    with pytest.raises(DownloadsError):
        d.set_seeds(str(tmp / "nope"))


def test_ignore_and_remove_job(dl):
    d, eng, tmp = dl
    (tmp / "Downloads" / "seeds").mkdir(parents=True)
    a = eng.add(CORPUS)["job_id"]
    (tmp / "Downloads" / "seeds" / "tiny.txt").write_text("t")                                   # one of two there: a problem
    assert d.status()["jobs"][a]["problem"] is True and d.status()["jobs"][a]["ignored"] is False
    assert d.ignore(a)["jobs"][a]["ignored"] is True
    (tmp / "Downloads" / "seeds" / "monad_tiny.bin").write_bytes(b"x")                          # files back: complete, nothing to ignore
    s = d.status()["jobs"][a]; assert s["complete"] is True and s["problem"] is False and s["ignored"] is False
    with pytest.raises(DownloadsError) as e:
        d.ignore("jnosuch")
    assert e.value.status == 404
    eng._jobs[a].status = "RUNNING"
    with pytest.raises(DownloadsError) as e:
        d.remove_job(a)
    assert e.value.status == 409 and a in eng._jobs                                            # a running job is not removed
    eng._jobs[a].status = "QUEUED"
    r = d.remove_job(a)
    assert a not in eng._jobs and a not in r["jobs"]
    assert (tmp / "Downloads" / "seeds" / "tiny.txt").exists()                                  # nothing deleted from disk
    assert eng.db.query_one("SELECT 1 FROM jobs WHERE id=?", (a,)) is None
    assert any(ev["kind"] == "JOB_REMOVED" and ev["job_id"] == a for ev in eng.events())
    eng2 = Engine(str(tmp / "eng")); assert a not in eng2._jobs; eng2.close()                    # still gone after a restart


# ── the evaluator engines from the web layer ──
MOD = {"name": "sum", "language": "python", "mode": "stream", "source": 'import sys, json\nn = 0\nfor l in sys.stdin:\n    n += 1\nprint(json.dumps({"lines": n}))\n'}
EVMOD = {"ptorrent_version": "1.2", "type": "evaluation", "name": "Eval with modules", "output": "x.peval", "color": "gold", "evaluation": {"modules": [MOD]}}


def test_evaluation_status_and_local_run_through_the_web_layer(dl):
    import time
    from ptorrentd.downloads import Evaluation, EvalError
    d, eng, tmp = dl
    ev = Evaluation(eng, d)
    jid = eng.add({**EVMOD, "evaluation": {"modules": [MOD]}, "output": "x.peval"})["job_id"]
    st = ev.status(jid); assert st["declared"][0]["name"] == "sum" and st["can_local"] is False and st["data_state"] is None       # x.peval is not in the folder yet
    with pytest.raises(EvalError) as e: ev.start(jid, "local")
    assert e.value.status == 409
    (tmp / "Downloads" / "seeds").mkdir(parents=True); (tmp / "Downloads" / "seeds" / "x.peval").write_text("a\nb\nc\n")
    st = ev.status(jid); assert st["can_local"] is True
    ev.start(jid, "local")
    for _ in range(100):
        if ev.status(jid)["data_state"] == "USED" and not ev.status(jid)["running"]: break
        time.sleep(0.1)
    st = ev.status(jid); assert st["data_state"] == "USED" and st["runs"][0]["status"] == "OK" and (tmp / "Downloads" / "seeds" / "x.peval").exists()   # USED, and the data is kept
    with pytest.raises(EvalError): ev.start(jid, "nonsense")
    with pytest.raises(EvalError) as e: ev.status("jnosuch")
    assert e.value.status == 404
    plain = eng.add({"ptorrent_version": "1.2", "type": "evaluation", "name": "plain", "output": "p.peval", "color": "gold", "evaluation": {"j_col": "a"}})["job_id"]
    assert ev.status(plain)["declared"] == []
    with pytest.raises(EvalError) as e: ev.start(plain, "local")
    assert e.value.status == 409


def test_automatic_trigger_runs_once_when_the_data_has_arrived_and_leaves_failures_alone(dl):
    import time
    from ptorrentd.downloads import Evaluation
    d, eng, tmp = dl
    ev = Evaluation(eng, d)
    seeds = tmp / "Downloads" / "seeds"; seeds.mkdir(parents=True)
    auto = eng.add({**EVMOD, "name": "auto one", "output": "a.peval", "evaluation": {"modules": [MOD], "auto": True}})["job_id"]
    manual = eng.add({**EVMOD, "name": "manual one", "output": "m.peval", "evaluation": {"modules": [MOD]}})["job_id"]
    bad = eng.add({**EVMOD, "name": "failing auto", "output": "f.peval", "evaluation": {"modules": [{"name": "bad", "language": "python", "source": "import sys\nsys.stdin.read()\nraise SystemExit(1)"}], "auto": True}})["job_id"]
    assert ev.status(auto)["auto"] is True and ev.status(manual)["auto"] is False
    assert ev.autorun_once() == []                                                                       # no data yet: nothing starts
    for n in ("a.peval", "m.peval", "f.peval"): (seeds / n).write_text("1\n2\n")
    assert sorted(ev.autorun_once()) == sorted([auto, bad])                                              # the data arrived: the two auto jobs start; the manual one does not
    for _ in range(100):
        if all(ev.status(j)["data_state"] in ("USED", "FAILED") and not ev.status(j)["running"] for j in (auto, bad)): break
        time.sleep(0.1)
    assert ev.status(auto)["data_state"] == "USED" and ev.status(bad)["data_state"] == "FAILED" and ev.status(manual)["data_state"] is None
    assert ev.autorun_once() == []                                                                       # once only: a USED job is not redone and a FAILED one is not retried on its own
    ev.start(manual, "local")                                                                            # the manual trigger works whatever auto says
    for _ in range(100):
        if ev.status(manual)["data_state"] == "USED": break
        time.sleep(0.1)
    assert ev.status(manual)["data_state"] == "USED"
    assert any(e["kind"] == "EVALUATE_AUTO" and e["job_id"] == auto for e in eng.events())


def test_a_done_job_whose_data_set_was_deleted_goes_back_to_queued(dl):
    d, eng, tmp = dl
    seeds = tmp / "Downloads" / "seeds"; seeds.mkdir(parents=True)
    jid = eng.add(CORPUS)["job_id"]
    eng._jobs[jid].status = "DONE"
    assert d.reconcile() == []                                                                 # never seen with its files: left alone (its output may live in the artifact store)
    (seeds / "monad_tiny.bin").write_bytes(b"x"); (seeds / "tiny.txt").write_text("t")
    assert d.reconcile() == [] and d._read()["had"] == {jid: True}                             # seen complete: remembered
    os.remove(seeds / "tiny.txt")                                                              # the data set is deleted
    assert d.reconcile() == [jid] and str(eng._jobs[jid].status) == "QUEUED"
    assert d._read()["had"] == {} and d.reconcile() == []                                      # once: it is not requeued again and again
    ev = [e for e in eng.events(0, 1000) if e["kind"] == "JOB_REQUEUED"]
    assert ev and "deleted" in ev[-1]["payload"]["reason"]


def test_ignored_encrypted_and_running_jobs_are_not_requeued(dl):
    d, eng, tmp = dl
    seeds = tmp / "Downloads" / "seeds"; seeds.mkdir(parents=True)
    a = eng.add(CORPUS)["job_id"]; eng._jobs[a].status = "DONE"
    (seeds / "monad_tiny.bin").write_bytes(b"x"); (seeds / "tiny.txt").write_text("t")
    d.reconcile()
    os.rename(seeds / "tiny.txt", seeds / "tiny.txt.ptenc"); os.rename(seeds / "monad_tiny.bin", seeds / "monad_tiny.bin.ptenc")
    assert d.reconcile() == []                                                                 # sealed (encrypted), not deleted
    os.remove(seeds / "tiny.txt.ptenc")
    st = d._read(); st["ignored"][a] = True; d._write(st)
    assert d.reconcile() == [] and str(eng._jobs[a].status) == "DONE"                          # the owner chose to deal with it later
    st = d._read(); st["ignored"].pop(a); d._write(st); eng._jobs[a].status = "RUNNING"
    assert d.reconcile() == []                                                                 # only DONE jobs


def test_a_done_crawl_with_an_artifact_is_not_red_for_a_bin_that_was_never_there(dl):
    d, eng, tmp = dl
    (tmp / "Downloads" / "seeds").mkdir(parents=True)
    a = eng.add(CORPUS)["job_id"]; j = eng._jobs[a]
    j.status, j.progress = "DONE", {"artifact": "ab" * 32, "studied": 3}
    st = d.status()["jobs"][a]
    assert st["state"] == "missing" and st["seen"] is False and st["problem"] is False          # the output is in the artifact store
    j.progress = {}
    assert d.status()["jobs"][a]["problem"] is True                                             # no artifact and no files: still red (unchanged)
    (tmp / "Downloads" / "seeds" / "monad_tiny.bin").write_bytes(b"x")
    j.progress = {"artifact": "ab" * 32}
    assert d.status()["jobs"][a]["problem"] is True                                             # one of the two files is there: something moved
