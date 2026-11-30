"""Encrypting a seed at rest (web layer; the core is untouched).

A seed is the file(s) a .ptorrent names in its seeds folder. ``encrypt`` writes ``<name>.ptenc`` beside each one; ``decrypt`` writes the plain file back.

Design (Cody 2026-11-30: at rest, per-seed key; library: ``cryptography``):
  * one random 256-bit **data key** per seed file; the file is AES-256-GCM in 1 MiB chunks (so a multi-GB .bin streams, never loads whole);
  * the data key is **wrapped** (AES-256-GCM) under a key-encryption key = scrypt(passphrase, random salt). Changing the passphrase re-wraps, never re-encrypts the data;
  * chunk nonce = 4 random bytes (per file) ‖ 8-byte counter; the AAD of every chunk is the header bytes ‖ chunk index ‖ final-flag, so a chunk cannot be moved, dropped
    from the end (truncation) or edited without the tag failing; the header itself is authenticated the same way (it is in every AAD and in the wrap's AAD);
  * the passphrase is never stored, logged or put in an event. Nothing is guessed: a wrong passphrase fails at the wrap tag (``BadPassphrase``), a damaged file at a chunk tag.
  * the plain file is **kept** unless ``remove_plain`` is asked for, and then only after the ciphertext has been decrypted back and matched the original sha256 (no data is
    lost to a bad write). The sha256 goes into the event, never into the header (a guessable dataset's hash in a header would be a confirmation oracle).

File layout::

    b"PTENC1\\n" ‖ uint32 header_len ‖ header JSON (utf-8) ‖ chunks…      each chunk = uint32 ct_len ‖ ciphertext+tag(16)

header = {"v": 1, "cipher": "AES-256-GCM", "kdf": {"name": "scrypt", "n", "r", "p", "salt"}, "wrap": {"nonce", "key"}, "nonce_prefix", "chunk": 1048576, "name": <plain name>}
(bytes are hex).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"PTENC1\n"
SUFFIX = ".ptenc"
CHUNK = 1 << 20
SCRYPT = {"n": 1 << 17, "r": 8, "p": 1}             # ≈128 MiB, ≈0.3 s: OWASP's floor for scrypt (n=2^17, r=8, p=1); cited, not tuned
MIN_PASSPHRASE = 12
MAX_HEADER = 4096


class SeedCryptError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class BadPassphrase(SeedCryptError):
    def __init__(self):
        super().__init__("wrong passphrase (or the header was altered)", 403)


class Damaged(SeedCryptError):
    def __init__(self, why):
        super().__init__(f"encrypted file is damaged or was altered: {why}", 422)


def _kek(passphrase: str, kdf: dict) -> bytes:
    return Scrypt(salt=bytes.fromhex(kdf["salt"]), length=32, n=kdf["n"], r=kdf["r"], p=kdf["p"]).derive(passphrase.encode("utf-8"))


def _nonce(prefix: bytes, i: int) -> bytes:
    return prefix + struct.pack(">Q", i)


def _aad(header: bytes, i: int, final: bool) -> bytes:
    return header + struct.pack(">QB", i, 1 if final else 0)


def _check_passphrase(p):
    if not isinstance(p, str) or len(p) < MIN_PASSPHRASE:
        raise SeedCryptError(f"a passphrase of at least {MIN_PASSPHRASE} characters is required")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def encrypt_file(src: str, dst: str, passphrase: str, name: str = "") -> dict:
    """Encrypt ``src`` to ``dst`` (written to a temp file in the same folder, then renamed). Returns ``{sha256, size, out_size}`` of the plain data."""
    _check_passphrase(passphrase)
    salt, dkey, prefix, wnonce = os.urandom(16), os.urandom(32), os.urandom(4), os.urandom(12)
    kdf = {"name": "scrypt", **SCRYPT, "salt": salt.hex()}
    wrapped = AESGCM(_kek(passphrase, kdf)).encrypt(wnonce, dkey, b"PTENC1 wrap")
    header = json.dumps({"v": 1, "cipher": "AES-256-GCM", "kdf": kdf, "wrap": {"nonce": wnonce.hex(), "key": wrapped.hex()},
                         "nonce_prefix": prefix.hex(), "chunk": CHUNK, "name": name or os.path.basename(src)}, sort_keys=True).encode("utf-8")
    gcm, h, size, out_size = AESGCM(dkey), hashlib.sha256(), 0, 0
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dst)), prefix=".ptenc-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            out.write(MAGIC + struct.pack(">I", len(header)) + header)
            i, cur = 0, f.read(CHUNK)
            while True:
                nxt = f.read(CHUNK) if cur else b""
                final = not nxt                                   # the last chunk (possibly empty for an empty file) carries the final flag
                ct = gcm.encrypt(_nonce(prefix, i), cur, _aad(header, i, final))
                out.write(struct.pack(">I", len(ct)) + ct)
                h.update(cur); size += len(cur); i += 1
                if final:
                    break
                cur = nxt
            out.flush(); os.fsync(out.fileno())
            out_size = out.tell()
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return {"sha256": h.hexdigest(), "size": size, "out_size": out_size}


def _read_header(f):
    if f.read(len(MAGIC)) != MAGIC:
        raise Damaged("not a PTENC1 file")
    raw = f.read(4)
    if len(raw) != 4:
        raise Damaged("short header")
    (n,) = struct.unpack(">I", raw)
    if not 0 < n <= MAX_HEADER:
        raise Damaged("header length out of range")
    hb = f.read(n)
    if len(hb) != n:
        raise Damaged("short header")
    try:
        hd = json.loads(hb.decode("utf-8"))
        if hd.get("v") != 1 or hd.get("cipher") != "AES-256-GCM" or hd["kdf"]["name"] != "scrypt":
            raise ValueError("unsupported")
        for k in ("n", "r", "p"):
            if not isinstance(hd["kdf"][k], int) or hd["kdf"][k] < 1:
                raise ValueError("kdf")
        if hd["kdf"]["n"] > (1 << 20) or hd["kdf"]["r"] > 16 or hd["kdf"]["p"] > 4:        # a hostile header must not make us burn memory
            raise ValueError("kdf cost out of range")
        bytes.fromhex(hd["kdf"]["salt"]); bytes.fromhex(hd["wrap"]["nonce"]); bytes.fromhex(hd["wrap"]["key"]); bytes.fromhex(hd["nonce_prefix"])
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as ex:
        raise Damaged(f"bad header ({ex})")
    return hb, hd


def info(path: str) -> dict:
    """What a .ptenc says about itself without any passphrase (the header holds no key material in the clear)."""
    with open(path, "rb") as f:
        _, hd = _read_header(f)
    return {"cipher": hd["cipher"], "kdf": hd["kdf"]["name"], "name": hd.get("name", ""), "size_on_disk": os.path.getsize(path)}


def _unwrap(hd: dict, passphrase: str) -> bytes:
    try:
        return AESGCM(_kek(passphrase, hd["kdf"])).decrypt(bytes.fromhex(hd["wrap"]["nonce"]), bytes.fromhex(hd["wrap"]["key"]), b"PTENC1 wrap")
    except InvalidTag:
        raise BadPassphrase()


def decrypt_file(src: str, dst: str, passphrase: str) -> dict:
    """Decrypt ``src`` to ``dst`` (temp file, then rename; on any failure nothing is left at ``dst``). Returns ``{sha256, size}`` of the plain data."""
    with open(src, "rb") as f:
        hb, hd = _read_header(f)
        gcm, prefix = AESGCM(_unwrap(hd, passphrase)), bytes.fromhex(hd["nonce_prefix"])
        h, size = hashlib.sha256(), 0
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dst)), prefix=".ptdec-", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                i, final = 0, False
                while not final:
                    raw = f.read(4)
                    if len(raw) != 4:
                        raise Damaged("truncated (no final chunk)")
                    (n,) = struct.unpack(">I", raw)
                    if not 16 <= n <= hd["chunk"] + 16:
                        raise Damaged("chunk length out of range")
                    ct = f.read(n)
                    if len(ct) != n:
                        raise Damaged("truncated chunk")
                    final = not f.peek(1)[:1]                     # BufferedReader.peek: is anything left after this chunk?
                    try:
                        pt = gcm.decrypt(_nonce(prefix, i), ct, _aad(hb, i, final))
                    except InvalidTag:
                        raise Damaged(f"chunk {i} failed its tag")
                    out.write(pt); h.update(pt); size += len(pt); i += 1
                if f.read(1):
                    raise Damaged("data after the final chunk")
                out.flush(); os.fsync(out.fileno())
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    return {"sha256": h.hexdigest(), "size": size}


class SeedCrypt:
    """Encrypt / decrypt / report the seed files of a job, in the folder ``Downloads`` says they live in. Emits ``SEED_ENCRYPTED`` / ``SEED_DECRYPTED`` events (names and hashes only)."""

    def __init__(self, downloads, engine):
        self.downloads = downloads
        self.engine = engine

    def _files(self, job):
        from .downloads import expected_names
        j = (getattr(self.engine, "_jobs", None) or {}).get(job)
        if j is None:
            raise SeedCryptError("no such job", 404)
        st = self.downloads._read()
        loc = st["jobs"].get(job) or self.downloads.seeds_dir(st)
        names = expected_names(self.downloads._job_raw(j))
        if not names:
            raise SeedCryptError("this job names no seed files", 409)
        return loc, names

    def status(self, job) -> dict:
        loc, names = self._files(job)
        rows = []
        for n in names:
            p, e = os.path.join(loc, n), os.path.join(loc, n + SUFFIX)
            row = {"name": n, "plain": os.path.isfile(p), "encrypted": os.path.isfile(e)}
            if row["encrypted"]:
                try:
                    row["info"] = info(e)
                except (OSError, SeedCryptError) as ex:
                    row["info"] = {"error": str(ex)}
            rows.append(row)
        return {"job": job, "location": loc, "files": rows}

    def encrypt(self, job, passphrase, remove_plain=False) -> dict:
        _check_passphrase(passphrase)
        loc, names = self._files(job)
        todo = [n for n in names if os.path.isfile(os.path.join(loc, n))]
        if not todo:
            raise SeedCryptError("none of this job's seed files is present to encrypt", 409)
        done = []
        for n in todo:
            src, dst = os.path.join(loc, n), os.path.join(loc, n + SUFFIX)
            if os.path.exists(dst):
                raise SeedCryptError(f"{n}{SUFFIX} already exists (decrypt or move it first; nothing is overwritten)", 409)
        for n in todo:
            src, dst = os.path.join(loc, n), os.path.join(loc, n + SUFFIX)
            r = encrypt_file(src, dst, passphrase, n)
            with tempfile.TemporaryDirectory(dir=loc) as td:                         # the round trip: the ciphertext must give the original back before anything is removed
                back = decrypt_file(dst, os.path.join(td, "check"), passphrase)
            if back["sha256"] != r["sha256"] or back["sha256"] != _sha256_file(src):
                os.remove(dst)
                raise SeedCryptError(f"round-trip check failed for {n}; the plain file was not touched and the ciphertext was discarded", 500)
            removed = False
            if remove_plain is True:
                os.remove(src); removed = True
            done.append({"name": n, "sha256": r["sha256"], "size": r["size"], "plain_removed": removed})
            self.engine._emit("SEED_ENCRYPTED", {"job_id": job, "file": n, "sha256": r["sha256"], "size": r["size"], "cipher": "AES-256-GCM", "kdf": "scrypt", "plain_removed": removed}, job)
        return {"job": job, "encrypted": done}

    def decrypt(self, job, passphrase) -> dict:
        _check_passphrase(passphrase)
        loc, names = self._files(job)
        todo = [n for n in names if os.path.isfile(os.path.join(loc, n + SUFFIX))]
        if not todo:
            raise SeedCryptError("none of this job's seed files is encrypted", 409)
        for n in todo:
            if os.path.exists(os.path.join(loc, n)):
                raise SeedCryptError(f"{n} already exists in plain form (nothing is overwritten)", 409)
        done = []
        for n in todo:
            r = decrypt_file(os.path.join(loc, n + SUFFIX), os.path.join(loc, n), passphrase)
            done.append({"name": n, "sha256": r["sha256"], "size": r["size"]})
            self.engine._emit("SEED_DECRYPTED", {"job_id": job, "file": n, "sha256": r["sha256"], "size": r["size"]}, job)
        return {"job": job, "decrypted": done}
