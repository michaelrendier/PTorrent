"""Seed encryption at rest (ptorrentd/seedcrypt.py): round trip, wrong passphrase, tampering, truncation, nothing overwritten, plain removed only after a verified round trip."""
import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrentd import seedcrypt as sc  # noqa: E402
from ptorrentd.downloads import Downloads  # noqa: E402

PW = "correct horse battery"
CORPUS = {"ptorrent_version": "1.0", "type": "corpus", "name": "Tiny corpus", "bin": "monad_tiny.bin", "txt": "tiny.txt", "color": "blue", "primary_tags": ["X"]}


@pytest.fixture(autouse=True)
def small_chunks(monkeypatch):
    monkeypatch.setattr(sc, "CHUNK", 64)                      # many chunks from small data
    monkeypatch.setitem(sc.SCRYPT, "n", 1 << 10)              # fast KDF for tests only


@pytest.mark.parametrize("data", [b"", b"x", b"a" * 64, b"b" * 65, os.urandom(1000)])
def test_round_trip(tmp_path, data):
    (tmp_path / "p").write_bytes(data)
    r = sc.encrypt_file(str(tmp_path / "p"), str(tmp_path / "p.ptenc"), PW)
    assert r["sha256"] == hashlib.sha256(data).hexdigest() and r["size"] == len(data)
    if len(data) >= 16:
        assert data[:32] not in (tmp_path / "p.ptenc").read_bytes()
    assert sc.decrypt_file(str(tmp_path / "p.ptenc"), str(tmp_path / "q"), PW)["sha256"] == r["sha256"]
    assert (tmp_path / "q").read_bytes() == data


def test_wrong_passphrase_and_short_passphrase(tmp_path):
    (tmp_path / "p").write_bytes(b"secret" * 50)
    sc.encrypt_file(str(tmp_path / "p"), str(tmp_path / "e"), PW)
    with pytest.raises(sc.BadPassphrase):
        sc.decrypt_file(str(tmp_path / "e"), str(tmp_path / "q"), "wrong passphrase!!")
    assert not (tmp_path / "q").exists() and not [f for f in os.listdir(tmp_path) if f.endswith(".part")]
    with pytest.raises(sc.SeedCryptError):
        sc.encrypt_file(str(tmp_path / "p"), str(tmp_path / "e2"), "short")


def test_tamper_truncate_reorder_and_trailing_are_caught(tmp_path):
    data = os.urandom(300)
    (tmp_path / "p").write_bytes(data)
    sc.encrypt_file(str(tmp_path / "p"), str(tmp_path / "e"), PW)
    good = (tmp_path / "e").read_bytes()
    def tries(blob):
        (tmp_path / "bad").write_bytes(blob)
        with pytest.raises(sc.Damaged):
            sc.decrypt_file(str(tmp_path / "bad"), str(tmp_path / "out"), PW)
        assert not (tmp_path / "out").exists()
    tries(good[:-1])                                              # cut inside the last chunk
    ln = 4 + 64 + 16
    tries(good[:-ln])                                             # drop the whole final chunk: truncation at a boundary
    tries(good + b"\0")                                           # trailing data
    flipped = bytearray(good); flipped[-5] ^= 1; tries(bytes(flipped))
    (hl,) = __import__("struct").unpack(">I", good[7:11]); body = good[11 + hl:]
    c1, c2 = body[:ln], body[ln:2 * ln]
    tries(good[:11 + hl] + c2 + c1 + body[2 * ln:])               # swap two chunks


def test_hostile_header_cost_is_refused(tmp_path):
    import json, struct
    hd = json.dumps({"v": 1, "cipher": "AES-256-GCM", "kdf": {"name": "scrypt", "n": 1 << 30, "r": 8, "p": 1, "salt": "00"}, "wrap": {"nonce": "00", "key": "00"}, "nonce_prefix": "00"}).encode()
    (tmp_path / "h").write_bytes(sc.MAGIC + struct.pack(">I", len(hd)) + hd)
    with pytest.raises(sc.Damaged):
        sc.decrypt_file(str(tmp_path / "h"), str(tmp_path / "o"), PW)


@pytest.fixture
def job(tmp_path):
    eng = Engine(str(tmp_path / "eng"))
    d = Downloads(str(tmp_path / "eng"), eng, str(tmp_path / "Downloads"))
    seeds = tmp_path / "Downloads" / "seeds"; seeds.mkdir(parents=True)
    (seeds / "monad_tiny.bin").write_bytes(os.urandom(500)); (seeds / "tiny.txt").write_text("hello " * 40)
    jid = eng.add(CORPUS)["job_id"]
    yield sc.SeedCrypt(d, eng), d, eng, jid, seeds
    eng.close()


def test_job_encrypt_keeps_plain_by_default_then_decrypt_refuses_to_overwrite(job):
    s, d, eng, jid, seeds = job
    r = s.encrypt(jid, PW)
    assert [f["plain_removed"] for f in r["encrypted"]] == [False, False] and (seeds / "tiny.txt.ptenc").exists() and (seeds / "tiny.txt").exists()
    with pytest.raises(sc.SeedCryptError):
        s.encrypt(jid, PW)                                         # nothing overwritten
    with pytest.raises(sc.SeedCryptError):
        s.decrypt(jid, PW)                                         # plain exists: nothing overwritten
    assert all(f["plain"] and f["encrypted"] for f in s.status(jid)["files"])


def test_remove_plain_then_state_is_locked_not_missing_and_decrypt_restores(job):
    s, d, eng, jid, seeds = job
    before = (seeds / "monad_tiny.bin").read_bytes()
    s.encrypt(jid, PW, remove_plain=True)
    assert not (seeds / "monad_tiny.bin").exists()
    st = d.status()["jobs"][jid]
    assert st["state"] == "locked" and st["problem"] is False and st["complete"] is False
    with pytest.raises(sc.BadPassphrase):
        s.decrypt(jid, "not the right one!!")
    s.decrypt(jid, PW)
    assert (seeds / "monad_tiny.bin").read_bytes() == before and d.status()["jobs"][jid]["state"] == "ok"
    kinds = [e["kind"] for e in eng.events(0, 1000)]
    assert "SEED_ENCRYPTED" in kinds and "SEED_DECRYPTED" in kinds


def test_passphrase_never_in_events(job):
    s, d, eng, jid, seeds = job
    s.encrypt(jid, PW)
    evs = eng.events(0, 1000)
    assert any(e["kind"] == "SEED_ENCRYPTED" for e in evs) and PW not in repr(evs)
