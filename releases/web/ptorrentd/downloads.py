"""Where each job's files live (Cody 2026-11-29: "like Transmission": it remembers where, and the entry turns red when the files are moved).

The web layer keeps this; the core is untouched. Two folders (Cody 2026-11-29): the **.ptorrent folder** (default ``~/Downloads/PTorrent``) and the **seeds
folder** (default ``<.ptorrent folder>/seeds``), where the files a .ptorrent names live. State is one small JSON file, ``<engine>/profile/downloads.json``:
``{"default": "<.ptorrent dir>", "seeds": "<seeds dir>", "jobs": {"<job id>": "<seeds dir for this job>"}, "files": {"<job id>": "<name>.ptorrent"}}``.
A job without its own entry uses the seeds folder; ``files`` remembers which .ptorrent a job came from. Install programs will set both folders later.

A job EXPECTS the files its .ptorrent names: ``bin``, ``txt`` and ``output``. Each must be one plain file name (no directory part), so a document cannot
make this module look anywhere but inside the job's location. A job that names none (a crawl) has state ``none``: nothing to check.

State per job: ``ok`` (everything expected is there), ``missing`` (something expected is not), ``none``. ``seen`` tells whether ANY expected file is there:
a job whose files are all absent and that has not finished is "not downloaded yet" (not an error); files that were there and are gone, or a finished job whose
files are gone, are an error. The page paints those red.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import unicodedata

EXPECT_KEYS = ("bin", "txt", "output")
_SEG = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,200}$")


class DownloadsError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def expected_names(raw) -> list:
    """The plain file names a .ptorrent document expects on disk."""
    out = []
    if isinstance(raw, dict):
        for k in EXPECT_KEYS:
            v = raw.get(k)
            if isinstance(v, str):
                v = unicodedata.normalize("NFC", v).strip()
                if v and v not in (".", "..") and not v.startswith("..") and _SEG.match(v) and v not in out:
                    out.append(v)
    return out


def _sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def folder_name(title) -> str:
    """The .ptorrent's title as one folder name: UTF-8 kept; separators and control characters replaced; at most 200 bytes (never splitting a character)."""
    t = unicodedata.normalize("NFC", str(title or ""))
    t = re.sub(r"[/\\\x00-\x1f\x7f]+", "-", t).strip(" .")
    return t.encode("utf-8")[:200].decode("utf-8", "ignore").rstrip(" .") or "untitled"


class Downloads:
    def __init__(self, engine_dir: str, engine, default_dir: str = "~/Downloads/PTorrent", library_dir: str = ""):
        self.path = os.path.join(os.path.expanduser(engine_dir), "profile", "downloads.json")
        self.engine = engine
        self.fallback = os.path.abspath(os.path.expanduser(default_dir or "~/Downloads/PTorrent"))
        self.library_dir = library_dir
        self.moving = set()                                      # jobs whose seed files are being moved right now (seedmove.py): never reported as missing, never requeued

    # ── the stored state ──
    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        jobs = d.get("jobs") if isinstance(d.get("jobs"), dict) else {}
        files = d.get("files") if isinstance(d.get("files"), dict) else {}
        return {"default": d.get("default") if isinstance(d.get("default"), str) else "",
                "seeds": d.get("seeds") if isinstance(d.get("seeds"), str) else "",
                "jobs": {str(k): v for k, v in jobs.items() if isinstance(v, str)},
                "files": {str(k): v for k, v in files.items() if isinstance(v, str)},
                "ignored": {str(k): True for k, v in d.get("ignored").items() if v is True} if isinstance(d.get("ignored"), dict) else {},
                "had": {str(k): True for k, v in d.get("had").items() if v is True} if isinstance(d.get("had"), dict) else {},
                "published": {str(k): v for k, v in d["published"].items() if isinstance(v, dict) and isinstance(v.get("name"), str) and _SEG.match(v["name"]) and v["name"] not in (".", "..")} if isinstance(d.get("published"), dict) else {}}

    def _write(self, d: dict):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def default_dir(self) -> str:
        """The .ptorrent folder."""
        return self._read()["default"] or self.fallback

    def seeds_dir(self, st=None) -> str:
        """The folder the files a .ptorrent names live in (unless a job has its own)."""
        st = st or self._read()
        return st["seeds"] or os.path.join(st["default"] or self.fallback, "seeds")

    @staticmethod
    def _dir(path, create=False) -> str:
        if not isinstance(path, str) or not path.strip() or "\x00" in path:
            raise DownloadsError("a folder is required")
        p = os.path.abspath(os.path.expanduser(path.strip()))
        if not os.path.isdir(p):
            if not create:
                raise DownloadsError(f"{p} is not a folder (tick 'create it' to make it)", 404)
            try:
                os.makedirs(p, mode=0o755, exist_ok=True)
            except OSError as e:
                raise DownloadsError(f"cannot create {p}: {e.strerror}")
        return p

    def set_default(self, path, create=False) -> dict:
        d = self._read()
        d["default"] = self._dir(path, create)
        self._write(d)
        return self.status()

    def set_seeds(self, path, create=False) -> dict:
        d = self._read()
        d["seeds"] = self._dir(path, create)
        self._write(d)
        return self.status()

    def set_location(self, job, path, create=False) -> dict:
        if job not in (getattr(self.engine, "_jobs", None) or {}):
            raise DownloadsError("no such job", 404)
        d = self._read()
        d["jobs"][job] = self._dir(path, create)
        self._write(d)
        return self.status()

    # ── the finished file, put where the page says it is saved (Cody 2026-12-05: "not one thing that those jobs show is downloaded...exists") ──
    def publish(self) -> list:
        """Put each finished job's artifact in a folder named after the .ptorrent title, as a torrent does (Cody 2026-12-05), inside the job's location, which then IS that folder.
        Once per artifact (a file the owner later removes is not put back); nothing is overwritten (a different file of that name gets the new one named ``…-<hash8>``); the store
        keeps its own copy.  A file published before folders existed is moved into its folder.  Returns the paths written or moved."""
        store, jobs = getattr(self.engine, "artifacts", None), getattr(self.engine, "_jobs", None) or {}
        if store is None:
            return []
        st, wrote, dirty = self._read(), [], False
        for jid, j in sorted(jobs.items()):
            if jid in self.moving or str(getattr(j, "status", "")) not in ("DONE", "SEEDING"):
                continue
            h = (getattr(j, "progress", None) or {}).get("artifact")
            had = st["published"].get(jid) or {}
            if not h or (had.get("hash") == h and had.get("folder")):
                continue
            art = store.get(h)
            if art is None:
                continue
            folder = folder_name(getattr(getattr(j, "pf", None), "name", "") or jid)
            base = st["jobs"].get(jid) or self.seeds_dir(st)
            dest = base if os.path.basename(base.rstrip("/")) == folder else os.path.join(base, folder)
            src = store._path(art.job_id, h, os.path.splitext(art.file_name)[1] or ".bin")
            name = os.path.basename(art.file_name)
            if not (_SEG.match(name) and name not in (".", "..")):
                continue
            try:
                os.makedirs(dest, exist_ok=True)
                if had.get("hash") == h:                       # published flat by the first version: move it, do not copy it again
                    old, new = os.path.join(base, had["name"]), os.path.join(dest, had["name"])
                    if os.path.isfile(old) and not os.path.exists(new):
                        os.replace(old, new)
                        wrote.append(new)
                    name = had["name"]
                else:
                    if not os.path.isfile(src):
                        continue
                    dst = os.path.join(dest, name)
                    if os.path.exists(dst) and not (os.path.getsize(dst) == os.path.getsize(src) and _sha(dst) == h):
                        stem, ext = os.path.splitext(name)
                        name = f"{stem}-{h[:8]}{ext}"
                        dst = os.path.join(dest, name)
                    if not os.path.exists(dst):
                        shutil.copyfile(src, dst + ".part")
                        os.replace(dst + ".part", dst)
                        wrote.append(dst)
            except OSError:
                continue                                       # tried again on the next pass
            st["published"][jid] = {"hash": h, "name": name, "folder": folder}
            st["jobs"][jid] = dest
            dirty = True
        if dirty:
            self._write(st)
        return wrote

    # ── what is on disk ──
    def _job_raw(self, j):
        raw = getattr(getattr(j, "pf", None), "raw", None)
        return raw if isinstance(raw, dict) else {}

    def names_for(self, jid, j, st=None) -> list:
        """The files this job has on disk: its published artifact when there is one (that IS what it downloaded; a .bin the document names is built later), else the document's names."""
        pub = (st or self._read())["published"].get(jid)
        return [pub["name"]] if pub else expected_names(self._job_raw(j))

    def on_disk(self, j, loc, st) -> list:
        """What this job has ALREADY put on this machine, looked for afresh on every call (Cody 2026-12-06: queued jobs whose data is here should say so).  Looked for, in the job's
        folder and in the seeds folder: the product the document names (``bin``, ``output``) and a folder named after the title that holds files (where finished jobs are published).
        The ``txt`` of a corpus is its list of addresses, not downloaded data, so it does not count.  Returns [{path, size, files, kind}]: kind "result" for a ``.peval`` (an evaluation's output, a few kilobytes: NOT the data set it was computed from), else "data".
        FAILED 2026-12-06: the first version called a 1 kB .peval beside a telescope job its data."""
        raw = self._job_raw(j)
        title = folder_name(getattr(getattr(j, "pf", None), "name", "") or "")
        products = expected_names({k: raw.get(k) for k in ("bin", "output")})
        found, seen = [], set()
        for base in (loc, self.seeds_dir(st)):
            for p in [os.path.join(base, n) for n in products] + [os.path.join(base, title)]:
                if p in seen:
                    continue
                seen.add(p)
                try:
                    if os.path.isfile(p) and os.path.getsize(p):
                        found.append({"path": p, "size": os.path.getsize(p), "files": 1, "kind": "result" if p.endswith(".peval") else "data"})
                    elif os.path.isdir(p) and os.path.basename(p) == title:
                        sizes = [e.stat().st_size for e in os.scandir(p) if e.is_file() and e.stat().st_size and not e.name.endswith(".part")]
                        if sizes:
                            found.append({"path": p, "size": sum(sizes), "files": len(sizes), "kind": "data"})
                except OSError:
                    continue
        return found

    def _one(self, jid, j, st) -> dict:
        loc = st["jobs"].get(jid) or self.seeds_dir(st)
        files = []
        for name in self.names_for(jid, j, st):
            p = os.path.join(loc, name)
            try:
                present = os.path.isfile(p)
                size = os.path.getsize(p) if present else 0
            except OSError:
                present, size = False, 0
            enc = not present and os.path.isfile(p + ".ptenc")       # sealed by seedcrypt: not missing, just locked
            files.append({"name": name, "present": present, "size": size, "encrypted": enc})
        if not files:
            state = "none"
        elif all(f["present"] for f in files):
            state = "ok"
        elif all(f["present"] or f["encrypted"] for f in files):
            state = "locked"
        else:
            state = "missing"
        seen = any(f["present"] or f["encrypted"] for f in files)
        done = str(getattr(j, "status", "")) in ("DONE", "SEEDING")
        moving = jid in self.moving
        has_artifact = bool((getattr(j, "progress", None) or {}).get("artifact"))
        # A crawl's output is the ARTIFACT in the store, not the .bin/.txt its document names (those are built from it later): a finished job that holds an artifact and whose named files were
        # never in the folder is not "missing" anything (Prime Directive III part 4 turned red for monad_war.bin, which nothing had ever put there; 2026-12-02).
        problem = state == "missing" and (seen or bool(st["had"].get(jid)) or (done and not has_artifact)) and not moving
        return {"location": loc, "own": jid in st["jobs"], "ptorrent_file": st["files"].get(jid, ""), "state": state, "seen": seen,
                "complete": state == "ok", "on_disk": self.on_disk(j, loc, st), "problem": problem, "moving": moving, "ignored": problem and jid in st["ignored"], "files": files}

    def reconcile(self) -> list:
        """A finished job whose data set has been DELETED goes back to QUEUED (the engine's ``start`` ignores a DONE job, so "fetch again" did nothing).
        "Deleted" is exact: the job has been seen with ALL its files present (``had``), is DONE, is not ignored by the owner, and a file is now gone (an encrypted ``.ptenc`` is not gone).
        A job whose files were never seen in its folder (a corpus whose output lives in the artifact store, say) is left alone. Run every 30 s by the daemon; returns the job ids requeued."""
        st, requeued, dirty = self._read(), [], False
        for jid, j in sorted((getattr(self.engine, "_jobs", None) or {}).items()):
            if jid in self.moving:
                continue                                       # its files are in transit: not deleted
            d = self._one(jid, j, st)
            if d["complete"] and not st["had"].get(jid):
                st["had"][jid] = True; dirty = True
            elif st["had"].get(jid) and d["state"] == "missing" and str(getattr(j, "status", "")) in ("DONE", "SEEDING") and jid not in st["ignored"]:
                try:
                    self.engine.requeue(jid, "its data set was deleted from " + d["location"])
                except Exception:
                    continue
                st["had"].pop(jid, None); dirty = True; requeued.append(jid)
        if dirty:
            self._write(st)
        return requeued

    def status(self) -> dict:
        st = self._read()
        jobs = {jid: self._one(jid, j, st) for jid, j in sorted((getattr(self.engine, "_jobs", None) or {}).items())}
        return {"default": st["default"] or self.fallback, "default_is_set": bool(st["default"]),
                "seeds": self.seeds_dir(st), "seeds_is_set": bool(st["seeds"]), "jobs": jobs}

    # ── a missing seed: ignore it for now, or take the job out of the queue (Cody 2026-11-29) ──
    def ignore(self, job) -> dict:
        """Leave a job whose files are missing red and stop asking about it."""
        if job not in (getattr(self.engine, "_jobs", None) or {}):
            raise DownloadsError("no such job", 404)
        st = self._read()
        st["ignored"][job] = True
        self._write(st)
        return self.status()

    def remove_job(self, job) -> dict:
        """Take a job out of the queue (a running job is refused: abort it first). Its seed, if the engine holds one, stops being seeded. JOB_REMOVED stays in the
        event log. No seed file is touched; nothing is deleted from disk."""
        jobs = getattr(self.engine, "_jobs", None) or {}
        j = jobs.get(job)
        if j is None:
            raise DownloadsError("no such job", 404)
        if str(getattr(j, "status", "")) == "RUNNING":
            raise DownloadsError("the job is running: abort it first", 409)
        prog = getattr(j, "progress", None)
        art = prog.get("artifact") if isinstance(prog, dict) else None
        if art:
            try:
                self.engine.unseed(art)
            except Exception:
                pass                                           # not seeding is fine
        name = getattr(getattr(j, "pf", None), "name", "")
        self.engine.db.execute("DELETE FROM items WHERE job_id=?", (job,))
        self.engine.db.execute("DELETE FROM jobs WHERE id=?", (job,))
        with self.engine._lock:
            jobs.pop(job, None)
        st = self._read()
        for k in ("jobs", "files", "ignored"):
            st[k].pop(job, None)
        self._write(st)
        self.engine._emit("JOB_REMOVED", {"job_id": job, "name": name, "reason": "removed from the queue by the user (seed files missing or not wanted)"}, job)
        return self.status()

    # ── adopt: the files in the download folder become jobs (not started) ──
    def adopt(self, folder=None) -> dict:
        """Add every valid ``*.ptorrent`` in the folder that is not yet a job (matched by name); remember which file each job came from (its seeds are looked for in the seeds folder).
        Nothing is started and nothing is fetched."""
        from ptorrent_core import ptfile
        from ptorrent_core.errors import PtError
        folder = self._dir(folder) if folder else self.default_dir()
        have = {}
        for jid, j in (getattr(self.engine, "_jobs", None) or {}).items():
            have.setdefault(getattr(getattr(j, "pf", None), "name", None), jid)
        added, linked, refused = [], [], []
        st = self._read()
        try:
            names = sorted(n for n in os.listdir(folder) if n.endswith(".ptorrent") and not n.startswith("."))[:1000]
        except OSError as e:
            raise DownloadsError(f"cannot read {folder}: {e.strerror}")
        for n in names:
            p = os.path.join(folder, n)
            try:
                if os.path.islink(p) or os.path.getsize(p) > 2_000_000:
                    raise ValueError("a link or larger than 2 MB")
                with open(p, encoding="utf-8") as f:
                    raw = json.load(f)
                pf = ptfile.parse(json.dumps(raw))
            except (OSError, ValueError, PtError) as e:
                refused.append({"file": n, "why": str(e)[:200]})
                continue
            jid = have.get(pf.name)
            if jid:
                st["files"][jid] = n
                linked.append({"file": n, "job": jid})
                continue
            try:
                r = self.engine.add(raw, start=False)
            except PtError as e:
                refused.append({"file": n, "why": str(e)[:200]})
                continue
            st["files"][r["job_id"]] = n
            have[pf.name] = r["job_id"]
            added.append({"file": n, "job": r["job_id"]})
        self._write(st)
        return {"folder": folder, "added": added, "linked": linked, "refused": refused}


# ── evaluation modules (the two evaluator engines) from the web layer ──
class EvalError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Evaluation:
    """Runs the core's evaluator engines for a job on the user's behalf. The local engine runs over the job's seed files in its folder (all must be there) and marks the data USED
    (the files are kept). The in situ engine fetches the job's crawl seeds piece by piece and discards each. Both run in the background; the page watches ``status`` and the events."""

    def __init__(self, engine, downloads):
        self.engine = engine
        self.dl = downloads
        self._running = {}
        self._autotried = set()
        self._lock = __import__("threading").Lock()

    def _job(self, job):
        j = (getattr(self.engine, "_jobs", None) or {}).get(job)
        if j is None:
            raise EvalError("no such job", 404)
        return j

    def status(self, job) -> dict:
        from ptorrent_core import modules as _m
        from ptorrent_core.errors import PtError
        j = self._job(job)
        try:
            mods = _m.parse_modules(j.pf.evaluation)
        except PtError:
            mods = []
        d = self.dl.status()["jobs"].get(job, {})
        seeds = j.pf.crawl_seeds() if hasattr(j.pf, "crawl_seeds") else []
        return {"job": job, "auto": bool((j.pf.evaluation or {}).get("auto") is True), "declared": [{"name": m.name, "language": m.language, "mode": m.mode, "sha256": m.sha256} for m in mods],
                "data_state": (self.engine.datastate.get(job) or {}).get("state"), "detail": (self.engine.datastate.get(job) or {}).get("detail", ""),
                "files_complete": bool(d.get("complete")), "has_seeds": bool(seeds), "running": self._running.get(job, ""),
                "can_local": bool(mods) and bool(d.get("complete")), "can_in_situ": bool(mods) and bool(seeds),
                "runs": self.engine.module_runs(job)[-100:]}

    def autorun_once(self) -> list:
        """The AUTOMATIC trigger: every job whose .ptorrent says ``evaluation.auto: true`` and whose data has all arrived (every file it names is in its folder) and has not been
        evaluated yet (no data state, or DOWNLOADED) is started on the local engine, once. A job that was evaluated (USED) or failed is left alone: a failure is never retried on its own.
        The manual trigger (the button) works for every job, whatever ``auto`` says."""
        started = []
        for jid in list((getattr(self.engine, "_jobs", None) or {}).keys()):
            if jid in self._autotried:
                continue
            try:
                st = self.status(jid)
                if st["auto"] and st["can_local"] and not st["running"] and st["data_state"] in (None, "DOWNLOADED"):
                    self._autotried.add(jid)
                    self.start(jid, "local")
                    self.engine._emit("EVALUATE_AUTO", {"job_id": jid}, jid)
                    started.append(jid)
            except (EvalError, Exception):
                continue
        return started

    def start(self, job, which) -> dict:
        st = self.status(job)
        if which not in ("local", "in_situ"):
            raise EvalError("which is 'local' or 'in_situ'")
        if not st["declared"]:
            raise EvalError("this job declares no evaluation modules", 409)
        if which == "local" and not st["can_local"]:
            raise EvalError("the data is not all here: every file the .ptorrent names must be in its folder first", 409)
        if which == "in_situ" and not st["can_in_situ"]:
            raise EvalError("this job has no crawl seeds to evaluate in situ", 409)
        with self._lock:
            if self._running.get(job):
                raise EvalError(f"already running ({self._running[job]})", 409)
            self._running[job] = which
        if which == "local":
            d = self.dl.status()["jobs"][job]
            inputs = {f["name"]: os.path.join(d["location"], f["name"]) for f in d["files"] if f["present"]}

            def work():
                return self.engine.evaluate_local(job, inputs)
        else:
            def work():
                return self.engine.evaluate_in_situ(job)

        def run():
            try:
                work()
            except Exception as e:                                          # recorded as an event; the failure stays visible
                try:
                    self.engine._emit("MODULE_ERROR", {"job_id": job, "engine": which, "error": str(e)[:300]}, job)
                except Exception:
                    pass
            finally:
                with self._lock:
                    self._running.pop(job, None)
        self.engine._pool.submit(run)
        return self.status(job)
