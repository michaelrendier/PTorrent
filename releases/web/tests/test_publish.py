"""A finished job's artifact is put in the job's folder under its readable name (2026-12-05).  Real engine, no network."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrentd.downloads import Downloads  # noqa: E402

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "My Corpus", "bin": "never_made.bin", "primary_tags": ["X"], "color": "cyan", "description": "t",
       "crawl": {"seeds": [{"tag": "W", "url": "https://example.org/x"}]}}


def make(tmp_path, data=b"hello corpus\n"):
    eng = Engine(str(tmp_path / "eng"))
    jid = eng.add(dict(DOC))["job_id"]
    art = eng.artifacts.acquire(data, kind="corpus", job_id=jid, producer_orcid="t", file_name="my-corpus.txt", ext=".txt")
    j = eng._jobs[jid]
    j.status, j.progress = "DONE", {"artifact": art.file_hash}
    return eng, Downloads(str(tmp_path / "eng"), eng, str(tmp_path / "dl")), jid, art


def test_the_file_appears_and_the_job_reports_it(tmp_path):
    eng, dl, jid, art = make(tmp_path)
    assert dl.status()["jobs"][jid]["files"][0] == {"name": "never_made.bin", "present": False, "size": 0, "encrypted": False}
    wrote = dl.publish()
    assert [os.path.basename(p) for p in wrote] == ["my-corpus.txt"] and open(wrote[0], "rb").read() == b"hello corpus\n"
    v = dl.status()["jobs"][jid]
    assert v["state"] == "ok" and not v["problem"] and v["files"][0]["name"] == "my-corpus.txt"
    assert dl.publish() == []


def test_nothing_is_overwritten_and_a_removed_file_is_not_put_back(tmp_path):
    eng, dl, jid, art = make(tmp_path)
    folder = dl.status()["jobs"][jid]["location"]
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, "my-corpus.txt"), "w").write("the owner's own file")
    (p,) = dl.publish()
    assert os.path.basename(p) == f"my-corpus-{art.file_hash[:8]}.txt"
    assert open(os.path.join(folder, "my-corpus.txt")).read() == "the owner's own file"
    os.remove(p)
    assert dl.publish() == [] and not os.path.exists(p)


def test_an_unfinished_job_publishes_nothing(tmp_path):
    eng, dl, jid, art = make(tmp_path)
    eng._jobs[jid].status = "RUNNING"
    assert dl.publish() == []
