"""The .ptorrent library: list, open, modify and save the .ptorrent files that already exist (Cody 2026-11-29).

A directory of ``*.ptorrent`` files (``<engine>/ptorrents`` by default, or ``--ptorrent-dir``, e.g. the repository's ``ptorrents/``), plus the files behind the jobs
the engine already holds (read-only sources: opening one to edit and saving writes a NEW file here).

Safety, because file names arrive from a page:
- a name is one path segment: no ``/``, ``\\``, NUL or control characters, not starting with ``.``, ending ``.ptorrent``, at most 120 characters, NFC-normalised;
  the resolved path must sit directly inside the directory (a symlink that points elsewhere is refused);
- a file is read only up to 2 MB;
- SAVE accepts only a document the CORE parses (``ptfile.parse``: the core is the authority), writes it atomically, and **never loses the previous version**: an
  overwritten file is first copied to the history directory (``<engine>/ptorrent-history/<name>.<UTC timestamp>``), outside the library directory.
"""
import json
import os
import re
import tempfile
import time
import unicodedata

from ptorrent_core import ptfile
from ptorrent_core.errors import PtError

MAX_BYTES = 2_000_000
MAX_FILES = 1000
_NAME = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,112}\.ptorrent$")


class LibraryError(ValueError):
    """The request is refused; the message is safe to show. ``status`` is the HTTP status to use (400 unless set)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def clean_name(name) -> str:
    if not isinstance(name, str):
        raise LibraryError("a file name is required")
    name = unicodedata.normalize("NFC", name).strip()
    if not _NAME.match(name) or name.startswith(".") or ".." in name:
        raise LibraryError("file name: one name ending in .ptorrent, without / or \\ or control characters, not starting with a dot")
    return name


class Library:
    def __init__(self, directory: str, history_dir: str, engine=None, dir_fn=None):
        self._dir = os.path.abspath(os.path.expanduser(directory))
        self._dir_fn = dir_fn                                   # the .ptorrent folder setting, read every time (Settings can change it while running)
        self.history = os.path.abspath(os.path.expanduser(history_dir))
        self.engine = engine

    @property
    def dir(self) -> str:
        if self._dir_fn:
            try:
                return os.path.abspath(os.path.expanduser(self._dir_fn()))
            except Exception:
                pass
        return self._dir

    def _path(self, name: str) -> str:
        p = os.path.join(self.dir, clean_name(name))
        real_dir, real = os.path.realpath(self.dir), os.path.realpath(p)
        if os.path.dirname(real) != real_dir:
            raise LibraryError("that name resolves outside the library")
        return p

    @staticmethod
    def _summary(doc) -> dict:
        if not isinstance(doc, dict):
            return {"type": "", "title": "", "valid": False, "error": "not a JSON object"}
        try:
            ptfile.parse(json.dumps(doc))
            ok, err = True, ""
        except PtError as e:
            ok, err = False, str(e)[:160]
        sec = doc.get("security") if isinstance(doc.get("security"), dict) else {}
        return {"type": str(doc.get("type", "")), "title": str(doc.get("name", ""))[:200], "valid": ok, "error": err,
                "version": str(doc.get("ptorrent_version", "")), "cybersecurity": sec.get("track") == "cybersecurity",
                "held": (sec.get("disclosure") or {}).get("status") == "in_progress" if isinstance(sec.get("disclosure"), dict) else False}

    def files(self) -> list:
        out = []
        try:
            names = sorted(n for n in os.listdir(self.dir) if n.endswith(".ptorrent") and not n.startswith("."))
        except OSError:
            return out
        for n in names[:MAX_FILES]:
            p = os.path.join(self.dir, n)
            try:
                if not os.path.isfile(p) or os.path.dirname(os.path.realpath(p)) != os.path.realpath(self.dir):
                    continue
                st = os.stat(p)
                with open(p, encoding="utf-8") as f:
                    doc = json.loads(f.read(MAX_BYTES + 1)) if st.st_size <= MAX_BYTES else None
            except (OSError, ValueError):
                doc = None
                st = None
            row = {"name": n, "size": st.st_size if st else 0, "mtime": int(st.st_mtime) if st else 0, **self._summary(doc)}
            if doc is None and not row["error"]:
                row["error"] = "unreadable or too large"
            out.append(row)
        return out

    def jobs(self) -> list:
        """The files behind jobs already in the engine (read-only here)."""
        out = []
        for jid, j in sorted((getattr(self.engine, "_jobs", None) or {}).items()):
            raw = getattr(getattr(j, "pf", None), "raw", None)
            if isinstance(raw, dict):
                out.append({"job": jid, "status": str(getattr(j, "status", "")), **self._summary(raw)})
        return out

    def read(self, name=None, job=None) -> dict:
        if job:
            j = (getattr(self.engine, "_jobs", None) or {}).get(job)
            raw = getattr(getattr(j, "pf", None), "raw", None)
            if not isinstance(raw, dict):
                raise LibraryError("no such job", 404)
            return {"job": job, "doc": raw}
        p = self._path(name)
        try:
            if os.path.getsize(p) > MAX_BYTES:
                raise LibraryError("file too large (2 MB at most)")
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            raise LibraryError("no such file", 404)
        try:
            doc = json.loads(text)
        except ValueError as e:
            raise LibraryError(f"not valid JSON: {e}")
        return {"name": clean_name(name), "doc": doc, **self._summary(doc)}

    def save(self, name, doc, overwrite=False) -> dict:
        name = clean_name(name)
        if not isinstance(doc, dict):
            raise LibraryError("an object (the .ptorrent document) is required")
        try:
            ptfile.parse(json.dumps(doc))                       # the core is the authority: nothing it refuses is written
        except PtError as e:
            raise LibraryError(f"the core refuses this file: {e}")
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise LibraryError("file too large (2 MB at most)")
        p = self._path(name)
        os.makedirs(self.dir, exist_ok=True)
        kept = ""
        if os.path.exists(p):
            if not overwrite:
                raise LibraryError(f"{name} already exists (open it and save to replace it, or choose another name)", 409)
            os.makedirs(self.history, mode=0o700, exist_ok=True)
            stamp = f"{name}.{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
            with open(p, "rb") as src:
                old = src.read()
            for n in range(1000):                               # two saves in one second get .1, .2 ...: an older copy is never overwritten ("x")
                kept = stamp if n == 0 else f"{stamp}.{n}"
                try:
                    with open(os.path.join(self.history, kept), "xb") as dst:
                        dst.write(old)
                    break
                except FileExistsError:
                    continue
            else:
                raise LibraryError("could not keep the previous version", 500)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)                                      # atomic: a crash never leaves half a file
        return {"name": name, "saved": True, "replaced": bool(kept), "previous_version": kept}
