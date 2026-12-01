"""Move Seed: move a job's seed files to another folder and point the job at the new place (Cody 2026-11-30: the first item of the Tools menu).

What it moves: the files the job's .ptorrent names (``bin``, ``txt``, ``output``) that are in the job's folder, and their ``.ptenc`` sealed copies. What it never does: overwrite, or remove
a source before its copy is proved identical. A move runs in the background (a seed can be tens of gigabytes) and reports progress; the page polls ``/api/seed_move``.

  * Same drive: a rename, instant and atomic.
  * Another drive: each file is streamed to ``.<name>.moving.part`` beside its destination, its sha256 is taken while it is read, the part is renamed into place, the copy is read back
    and its sha256 must equal the source's; only then is the source removed.
  * A name that already exists at the destination is accepted only if it is byte-identical (sha256 equal): that makes a failed or interrupted move safe to run again.
  * The job's location (``downloads.json``) changes only when every file is in place. A failure stops at the first problem, leaves what was already verified where it is, says which file
    failed and why, and does not change the location; running the move again carries on.
  * Not while the job is RUNNING or being evaluated. While a move runs, the job is shown as moving, never as "files missing", and the daemon's "data set deleted" check leaves it alone.
"""
import hashlib
import os
import shutil
import threading
import time

from .downloads import DownloadsError, expected_names

CHUNK = 8 << 20
SPARE = 1 << 30                       # keep 1 GiB free on the destination drive


class SeedMoveError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _sha256(path, progress=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
            if progress:
                progress(len(b))
    return h.hexdigest()


class SeedMover:
    def __init__(self, downloads, engine, busy=None):
        self.downloads, self.engine = downloads, engine
        self.busy = busy or (lambda job: False)                    # e.g. an evaluation reading the files
        self.state = {}
        self._lock = threading.Lock()

    # ── what a move would do ──
    @staticmethod
    def _same_device(a, b) -> bool:
        return os.stat(a).st_dev == os.stat(b).st_dev

    def plan(self, job, dest, create=False) -> dict:
        j = (getattr(self.engine, "_jobs", None) or {}).get(job)
        if j is None:
            raise SeedMoveError("no such job", 404)
        if str(getattr(j, "status", "")) in ("RUNNING", "PREFLIGHT") or self.busy(job):
            raise SeedMoveError("the job is running (or being evaluated): pause or abort it first", 409)
        try:
            dest = self.downloads._dir(dest, create)
        except DownloadsError as ex:
            raise SeedMoveError(str(ex), ex.status)
        st = self.downloads._read()
        src = st["jobs"].get(job) or self.downloads.seeds_dir(st)
        if os.path.realpath(src) == os.path.realpath(dest):
            raise SeedMoveError("the files are already in that folder", 409)
        files = []
        for name in expected_names(self.downloads._job_raw(j)):
            for cand in (name, name + ".ptenc"):
                p = os.path.join(src, cand)
                if os.path.isfile(p):
                    files.append({"name": cand, "size": os.path.getsize(p), "done": 0, "state": "waiting"})
        if not files:
            raise SeedMoveError(f"none of this job's files is in {src} (if they are already somewhere else, use Set location…)", 409)
        total = sum(f["size"] for f in files)
        if not self._same_device(src, dest):
            free = shutil.disk_usage(dest).free
            if free < total + SPARE:
                raise SeedMoveError(f"not enough room in {dest}: {total / 1e9:.1f} GB to move, {free / 1e9:.1f} GB free (1 GB is kept spare)", 507)
        return {"job": job, "from": src, "to": dest, "files": files, "bytes_total": total}

    # ── run it ──
    def start(self, job, dest, create=False) -> dict:
        with self._lock:
            if (self.state.get(job) or {}).get("state") == "running":
                raise SeedMoveError("a move for this job is already running", 409)
            p = self.plan(job, dest, create)
            self.state[job] = {**p, "state": "running", "bytes_done": 0, "error": None, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            self.downloads.moving.add(job)
        threading.Thread(target=self._run, args=(job,), name="pt-seed-move", daemon=True).start()
        return self.status(job)

    def status(self, job) -> dict:
        s = self.state.get(job)
        return {"state": "idle", "job": job} if s is None else {**s, "files": [dict(f) for f in s["files"]]}

    def _bump(self, s, f, n):
        f["done"] += n
        s["bytes_done"] += n

    def _move_one(self, s, f):
        src, dst = os.path.join(s["from"], f["name"]), os.path.join(s["to"], f["name"])
        f["state"] = "moving"
        if os.path.exists(dst):                                    # only if it is the same bytes: this is what makes a repeat after a failure safe
            if _sha256(dst) != _sha256(src):
                raise SeedMoveError(f"{f['name']} already exists in the destination and is different; nothing was overwritten", 409)
            self._bump(s, f, f["size"]); os.remove(src); f["state"] = "moved"
            return
        if self._same_device(s["from"], s["to"]):
            os.rename(src, dst)
            self._bump(s, f, f["size"]); f["state"] = "moved"
            return
        part, h = os.path.join(s["to"], f".{f['name']}.moving.part"), hashlib.sha256()
        try:
            with open(src, "rb") as a, open(part, "wb") as b:
                for chunk in iter(lambda: a.read(CHUNK), b""):
                    h.update(chunk); b.write(chunk); self._bump(s, f, len(chunk))
                b.flush(); os.fsync(b.fileno())
            os.replace(part, dst)
            f["state"] = "verifying"
            if _sha256(dst) != h.hexdigest():
                os.remove(dst)                                     # our own copy, proved bad; the source is untouched
                raise SeedMoveError(f"{f['name']}: the copy did not match the original (sha256); the original was kept", 500)
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        os.remove(src)                                             # only now: the copy was read back and equals the source
        f["state"] = "moved"

    def _run(self, job):
        s = self.state[job]
        try:
            for f in s["files"]:
                self._move_one(s, f)
            self.downloads.set_location(job, s["to"])               # every file is in place: the job now points at the new folder
            s["state"] = "done"
            self.engine._emit("SEED_MOVED", {"job_id": job, "from": s["from"], "to": s["to"], "files": [f["name"] for f in s["files"]], "bytes": s["bytes_total"]}, job)
        except Exception as ex:                                    # nothing is hidden: the first problem is kept, with which file
            s["state"] = "error"
            s["error"] = f"{ex}" if isinstance(ex, SeedMoveError) else f"{type(ex).__name__}: {ex}"
            for f in s["files"]:
                if f["state"] in ("moving", "verifying"):
                    f["state"] = "failed"
        finally:
            self.downloads.moving.discard(job)
