"""The .ptorrent library (ptorrentd/library.py): list, open, modify, save; every name is untrusted; the core decides what may be written; nothing is lost."""
import json
import os
import sys
import tempfile
import unicodedata

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd.library import Library, LibraryError, MAX_BYTES  # noqa: E402

GOOD = {"ptorrent_version": "1.2", "type": "dataset", "name": "A dataset", "description": "d", "color": "gold", "primary_tags": ["X"]}


@pytest.fixture
def lib(tmp_path):
    return Library(str(tmp_path / "lib"), str(tmp_path / "hist"))


def write(lib, name, doc):
    os.makedirs(lib.dir, exist_ok=True)
    open(os.path.join(lib.dir, name), "w", encoding="utf-8").write(doc if isinstance(doc, str) else json.dumps(doc))


def test_list_shows_what_the_core_says_about_each_file(lib):
    write(lib, "good.ptorrent", GOOD)
    write(lib, "bad.ptorrent", {"type": "corpus", "name": "no bin and no pages"})
    write(lib, "garbage.ptorrent", "not json {")
    write(lib, "eht_σface.ptorrent", {**GOOD, "name": "Unicode name"})
    write(lib, "notes.txt", "ignored"); write(lib, ".hidden.ptorrent", GOOD)
    rows = {r["name"]: r for r in lib.files()}
    assert set(rows) == {"good.ptorrent", "bad.ptorrent", "garbage.ptorrent", "eht_σface.ptorrent"}                  # no .txt, no hidden file
    assert rows["good.ptorrent"]["valid"] is True and rows["good.ptorrent"]["title"] == "A dataset" and rows["good.ptorrent"]["type"] == "dataset"
    assert rows["bad.ptorrent"]["valid"] is False and "needs `bin`" in rows["bad.ptorrent"]["error"]
    assert rows["garbage.ptorrent"]["valid"] is False and rows["garbage.ptorrent"]["error"]


def test_list_flags_cybersecurity_and_held_files(lib):
    sec = {"track": "cybersecurity", "labels": {"tlp": "CLEAR"}, "disclosure": {"status": "in_progress"}, "jurisdiction": {"researcher_country": "DE", "acknowledged": True}}
    write(lib, "held.ptorrent", {**GOOD, "security": sec})
    r = lib.files()[0]
    assert r["valid"] and r["cybersecurity"] is True and r["held"] is True


def test_list_ignores_symlinks_that_leave_the_library(lib, tmp_path):
    write(lib, "good.ptorrent", GOOD)
    outside = tmp_path / "secret.ptorrent"; outside.write_text(json.dumps(GOOD))
    os.symlink(outside, os.path.join(lib.dir, "link.ptorrent"))
    assert [r["name"] for r in lib.files()] == ["good.ptorrent"]
    with pytest.raises(LibraryError):
        lib.read("link.ptorrent")


@pytest.mark.parametrize("bad", ["../x.ptorrent", "a/b.ptorrent", "..\\x.ptorrent", ".hidden.ptorrent", "x", "x.json", "x.ptorrent.exe", "a\x00b.ptorrent", "a\nb.ptorrent",
                                 "/etc/passwd", "x" * 130 + ".ptorrent", "", None, 5, "..ptorrent", "a..b.ptorrent"])
def test_names_are_one_safe_segment(lib, bad):
    write(lib, "good.ptorrent", GOOD)
    with pytest.raises(LibraryError):
        lib.read(bad)
    with pytest.raises(LibraryError):
        lib.save(bad, GOOD)
    assert os.listdir(lib.dir) == ["good.ptorrent"]                                      # nothing was created anywhere


def test_read_returns_the_document_and_its_summary(lib):
    write(lib, "good.ptorrent", GOOD)
    r = lib.read("good.ptorrent")
    assert r["doc"] == GOOD and r["valid"] is True
    with pytest.raises(LibraryError) as e:
        lib.read("missing.ptorrent")
    assert e.value.status == 404
    write(lib, "garbage.ptorrent", "{bad")
    with pytest.raises(LibraryError, match="not valid JSON"):
        lib.read("garbage.ptorrent")


def test_an_invalid_file_can_still_be_opened_to_be_repaired(lib):
    write(lib, "bad.ptorrent", {"type": "corpus", "name": "no bin"})
    r = lib.read("bad.ptorrent")
    assert r["valid"] is False and r["doc"]["name"] == "no bin"                          # opening is allowed; SAVING it back is what the core refuses


def test_save_new_then_overwrite_keeps_the_previous_version(lib):
    r = lib.save("new.ptorrent", GOOD)
    assert r["saved"] and not r["replaced"] and lib.read("new.ptorrent")["doc"] == GOOD
    with pytest.raises(LibraryError) as e:
        lib.save("new.ptorrent", {**GOOD, "name": "changed"})
    assert e.value.status == 409 and lib.read("new.ptorrent")["doc"]["name"] == "A dataset"         # refused, unchanged
    before = open(os.path.join(lib.dir, "new.ptorrent"), "rb").read()
    r = lib.save("new.ptorrent", {**GOOD, "name": "changed"}, overwrite=True)
    assert r["replaced"] and lib.read("new.ptorrent")["doc"]["name"] == "changed"
    assert open(os.path.join(lib.history, r["previous_version"]), "rb").read() == before            # the old bytes are kept, outside the library
    assert not os.path.dirname(os.path.join(lib.history, r["previous_version"])) == lib.dir


def test_several_saves_in_one_second_keep_every_older_copy(lib):
    lib.save("n.ptorrent", GOOD)
    kept = set()
    for i in range(5):
        kept.add(lib.save("n.ptorrent", {**GOOD, "name": f"v{i}"}, overwrite=True)["previous_version"])
    assert len(kept) == 5 and len(os.listdir(lib.history)) == 5                          # nothing was overwritten


def test_the_core_decides_what_may_be_written(lib):
    for bad in ({"name": "no type"}, {"type": "nonsense", "name": "x"}, {"type": "corpus", "name": "x"}, [], "text", None,
                {**GOOD, "security": {"track": "cybersecurity"}}, {**GOOD, "security": {"level": 3}}):
        with pytest.raises(LibraryError):
            lib.save("x.ptorrent", bad)
    assert not os.path.exists(os.path.join(lib.dir, "x.ptorrent"))


def test_save_is_atomic_and_leaves_no_temp_files_and_normal_permissions(lib):
    lib.save("a.ptorrent", GOOD); lib.save("a.ptorrent", {**GOOD, "name": "b"}, overwrite=True)
    assert sorted(os.listdir(lib.dir)) == ["a.ptorrent"]
    assert oct(os.stat(os.path.join(lib.dir, "a.ptorrent")).st_mode & 0o777) == "0o644"
    text = open(os.path.join(lib.dir, "a.ptorrent"), encoding="utf-8").read()
    assert text.endswith("}\n") and "σ" not in text and json.loads(text)["name"] == "b"


def test_unicode_is_kept_not_escaped_and_names_are_nfc(lib):
    r = lib.save("σ-face.ptorrent", {**GOOD, "name": "J ratio σ ½ ∞"})
    assert "σ" in open(os.path.join(lib.dir, r["name"]), encoding="utf-8").read()
    decomposed = unicodedata.normalize("NFD", "é.ptorrent")
    assert lib.save(decomposed, GOOD)["name"] == unicodedata.normalize("NFC", "é.ptorrent")


def test_size_cap(lib):
    huge = {**GOOD, "description": "x" * (MAX_BYTES + 10)}
    with pytest.raises(LibraryError, match="too large"):
        lib.save("huge.ptorrent", huge)


def test_job_files_are_listed_and_opened_read_only():
    from ptorrent_core import Engine
    e = Engine(tempfile.mkdtemp(prefix="ptlib-"))
    try:
        jid = e.add({**GOOD, "name": "Job file"})["job_id"]
        l = Library(tempfile.mkdtemp(), tempfile.mkdtemp(), e)
        rows = l.jobs()
        assert [r["job"] for r in rows] == [jid] and rows[0]["title"] == "Job file" and rows[0]["valid"]
        assert l.read(job=jid)["doc"]["name"] == "Job file"
        with pytest.raises(LibraryError) as err:
            l.read(job="nope")
        assert err.value.status == 404
    finally:
        e.close()
