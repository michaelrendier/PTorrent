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
    assert os.path.basename(v["location"]) == "My Corpus" and os.path.dirname(wrote[0]) == v["location"]
    assert dl.publish() == []


def test_nothing_is_overwritten_and_a_removed_file_is_not_put_back(tmp_path):
    eng, dl, jid, art = make(tmp_path)
    folder = os.path.join(dl.status()["jobs"][jid]["location"], "My Corpus")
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


def test_a_flat_file_from_before_is_moved_into_its_folder(tmp_path):
    eng, dl, jid, art = make(tmp_path)
    base = dl.status()["jobs"][jid]["location"]
    os.makedirs(base, exist_ok=True)
    open(os.path.join(base, "my-corpus.txt"), "wb").write(b"hello corpus\n")
    st = dl._read(); st["published"][jid] = {"hash": art.file_hash, "name": "my-corpus.txt"}; dl._write(st)
    (moved,) = dl.publish()
    assert moved == os.path.join(base, "My Corpus", "my-corpus.txt") and not os.path.exists(os.path.join(base, "my-corpus.txt"))
    assert dl.status()["jobs"][jid]["state"] == "ok" and dl.publish() == []


def test_a_title_becomes_one_safe_folder_name():
    from ptorrentd.downloads import folder_name
    assert folder_name("Ptolemy's War Corpus (part 1 of 4) / Ἀππιανός") == "Ptolemy's War Corpus (part 1 of 4) - Ἀππιανός"
    assert folder_name("../..") not in ("..", ".") and "/" not in folder_name("a/b\x00c")
    assert len(folder_name("Ω" * 500).encode()) <= 200
