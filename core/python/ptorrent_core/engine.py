"""Engine — the façade every skin binds to (in-process or over JSON-RPC).

Design decisions locked in this session:
  * co-equal Python API + JSON schema (schema/v1.json)
  * the core owns worker threads + the per-host crawl scheduler; skins poll
    snapshot() / events(since_seq)
  * in-process execution for all jobs; a subprocess-sandbox shim is triggered
    only by security.level >= 3, a chain FLAG, or an explicit "sandbox": true
  * durable, replayable events (sqlite); the custody chain is the evidentiary
    substrate and every custody tx also lands as an event
"""
from __future__ import annotations

from .net import iri_to_uri as _iri_to_uri
from .net import load_host_rates
from .tap import TapAdapter as _TapAdapter, TapCheckpoint as _TapCheckpoint
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import chain as _chain
from . import textcheck as _textcheck
from .net import NetError
from . import custody as _custody
from . import labels as _labels
from . import phonebook as _pb
from . import preflight as _preflight
from . import disclosure as _disclosure
from . import ptfile as _ptfile
from . import wizard as _wizard
from . import modules as _modules
from . import jurisdiction as _jur
from . import countries as _countries
from .datastate import DataState
from ._util import now_iso, sha256_bytes, sha256_canonical, sha256_text, slugify
from .access import AccessManager
from .artifacts import BinaryArtifactStore
from .crawl import Crawler, ItemState
from .db import DB
from .errors import PtErr, PtError
from .evaluate import Evaluator
from .identity import IdentityManager
from .votes import Votes


@dataclass
class Roots:
    base: str
    data_root: str = ""
    tmp_root: str = ""
    inbox_root: str = ""
    chain_path: str = ""
    db_path: str = ""
    token_path: str = ""

    def resolved(self) -> "Roots":
        b = os.path.abspath(self.base)
        return Roots(
            base=b,
            data_root=self.data_root or os.path.join(b, "artifacts"),
            tmp_root=self.tmp_root or os.path.join(b, "tmp"),
            inbox_root=self.inbox_root or os.path.join(b, "inbox"),
            chain_path=self.chain_path or os.path.join(b, "custody_chain.json"),
            db_path=self.db_path or os.path.join(b, "ptorrent.db"),
            token_path=self.token_path or os.path.join(b, "identity.json"),
        )


@dataclass
class _Job:
    id: str
    pf: object
    status: str = "QUEUED"
    progress: dict = field(default_factory=dict)
    error: str = ""
    trusted: bool = True
    cancel: threading.Event = field(default_factory=threading.Event)
    pause: threading.Event = field(default_factory=threading.Event)
    future: object = None


class Engine:
    def __init__(self, base_dir: str, *, roots: Roots | None = None,
                 max_workers: int = 4, difficulty: int = 2):
        self.roots = (roots or Roots(base=base_dir)).resolved()
        for d in (self.roots.base, self.roots.data_root, self.roots.tmp_root,
                  self.roots.inbox_root):
            os.makedirs(d, exist_ok=True)

        self.db = DB(self.roots.db_path)
        from .wikimedia_login import WikimediaLogin
        self.wikimedia = WikimediaLogin(self.roots.base)       # Settings ▸ Wikimedia login; off by default; read by every crawl
        self.custody = _chain.CustodyChain(self.roots.chain_path, difficulty=difficulty)
        self.artifacts = BinaryArtifactStore(self.roots.data_root, self.db, self.custody)
        self.identity = IdentityManager(self.roots.token_path, self.db)
        self.phonebook = _pb.Phonebook(self.db, self.custody)
        self.votes = Votes(self.db, self.custody, self.artifacts)
        self.access = AccessManager(self.db, self.custody, self.identity, _labels)
        self.datastate = DataState(self.db)
        self.jurisdiction = _jur.JurisdictionRules(self.roots.base)

        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="pt-job")
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.Lock()
        self.auto_seed = False                             # Settings ▸ "seed finished jobs automatically"; the web layer sets it from the settings file (default: manual)
        self._restore_jobs()

    # ══ events ═════════════════════════════════════════════════════════════
    def _emit(self, kind: str, payload: dict, job_id: str | None = None) -> int:
        return self.db.append_event(kind, payload, job_id)

    def events(self, since_seq: int = 0, limit: int = 500) -> list[dict]:
        return self.db.events_since(since_seq, limit)

    # ══ snapshot ═══════════════════════════════════════════════════════════
    def snapshot(self) -> dict:
        with self._lock:
            jobs = [self._job_view(j) for j in self._jobs.values()]
        return {
            "jobs": jobs,
            "phonebook": self.phonebook.stats(),
            "chain": {"tip_hash": self.custody.tip(), "height": self.custody.height,
                      "valid": self.custody.valid_chain()},
            "identity": self.identity.current().to_dict(),
            "events_seq": self.db.latest_seq(),
        }

    def _job_view(self, j: _Job) -> dict:
        pf = j.pf
        return {
            "id": j.id, "type": pf.type.value, "name": pf.name, "color": pf.color,
            "status": j.status, "progress": j.progress, "error": j.error,
            "security": pf.to_snapshot_security(),
        }

    def job(self, job_id: str) -> dict:
        j = self._jobs.get(job_id)
        if not j:
            raise PtError(PtErr.E_NOTFOUND, f"no job {job_id!r}")
        return self._job_view(j)

    def items(self, job_id: str, offset: int = 0, limit: int = 500) -> list[dict]:
        rows = self.db.query(
            "SELECT idx,tag,url,status,resolved_via,robots_state,detail FROM items "
            "WHERE job_id=? ORDER BY idx LIMIT ? OFFSET ?", (job_id, limit, offset))
        return [dict(r) for r in rows]

    def artifact(self, file_hash: str) -> dict:
        a = self.artifacts.get(file_hash)
        if not a:
            raise PtError(PtErr.E_NOTFOUND, "no such artifact")
        d = a.to_dict()
        d["votes"] = self.votes.tally(file_hash, self.identity.current().is_verified)
        d["seeders"] = self.custody.seeders(file_hash)
        d["disclosure"] = self._disclosure_view(file_hash)
        return d

    # ── responsible-disclosure hold (design: wiki/Cybersecurity-Seeds.md). The FILE labels; THIS engine holds and releases. ──
    _fetch_json = None                                    # tests inject a fake network; None = the real lookups

    def _disclosure_label(self, file_hash: str) -> dict:
        a = self.artifacts.get(file_hash)
        j = self._jobs.get(a.job_id) if a and a.job_id else None
        d = ((j.pf.security or {}).get("disclosure") if j else None) or {}
        return dict(d) if isinstance(d, dict) else {}

    def _job_security(self, file_hash: str) -> dict:
        a = self.artifacts.get(file_hash)
        j = self._jobs.get(a.job_id) if a and a.job_id else None
        return dict(j.pf.security or {}) if j else {}

    def _disclosure_release(self, file_hash: str) -> dict | None:
        r = self.db.query_one("SELECT doc FROM disclosure_releases WHERE file_hash=?", (file_hash,))
        return json.loads(r["doc"]) if r else None

    def _disclosure_held(self, file_hash: str) -> bool:
        return self._disclosure_label(file_hash).get("status") == "in_progress" and self._disclosure_release(file_hash) is None

    def _disclosure_view(self, file_hash: str) -> dict:
        lab, rel = self._disclosure_label(file_hash), self._disclosure_release(file_hash)
        return {"status": lab.get("status", ""), "cve_id": lab.get("cve_id", ""), "held": self._disclosure_held(file_hash),
                "released_at": (rel or {}).get("checked_at", ""), "match": (rel or {}).get("match", ""), "outcome": (rel or {}).get("outcome", "")}

    def disclosure_attest(self, file_hash: str, cve_id: str = "", outcome: str = "assigned", note: str = "") -> dict:
        """Release a held seed on the researcher's attestation: the CNA ASSIGNED ``cve_id`` (the request being followed is to wait for assignment, not publication),
        or the request was REJECTED or REFUSED (``outcome="rejected"``: nothing is pending, the id is optional and ``note`` may hold a reference). Nothing is verified,
        and the record says so (``match: attested``); a later successful ``disclosure_check`` replaces it with a verified one, and an attestation never replaces a
        verified release."""
        if not self.artifacts.get(file_hash):
            raise PtError(PtErr.E_NOTFOUND, "no such artifact")
        lab = self._disclosure_label(file_hash)
        if lab.get("status") != "in_progress":
            return {"held": False, "released": False, "reason": "this seed does not declare a responsible disclosure in progress"}
        rel = self._disclosure_release(file_hash)
        if rel and rel.get("match") in _disclosure.VERIFIED_MATCHES:
            return {**rel, "held": False, "reason": "Already released by a verified check; no attestation needed."}
        res = _disclosure.attest(cve_id, lab.get("cve_id", ""), outcome, note)
        res["attested_by"] = self.identity.peer_id()
        self.db.execute("INSERT INTO disclosure_releases(file_hash,cve_id,doc,released_at) VALUES(?,?,?,?) "
                        "ON CONFLICT(file_hash) DO UPDATE SET cve_id=excluded.cve_id, doc=excluded.doc, released_at=excluded.released_at",
                        (file_hash, res["cve_id"], json.dumps(res, ensure_ascii=False), res["checked_at"]))
        self._emit("DISCLOSURE_RELEASED", {"file_hash": file_hash, "cve_id": res["cve_id"], "match": "attested", "outcome": res["outcome"]})
        res["held"] = False
        return res

    def disclosure_check(self, file_hash: str, name: str = "") -> dict:
        """Check the CVE for a seed that is held for responsible disclosure; on success the engine releases it (the hold lifts for seed()).

        ``name`` is the researcher's name as the CVE record may credit it (the web page passes the profile name); the ORCID iD comes from this
        engine's identity. Released only when the record is PUBLISHED and the researcher matches by ORCID works or by name (see disclosure.py)."""
        if not self.artifacts.get(file_hash):
            raise PtError(PtErr.E_NOTFOUND, "no such artifact")
        lab = self._disclosure_label(file_hash)
        if lab.get("status") != "in_progress":
            return {"held": False, "released": False, "reason": "this seed does not declare a responsible disclosure in progress"}
        cve = lab.get("cve_id", "") or (self._disclosure_release(file_hash) or {}).get("cve_id", "")      # the file may predate the assignment: use the attested id
        if not cve:
            raise PtError(PtErr.E_INVAL, "responsible disclosure is in progress but no CVE id is known yet: enter the assigned id (disclosure_attest) or add it to the file")
        ident = self.identity.current()
        country = ((self._job_security(file_hash).get("jurisdiction") or {}).get("researcher_country", ""))
        res = _disclosure.check(cve, name or ident.name, ident.orcid, fetch=self._fetch_json, country=country)
        if res["released"]:
            self.db.execute("INSERT INTO disclosure_releases(file_hash,cve_id,doc,released_at) VALUES(?,?,?,?) "
                            "ON CONFLICT(file_hash) DO UPDATE SET cve_id=excluded.cve_id, doc=excluded.doc, released_at=excluded.released_at",
                            (file_hash, cve, json.dumps(res, ensure_ascii=False), res["checked_at"]))
            self._emit("DISCLOSURE_RELEASED", {"file_hash": file_hash, "cve_id": cve, "match": res["match"]})
        res["held"] = self._disclosure_held(file_hash)
        return res

    # ══ add / lifecycle ════════════════════════════════════════════════════
    def preflight(self, ptorrent) -> dict:
        pf = self._as_pf(ptorrent)
        return _preflight.check(pf, self.roots.data_root).to_dict()

    def ptorrent_build(self, answers: dict) -> dict:
        return _wizard.build(answers)

    def wizard_questionnaire(self) -> dict:
        return _wizard.questionnaire()

    def add(self, ptorrent, *, start: bool = False, sandbox: bool | None = None,
            trusted: bool | None = None, added_by: str | None = None) -> dict:
        pf = self._as_pf(ptorrent)
        # quarantine / intake
        pre = _preflight.check(pf, self.roots.data_root)
        actor = added_by or self.identity.peer_id()
        pb_res = self.phonebook.intake(pf, actor)

        if not pre.passed and any(f.fatal_embargo for f in pre.failures):
            self._emit("QUARANTINE", {"name": pf.name, "reason": "embargo",
                                      "detail": pre.summary()})
            raise PtError(PtErr.E_EMBARGO, pre.summary())

        jid = "j" + sha256_text(f"{pf.name}:{time.time()}")[:10]
        trusted = self._infer_trusted(ptorrent) if trusted is None else trusted
        j = _Job(id=jid, pf=pf, trusted=trusted)
        with self._lock:
            self._jobs[jid] = j
        self._persist_job(j)
        self._emit("JOB_ADDED", {"job_id": jid, "type": pf.type.value, "name": pf.name,
                                 "phonebook_key": pb_res["key"],
                                 "quarantine": pb_res["quarantine"],
                                 "preflight_passed": pre.passed}, jid)
        if not pre.passed:
            j.status = "BLOCKED"
            j.error = pre.summary()
            self._persist_job(j)
        elif start:
            self.start(jid)
        return {"job_id": jid, "phonebook_key": pb_res["key"],
                "quarantine": pb_res["quarantine"],
                "preflight": pre.to_dict()}

    def start(self, job_id: str) -> dict:
        j = self._require_job(job_id)
        if j.status in ("RUNNING", "DONE", "SEEDING"):
            return self._job_view(j)
        j.cancel.clear()
        j.pause.clear()
        j.status = "RUNNING"
        j.error = ""                                       # a new attempt starts clean; the old failure stays in the event log (JOB_ERROR), not on the job
        self._persist_job(j)
        j.future = self._pool.submit(self._run_job, j)
        return self._job_view(j)

    def pause(self, job_id: str) -> dict:
        j = self._require_job(job_id)
        j.pause.set()
        if j.status == "RUNNING":
            j.status = "PAUSED"
            self._persist_job(j)
        self._emit("JOB_PAUSED", {"job_id": job_id}, job_id)
        return self._job_view(j)

    def resume(self, job_id: str) -> dict:
        """Resume a paused job. A job paused in this process still has its worker thread, which only has to be released. A job that came back PAUSED after a daemon restart has NO worker:
        before 2026-11-30 resume just changed its label to RUNNING and nothing ran (the page said "running" and nothing downloaded). Now a worker is started when there is none; a crawl
        carries on from its spool."""
        j = self._require_job(job_id)
        j.pause.clear()
        if j.status == "PAUSED":
            j.status = "RUNNING"
            j.error = ""                                   # a resumed job is a new attempt: a failure from before the pause is in the event log, not on the job (2026-12-02)
            self._persist_job(j)
            if j.future is None or j.future.done():
                j.cancel.clear()
                j.future = self._pool.submit(self._run_job, j)
        self._emit("JOB_RESUMED", {"job_id": job_id}, job_id)
        return self._job_view(j)

    def abort(self, job_id: str) -> dict:
        j = self._require_job(job_id)
        j.cancel.set()
        j.pause.clear()
        j.status = "ERROR" if j.status == "RUNNING" else j.status
        j.error = j.error or "aborted"
        self._persist_job(j)
        self._emit("JOB_ABORTED", {"job_id": job_id}, job_id)
        return self._job_view(j)

    def requeue(self, job_id: str, reason: str = "") -> dict:
        """Put a job back to QUEUED so it can be fetched again: used when its data set has been deleted but the job still says DONE (``start`` on a DONE job is a no-op by design).
        Refuses a RUNNING job (abort it first). The job's items and progress are cleared; the custody chain and the event log keep the whole history (a JOB_REQUEUED event says what it was
        and why); a previously retained artifact stays in the store, it is not deleted."""
        j = self._require_job(job_id)
        if j.status == "RUNNING":
            raise PtError(PtErr.E_INVAL, "the job is running: abort it before requeuing")
        was, art = j.status, (j.progress or {}).get("artifact")
        if was == "SEEDING" and art:
            self.unseed(art)                               # fetching again stops sharing the old artifact first: an UNSEED goes on the chain
        j.cancel.clear()
        j.pause.clear()
        j.future = None
        j.status, j.error, j.progress = "QUEUED", "", {}
        self.db.execute("DELETE FROM items WHERE job_id=?", (job_id,))
        self._drop_spool(job_id)                           # "fetch again" means from the start
        self._drop_tap_checkpoint(job_id)
        self._persist_job(j)
        self._emit("JOB_REQUEUED", {"job_id": job_id, "was": was, "reason": (reason or "")[:200], "artifact": art}, job_id)
        return self._job_view(j)

    def pause_all(self):
        for jid in list(self._jobs):
            self.pause(jid)

    def resume_all(self):
        for jid in list(self._jobs):
            self.resume(jid)

    # ══ job runner ═════════════════════════════════════════════════════════
    def _run_job(self, j: _Job):
        pf = j.pf
        try:
            if pf.type.value in ("corpus", "dataset", "transfer"):
                self._run_crawl(j)
            elif pf.type.value == "evaluation":
                self._run_eval(j)
            elif pf.type.value == "phonebook":
                j.status = "DONE"
            else:
                raise PtError(PtErr.E_UNSUPPORTED, f"job type {pf.type.value}")
            if j.status not in ("ERROR",):
                j.status = "DONE"
                j.error = ""                               # finished: no stale error from an earlier attempt (Prime Directive III part 4 showed DONE with an old UnicodeEncodeError, 2026-12-02)
                self._auto_seed(j)
        except PtError as e:
            j.status = "ERROR"
            j.error = e.detail or str(e)
        except Exception as e:  # noqa: BLE001
            j.status = "ERROR"
            j.error = f"{type(e).__name__}: {e}"
        self._persist_job(j)
        self._emit("JOB_" + j.status, {"job_id": j.id, "error": j.error,
                                       "progress": j.progress}, j.id)

    def _run_crawl(self, j: _Job):
        pf = j.pf
        marking = _custody.marking_of(pf.security)
        crawler = Crawler(pf, db=self.db,
                          event=lambda k, p: self._emit(k, p, j.id),
                          cancel=j.cancel, pause=j.pause, trusted=j.trusted, login=self.wikimedia, host_rates=load_host_rates(self.roots.base))
        studied = skipped = 0
        chunks: dict[int, bytes] = {}                      # idx -> page text: the artifact is these in idx order
        rows_by_idx: dict[int, list] = {}
        # A crawl is RESUMABLE: every fetched item is appended to a spool file as it arrives, so a daemon restart or a crash loses at most the item in flight, not hours of fetching. A restarted
        # job reads the spool, keeps those items and fetches only the rest. (Before 2026-11-30 the pages lived only in memory until the job finished: a restart threw them all away.)
        spool = self._spool_path(j.id)
        done: set[int] = set()
        try:
            with open(spool, encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        idx = int(rec["idx"])
                    except (ValueError, KeyError, TypeError):
                        continue                           # a torn last line from a crash: that item is simply fetched again
                    done.add(idx)
                    if rec.get("unchanged"):
                        skipped += 1
                    elif rec.get("text") is not None:
                        chunks[idx] = rec["text"].encode("utf-8"); studied += 1
                    elif rec.get("rows") is not None:
                        rows_by_idx[idx] = rec["rows"]; studied += 1
        except OSError:
            pass
        os.makedirs(os.path.dirname(spool), exist_ok=True)
        with open(spool, "a", encoding="utf-8") as sp:
            for res in crawler.run(j.id, skip=done):
                idx = res.item.idx
                if res.unchanged:
                    skipped += 1
                    rec = {"idx": idx, "unchanged": True}
                elif res.text is not None:
                    chunks[idx] = res.text.encode("utf-8"); studied += 1
                    rec = {"idx": idx, "text": res.text}
                elif res.rows is not None:
                    rows_by_idx[idx] = res.rows; studied += 1
                    rec = {"idx": idx, "rows": res.rows}
                else:
                    skipped += 1
                    rec = {"idx": idx, "unchanged": True}
                sp.write(json.dumps(rec, ensure_ascii=False) + "\n"); sp.flush()
                counts = crawler.summary_counts(j.id)
                j.progress = {"studied": studied, "skipped": skipped,
                              "items": counts}
                self._persist_job(j)
        # FINAL CHECK before the job finishes (2026-12-05): every kept page is read again (the spool may hold pages from an older run); a damaged one is left out and marked ERROR.
        damaged = {}
        for i in sorted(chunks):
            why = _textcheck.problem(chunks[i].decode("utf-8", "replace"))
            if why:
                damaged[i] = why
        for i, why in damaged.items():
            del chunks[i]
            studied -= 1
            self.db.execute("UPDATE items SET status=?, detail=? WHERE job_id=? AND idx=?", ("ERROR", why[:200], j.id, i))
            self._emit("ITEM_ERROR", {"idx": i, "detail": why[:200]}, j.id)
        counts = {r["status"]: r["c"] for r in self.db.query("SELECT status, COUNT(*) c FROM items WHERE job_id=? GROUP BY status", (j.id,))}
        failed = counts.get("ERROR", 0)
        j.progress = {"studied": studied, "skipped": skipped, "items": counts, "check": {"kept": len(chunks) + len(rows_by_idx), "failed": failed}}
        blob_chunks = [chunks[i] for i in sorted(chunks)]
        rows_out = [r for i in sorted(rows_by_idx) for r in rows_by_idx[i]]
        if j.cancel.is_set():                               # aborted: keep the spool so the job can be started again and carry on
            return

        if not chunks and not rows_by_idx:                   # an empty result is not a finished job (it was saved as "[]" and shown SEEDING, 2026-12-05)
            raise PtError(PtErr.E_IO, f"no page gave any content ({failed} failed, {skipped} skipped): see Items; nothing was saved")
        # artifact-before-stream: write the accumulated payload, then ACQUIRE
        payload = (b"\n\n".join(blob_chunks) if blob_chunks
                   else json.dumps(rows_out, ensure_ascii=False).encode("utf-8"))
        if payload:
            art = self.artifacts.acquire(
                payload, kind="dump" if rows_out else "corpus", job_id=j.id,
                producer_orcid=self.identity.peer_id(),
                file_name=f"{slugify(pf.name)}.{'json' if rows_out else 'txt'}",
                source_url=(pf.crawl_seeds()[0]["url"] if pf.crawl_seeds() else ""),
                marking=marking, retain=True,
                ext=".json" if rows_out else ".txt")
            path = self.artifacts._path(art.job_id, art.file_hash, ".json" if rows_out else ".txt")
            with open(path, "rb") as f:                      # the file on disk is the one that was checked
                if sha256_bytes(f.read()) != art.file_hash:
                    raise PtError(PtErr.E_IO, "the saved file does not match what was fetched: nothing is kept as finished")
            self.custody.add_tx(_chain.ANNOUNCE, actor=self.identity.peer_id(),
                                object_hash=art.file_hash, file_name=art.file_name,
                                file_size=art.size, marking=marking,
                                note=f"job={j.id}")
            j.progress["artifact"] = art.file_hash
        self._drop_spool(j.id)                             # the artifact now holds everything the spool did

    def _auto_seed(self, j: _Job) -> None:
        """Settings ▸ "seed finished jobs automatically": a job that finishes with an artifact starts SEEDING at once. Never turns a finished job into an error: if seeding is refused (TLP:RED,
        a held disclosure, an identity that is not verified) the job stays DONE and ``progress.seed_note`` says why (2026-12-02)."""
        art = (j.progress or {}).get("artifact")
        if not (self.auto_seed and art):
            return
        try:
            self.seed(art)
        except PtError as e:
            j.progress = {**(j.progress or {}), "seed_note": "auto-seed refused: " + (e.detail or str(e))}
            self._emit("SEED_REFUSED", {"job_id": j.id, "file_hash": art, "why": e.detail or str(e)}, j.id)
        except Exception as e:  # noqa: BLE001
            j.progress = {**(j.progress or {}), "seed_note": f"auto-seed failed: {type(e).__name__}: {e}"}

    TAP_RESTART_WAIT_S = 10                                          # a sync TAP stream that broke restarts from zero after 10 s, then 20 s (tests set 0)

    def _tap_ck_path(self, job_id: str) -> str:
        return os.path.join(self.roots.tmp_root, f"{job_id}.tap.json")

    def _drop_tap_checkpoint(self, job_id: str) -> None:
        try:
            os.remove(self._tap_ck_path(job_id))
        except OSError:
            pass

    def _eval_tap(self, j: _Job, ev, adapter) -> dict:
        """Run the evaluator over a TAP answer, tolerant of faults (see tap.py): async runs are checkpointed and resume; a sync run whose stream broke restarts from zero (up to 3 attempts)."""
        ck = _TapCheckpoint(self._tap_ck_path(j.id), adapter.key)
        adapter.ck = ck
        resume = None
        if adapter.mode == "async":
            st = ck.load()
            if st.get("rows_done") and st.get("tally"):
                resume = {"count": st["rows_done"], "tally": st["tally"], "errors": st.get("errors"), "n_err": st.get("n_err")}
            elif st.get("rows_done"):
                ck.update(rows_done=0)                              # a checkpoint without its tally cannot be continued
        def on_event(kind, payload):
            self._emit(kind, {"job_id": j.id, **payload}, j.id)
            if kind == "TAP_PHASE":
                j.progress = {**(j.progress or {}), "tap_phase": payload["phase"], "waited_s": payload["waited_s"]}
        def on_progress(n, t):
            j.progress = {**(j.progress or {}), "row_count": n}
            self._emit("EVALUATE", {"job_id": j.id, "rows": n, "sigma_half_frac": t["sigma_half_frac"]}, j.id)
        cp = (lambda c, t, e, n: ck.update(rows_done=c, tally=t, errors=e, n_err=n)) if adapter.mode == "async" else None
        attempts = 3 if adapter.mode == "sync" else 1
        for attempt in range(attempts):
            try:
                return ev.run(adapter.rows(cancel=j.cancel, pause=j.pause, on_event=on_event), max_rows=adapter.max_rows, on_progress=on_progress, resume=resume, checkpoint=cp)
            except PtError:
                if not (adapter.stream_broke and attempt + 1 < attempts) or j.cancel.is_set():
                    raise
                adapter.restarts += 1                               # the partial tally is thrown away: nothing was recorded, so nothing is counted twice
                adapter.rows_read, adapter.stream_broke, adapter.server_overflow = 0, False, False
                wait = self.TAP_RESTART_WAIT_S * 2 ** attempt
                self._emit("TAP_RESTART", {"job_id": j.id, "attempt": adapter.restarts, "wait_s": wait}, j.id)
                j.cancel.wait(wait)
        raise PtError(PtErr.E_IO, "unreachable")                    # pragma: no cover

    def _spool_path(self, job_id: str) -> str:
        return os.path.join(self.roots.tmp_root, f"{job_id}.spool.jsonl")

    def _drop_spool(self, job_id: str) -> None:
        try:
            os.remove(self._spool_path(job_id))
        except OSError:
            pass

    def _run_eval(self, j: _Job):
        pf = j.pf
        marking = _custody.marking_of(pf.security)
        ev = Evaluator(pf)
        crawler = Crawler(pf, db=self.db,
                          event=lambda k, p: self._emit(k, p, j.id),
                          cancel=j.cancel, pause=j.pause, trusted=j.trusted, login=self.wikimedia, host_rates=load_host_rates(self.roots.base))

        if ev.is_image_fn:
            # image / binary reduction: fetch each seed raw (robots-gated),
            # reduce, discard. ACQUIRE(retained=false) per image = lineage w/o bytes.
            ua_token = crawler.robots_ua
            def _fetch(url: str) -> bytes | None:
                if crawler.respect_robots:
                    ok, _st = crawler.robots.can_fetch(ua_token, url, crawler.on_unreachable)
                    if not ok:
                        return None
                with crawler.sched.slot(url):
                    try:
                        r = crawler.http.get(url, accept=["image/*", "*/*"])
                    except (NetError, ValueError):
                        return None
                return r.body if r.status == 200 and r.body else None

            def _acq(url, sha, size):
                self.custody.add_tx(
                    _chain.ACQUIRE, actor=self.identity.peer_id(), object_hash=sha,
                    marking=marking, file_size=size,
                    note=f"kind=image retained=0 src={url}", commit=False)

            urls = [s["url"] for s in pf.crawl_seeds()]
            result = ev.run_images(
                urls, _fetch, max_rows=int(pf.evaluation.get("max_rows", 5000)),
                on_acquire=_acq,
                on_progress=lambda n, t: self._emit(
                    "EVALUATE", {"job_id": j.id, "rows": n,
                                 "sigma_half_frac": t["sigma_half_frac"]}, j.id))
            self.custody.commit()
        else:
            rows: list[dict] = []
            adapter = None
            if pf.source and not pf.crawl_seeds():
                mode = pf.source.get("mode", "?") if isinstance(pf.source, dict) else "?"
                if mode != "tap_adql":                              # nothing to read: say so, do not "finish" having evaluated zero rows
                    raise PtError(PtErr.E_UNSUPPORTED, f"this job reads its data from a source (mode '{mode}') and no adapter for that mode is built yet, so there is nothing to evaluate: "
                                                       f"it was NOT run, and no result was recorded. Add crawl seeds, or wait for the {mode} adapter")
                adapter = _TapAdapter(pf.source, allow_private=bool(j.trusted))
            progress = lambda n, t: self._emit("EVALUATE", {"job_id": j.id, "rows": n, "sigma_half_frac": t["sigma_half_frac"]}, j.id)
            if adapter is not None:                                 # in situ: rows stream from the service straight into the evaluator, nothing is stored
                result = self._eval_tap(j, ev, adapter)
                if j.cancel.is_set():                               # aborted: no result is recorded (abort() already marked the job)
                    return
                if adapter.rows_read == 0:
                    raise PtError(PtErr.E_NOTFOUND, "the query returned no rows, so there was nothing to evaluate: no result was recorded")
                result["source"] = adapter.report()
                self._drop_tap_checkpoint(j.id)                     # the result holds everything the checkpoint did
            else:
                if pf.crawl or pf.source:
                    for res in crawler.run(j.id):
                        if res.rows:
                            rows.extend(res.rows)
                result = ev.run(iter(rows or []), on_progress=progress)
        blob = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        art = self.artifacts.acquire(
            blob, kind="peval", job_id=j.id, producer_orcid=self.identity.peer_id(),
            file_name=f"{slugify(pf.name)}.peval",
            source_url=(pf.source.get("endpoint", "") if pf.source else ""),
            marking=marking, retain=True, ext=".peval")
        self.custody.add_tx(
            _chain.EVALUATE, actor=self.identity.peer_id(), object_hash=art.file_hash,
            parent_hash="", file_name=art.file_name, file_size=art.size,
            marking=marking, note=f"job={j.id} rows={result['row_count']} "
                                  f"half={result['tally']['sigma_half_frac']}")
        j.progress = {"row_count": result["row_count"],
                      "tally": result["tally"], "artifact": art.file_hash}

    # ══ evaluation modules: the local evaluator engine and the in situ engine ═══════════════════════════════════════════
    def data_state(self, job_id: str) -> dict:
        self._require_job(job_id)
        return self.datastate.get(job_id) or {"job_id": job_id, "state": None, "updated": "", "detail": ""}

    def data_downloaded(self, job_id: str, detail: str = "") -> dict:
        """The data of this job is on this machine. Idempotent: a data set already past DOWNLOADED keeps its state."""
        self._require_job(job_id)
        if self.datastate.state(job_id) in (None, "DISCARDED"):
            r = self.datastate.set(job_id, "DOWNLOADED", detail)
            self._emit("DATA_STATE", {"job_id": job_id, "state": "DOWNLOADED"}, job_id)
            return r
        return self.datastate.get(job_id)

    def module_runs(self, job_id: str) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT * FROM module_runs WHERE job_id=? ORDER BY id", (job_id,))]

    def _record_run(self, job_id: str, engine: str, r) -> None:
        self.db.execute("INSERT INTO module_runs(job_id,engine,module,module_sha256,input_name,input_sha256,input_bytes,status,returncode,output_sha256,seconds,detail,ts) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (job_id, engine, r.module, r.module_sha256, r.input_name, r.input_sha256, r.input_bytes, r.status, r.returncode, r.output_sha256, r.seconds,
                         (r.detail or (r.stderr[-300:] if r.status != "OK" else "")), now_iso()))
        self._emit("MODULE_RUN", {"job_id": job_id, "engine": engine, "module": r.module, "input": r.input_name, "status": r.status, "input_sha256": r.input_sha256}, job_id)

    def _modules_bundle(self, j, engine: str, mods, runs, inputs) -> dict:
        """The output with its machinery: the code of every module (and its files), what each run read (hashes), and what it produced. Anyone can see what was done to the data."""
        marking = _custody.marking_of(j.pf.security)
        bundle = {"ptorrent_modules_bundle": 1, "job": j.id, "name": j.pf.name, "engine": engine, "made": now_iso(),
                  "modules": [m.to_record() for m in mods], "inputs": inputs, "runs": [r.to_record() for r in runs]}
        blob = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
        art = self.artifacts.acquire(blob, kind="peval", job_id=j.id, producer_orcid=self.identity.peer_id(), file_name=f"{slugify(j.pf.name)}.{engine}.modules.peval",
                                     marking=marking, retain=True, ext=".peval")
        ok = sum(1 for r in runs if r.status == "OK")
        self.custody.add_tx(_chain.EVALUATE, actor=self.identity.peer_id(), object_hash=art.file_hash, file_name=art.file_name, file_size=art.size, marking=marking,
                            note=f"job={j.id} engine={engine} modules={len(mods)} runs={len(runs)} ok={ok}")
        return {"artifact": art.file_hash, "file_name": art.file_name}

    def evaluate_local(self, job_id: str, inputs: dict) -> dict:
        """The LOCAL EVALUATOR ENGINE: run every module the .ptorrent declares over every input file (``{name: path}``), in whole, on this machine. The data is KEPT.
        When every run has finished OK the data is marked USED; otherwise FAILED, and the failed runs stay on record."""
        j = self._require_job(job_id)
        mods = _modules.parse_modules(j.pf.evaluation)
        if not mods:
            raise PtError(PtErr.E_PARSE, "this job declares no evaluation modules")
        if not isinstance(inputs, dict) or not inputs:
            raise PtError(PtErr.E_PARSE, "inputs is {name: path} with at least one file")
        for n, p in inputs.items():
            if not isinstance(p, str) or not os.path.isfile(p):
                raise PtError(PtErr.E_NOTFOUND, f"input {n!r} is not a file on this machine")
        self.data_downloaded(job_id, "inputs present")
        self.datastate.set(job_id, "EVALUATING", f"{len(mods)} module(s) over {len(inputs)} file(s)")
        self._emit("DATA_STATE", {"job_id": job_id, "state": "EVALUATING"}, job_id)
        runs, ins = [], []
        for n, p in inputs.items():
            for m in mods:
                r = _modules.run_file(m, p, n)
                self._record_run(job_id, "local", r)
                runs.append(r)
            ins.append({"name": n, "bytes": os.path.getsize(p), "sha256": next((r.input_sha256 for r in runs if r.input_name == n), "")})
        out = self._modules_bundle(j, "local", mods, runs, ins)
        ok = all(r.status == "OK" for r in runs)
        st = self.datastate.set(job_id, "USED" if ok else "FAILED",
                                f"{len(runs)} run(s) finished" if ok else "; ".join(f"{r.module} on {r.input_name}: {r.status}" for r in runs if r.status != "OK")[:300])
        self._emit("DATA_STATE", {"job_id": job_id, "state": st["state"]}, job_id)
        j.progress = {**(j.progress or {}), "modules_artifact": out["artifact"], "data_state": st["state"]}
        self._persist_job(j)
        return {"job_id": job_id, "state": st["state"], "runs": len(runs), "ok": sum(1 for r in runs if r.status == "OK"), "kept": True, **out}

    def evaluate_in_situ(self, job_id: str, fetch=None, urls=None) -> dict:
        """The IN SITU engine: each piece (a URL from the job's crawl seeds) is fetched politely (robots, per-host delay), sent through every module, and DISCARDED at once. Only its hash
        (what was read), the results and the module code are kept. ``fetch(url)`` returns the bytes (or None) and is injectable; the default is the crawler's robots-gated, rate-limited GET."""
        j = self._require_job(job_id)
        mods = _modules.parse_modules(j.pf.evaluation)
        if not mods:
            raise PtError(PtErr.E_PARSE, "this job declares no evaluation modules")
        marking = _custody.marking_of(j.pf.security)
        crawler = None
        if fetch is None:
            crawler = Crawler(j.pf, db=self.db, event=lambda k, p: self._emit(k, p, j.id), cancel=threading.Event(), pause=threading.Event(), trusted=j.trusted, login=self.wikimedia, host_rates=load_host_rates(self.roots.base))

            def fetch(url):
                if crawler.respect_robots:
                    ok, _st = crawler.robots.can_fetch(crawler.robots_ua, url, crawler.on_unreachable)
                    if not ok:
                        return None
                crawler.gate.wait(crawler.cancel)
                crawler.sched.set_host_delay(url, crawler.robots.info(url).crawl_delay)
                with crawler.sched.slot(url):
                    r = crawler.http.get(url, accept=["*/*"])
                return r.body if r.status == 200 and r.body else None
        pieces = list(urls) if urls is not None else [s["url"] for s in j.pf.crawl_seeds()]
        runs, ins, skipped = [], [], 0
        for url in pieces:
            body = fetch(url)
            if body is None:
                skipped += 1
                self._emit("MODULE_PIECE_SKIPPED", {"job_id": job_id, "url": url}, job_id)
                continue
            sha = sha256_bytes(body)
            for m in mods:
                chunks = (body[i:i + _modules.CHUNK] for i in range(0, max(len(body), 1), _modules.CHUNK))
                r = _modules.run_piece(m, chunks, url, scratch_root=self.roots.tmp_root, size=len(body))
                self._record_run(job_id, "in_situ", r)
                runs.append(r)
            ins.append({"name": url, "bytes": len(body), "sha256": sha})
            self.custody.add_tx(_chain.ACQUIRE, actor=self.identity.peer_id(), object_hash=sha, marking=marking, file_size=len(body), note=f"kind=piece retained=0 src={url}", commit=False)
            del body                                                          # discarded: nothing of the piece is kept
        self.custody.commit()
        out = self._modules_bundle(j, "in_situ", mods, runs, ins)
        return {"job_id": job_id, "pieces": len(ins), "skipped": skipped, "runs": len(runs), "ok": sum(1 for r in runs if r.status == "OK"), "discarded": True, **out}

    # ══ seeding ════════════════════════════════════════════════════════════
    def seed(self, file_hash: str, list_mode: str = "off") -> dict:
        art = self.artifacts.get(file_hash)
        if not art:
            raise PtError(PtErr.E_NOTFOUND, "no such artifact")
        if self._disclosure_held(file_hash):
            raise PtError(PtErr.E_EMBARGO, "responsible disclosure in progress: seeding is held until the CVE record is published and checked (disclosure_check)")
        security = self._security_for(file_hash)
        caps = _labels.caps_for(security)
        if caps["seed"] == "never":
            raise PtError(PtErr.E_ACCESS, "TLP:RED — seeding is never permitted")
        if caps["seed"] in ("verified", "granted") and not self.identity.current().is_verified:
            raise PtError(PtErr.E_IDENTITY, "seeding this marking requires a VERIFIED identity")
        peer = self.identity.peer_id()
        self.custody.add_tx(_chain.SEED, actor=peer, object_hash=file_hash,
                            marking=_custody.marking_of(security), note="hold")
        # opt-in phonebook listing beacon
        mode = self.db.config_get("phonebook.list_my_seeds", "off")
        if list_mode != "off":
            mode = list_mode
        listed = False
        if mode != "off" and art.tlp == "CLEAR":
            pbrow = self.db.query_one(
                "SELECT key FROM phonebook WHERE json_extract(entry,'$.name') IS NOT NULL "
                "AND key IN (SELECT key FROM phonebook)")
            # attach to any phonebook key that references this job's source
            for r in self.db.query("SELECT key, entry FROM phonebook"):
                self.custody.add_tx(
                    _chain.SEED_LISTED, actor=peer,
                    object_hash=sha256_text(r["key"]), note=mode, commit=False)
            self.custody.commit()
            listed = True
        self._set_seeding(file_hash, True)
        self._emit("SEED", {"file_hash": file_hash, "peer": peer,
                            "listed": listed, "mode": mode})
        return {"file_hash": file_hash, "listed": listed, "list_mode": mode}

    def unseed(self, file_hash: str) -> dict:
        peer = self.identity.peer_id()
        self.custody.add_tx(_chain.UNSEED, actor=peer, object_hash=file_hash, note="")
        self._set_seeding(file_hash, False)
        self._emit("UNSEED", {"file_hash": file_hash, "peer": peer})
        return {"file_hash": file_hash}

    def _set_seeding(self, file_hash: str, on: bool) -> None:
        """The status follows the chain: a finished (DONE) job whose artifact is being seeded shows SEEDING; when it is unseeded it is DONE again. Any caller of seed()/unseed() gets this."""
        for j in self._jobs.values():
            if (j.progress or {}).get("artifact") != file_hash:
                continue
            if on and j.status == "DONE":
                j.status = "SEEDING"
                j.progress = {k: v for k, v in (j.progress or {}).items() if k != "seed_note"}
            elif not on and j.status == "SEEDING":
                j.status = "DONE"
            else:
                continue
            self._persist_job(j)
            self._emit("JOB_" + j.status, {"job_id": j.id, "error": j.error, "progress": j.progress}, j.id)

    # ══ votes ══════════════════════════════════════════════════════════════
    def vote(self, target: str, value: str, reason: str | None = None) -> dict:
        me = self.identity.require_verified("vote")
        return self.votes.cast(target, value, me.orcid, reason)

    def vote_address(self, vote_id: str, resolution: str,
                     fixed_hash: str | None = None) -> dict:
        me = self.identity.require_verified("vote_address")
        return self.votes.address(vote_id, me.orcid, resolution, fixed_hash)

    def vote_dispute(self, vote_id: str, reason: str) -> dict:
        me = self.identity.require_verified("vote_dispute")
        return self.votes.dispute(vote_id, me.orcid, reason)

    def votes_for(self, target: str) -> dict:
        return self.votes.tally(target, self.identity.current().is_verified)

    # ══ phonebook ══════════════════════════════════════════════════════════
    def phonebook_search(self, q: str = "", **filters) -> list[dict]:
        return self.phonebook.search(q, **filters)

    def phonebook_get(self, key: str) -> dict:
        e = self.phonebook.get(key, self.identity.current().is_verified)
        if not e:
            raise PtError(PtErr.E_NOTFOUND, "no such phonebook entry")
        return e

    def phonebook_add(self, entry: dict) -> dict:
        key = self.phonebook.add(entry, self.identity.peer_id())
        return {"key": key}

    def phonebook_verify(self, key: str = "all") -> dict:
        # runs synchronously here; a fuller build makes it a job type
        import urllib.request
        keys = ([key] if key != "all"
                else [r["key"] for r in self.db.query("SELECT key FROM phonebook")])
        checked = 0
        for k in keys:
            row = self.db.query_one("SELECT entry FROM phonebook WHERE key=?", (k,))
            if not row:
                continue
            e = json.loads(row["entry"])
            status = "UNKNOWN"
            url = e.get("dataset_url") or (e.get("dumps") or [{}])[0].get("url", "")
            if url:
                try:
                    req = urllib.request.Request(_iri_to_uri(url), method="HEAD",
                                                 headers={"User-Agent": "PtorrentBot/1.0"})
                    with urllib.request.urlopen(req, timeout=8) as r:
                        status = "LIVE" if r.status < 400 else "STALE"
                except Exception:
                    status = "DEAD"
            e["verify_status"] = status
            e["last_verified"] = now_iso()[:10]
            self.phonebook._write(k, e, seen_inc=False)
            self.custody.add_tx(_chain.PHONEBOOK_VERIFY, actor=self.identity.peer_id(),
                                object_hash=sha256_text(k), note=f"status={status}")
            checked += 1
        self._emit("PHONEBOOK_VERIFY", {"checked": checked})
        return {"checked": checked}

    # ══ identity ═══════════════════════════════════════════════════════════
    def identity_set(self, orcid: str) -> dict:
        return self.identity.set_orcid(orcid).to_dict()

    def identity_verify(self) -> dict:
        i = self.identity.verify_public().to_dict()
        self._emit("IDENTITY_VERIFIED", {"orcid": i["orcid"], "name": i["name"]})
        return i

    def identity_begin(self, redirect_uri: str) -> dict:
        return self.identity.begin(redirect_uri)

    def identity_complete(self, code: str, state: str) -> dict:
        return self.identity.complete(code, state).to_dict()

    def identity_clear(self) -> dict:
        self.identity.clear()
        return self.identity.current().to_dict()

    # ══ access ═════════════════════════════════════════════════════════════
    def request_access(self, target: str, message: str, owner_orcid: str = "", requester_country: str = "") -> dict:
        rc = (requester_country or "").strip().upper()
        if rc and not _countries.valid(rc):
            raise PtError(PtErr.E_PARSE, f"requester_country {requester_country!r} is not an ISO 3166-1 alpha-2 code")
        rid = self.access.request(target, message, owner_orcid, rc)
        self._emit("REQUEST", {"request_id": rid, "target": target})
        return {"request_id": rid}

    def request_clarify(self, request_id: str, message: str) -> dict:
        self.access.clarify(request_id, message)
        return {"request_id": request_id, "state": "CLARIFY"}

    def request_respond(self, request_id: str, message: str) -> dict:
        self.access.respond(request_id, message)
        return {"request_id": request_id, "state": "OPEN"}

    # ══ jurisdiction: where the seed is, where it is going, and the road between ═════════════════════════════════════════
    def node_country(self) -> str:
        """Where this machine is (the country that holds the seeds here): the setting ``node.country``. Empty = unknown, which holds restricted data."""
        c = str(self.db.config_get("node.country", "") or "").strip().upper()
        return c if _countries.valid(c) else ""

    def jurisdiction_check(self, file_hash: str, to_country: str = "", from_country: str = "") -> dict:
        """Judge sending this seed to a recipient in ``to_country``. ``from_country`` defaults to where this machine is. The result names every rule that applied, on both ends and the corridor."""
        sec = self._job_security(file_hash)
        res = _jur.evaluate(self.jurisdiction.active(), _jur.restricted_classes(sec), from_country or self.node_country(), to_country)
        res["file_hash"] = file_hash
        return res

    def jurisdiction_rules(self) -> dict:
        return {**self.jurisdiction.summary(), "node_country": self.node_country()}

    def jurisdiction_import(self, pack: dict, activate: bool = True) -> dict:
        r = self.jurisdiction.import_pack(pack, activate=bool(activate))
        self._emit("JURISDICTION_PACK", {"version": r["version"], "rules": r["rules"], "reviewed_rules": r["reviewed_rules"], "active": r["active"]})
        return {**r, **self.jurisdiction.summary()}

    def _request_decision(self, request_id: str):
        r = self.db.query_one("SELECT target, requester_country FROM requests WHERE id=?", (request_id,))
        if not r:
            raise PtError(PtErr.E_NOTFOUND, "no such request")
        return r, self.jurisdiction_check(r["target"], r["requester_country"] or "")

    def jurisdiction_ack(self, request_id: str, note: str = "") -> dict:
        """The owner's recorded decision to go ahead past a HOLD or CONDITIONAL: names the countries and the rules pack version, is signed into the custody chain, and counts only for this request
        and this exact decision. A REFUSE cannot be acknowledged."""
        me = self.identity.require_verified("jurisdiction_ack")
        r, dec = self._request_decision(request_id)
        if dec["decision"] == "allow":
            return {**dec, "acknowledged": False, "note": "nothing to acknowledge"}
        if dec["decision"] == "refuse":
            raise PtError(PtErr.E_ACCESS, "this transfer is refused by the rules on file and cannot be acknowledged: " + "; ".join(x["text"] for x in dec["reasons"] if x["effect"] == "refuse")[:300])
        if dec["conditions"] and "conditions met" not in (note or "").lower():
            raise PtError(PtErr.E_ACCESS, "the conditions must be confirmed: write 'conditions met' in the note after doing: " + "; ".join(dec["conditions"]))
        self.db.execute("INSERT INTO jurisdiction_acks(request_id,from_country,to_country,decision,pack_version,note,orcid,ts) VALUES(?,?,?,?,?,?,?,?)",
                        (request_id, dec["from"], dec["to"], dec["decision"], dec["pack_version"], (note or "")[:500], me.orcid, now_iso()))
        self.custody.add_tx(_chain.ACKNOWLEDGE, actor=me.orcid, object_hash=r["target"],
                            note=f"jurisdiction {dec['from'] or '??'}->{dec['to'] or '??'} {dec['decision']} pack={dec['pack_version']} classes={','.join(dec['classes'])} note={sha256_text(note or '')}")
        self._emit("JURISDICTION_ACK", {"request_id": request_id, "decision": dec["decision"], "from": dec["from"], "to": dec["to"], "pack": dec["pack_version"]})
        return {**dec, "acknowledged": True}

    def _jurisdiction_gate(self, request_id: str) -> str:
        """Called before a grant. Allow: fine. Refuse: stops. Hold or conditional: needs a matching recorded acknowledgement (same countries, same decision, same pack version)."""
        r, dec = self._request_decision(request_id)
        if dec["decision"] == "allow":
            return f"{dec['decision']}:{dec['pack_version']}:{dec['from'] or '??'}->{dec['to'] or '??'}" if dec["classes"] else ""
        if dec["decision"] == "refuse":
            raise PtError(PtErr.E_ACCESS, "jurisdiction: refused: " + "; ".join(f"{x['side']} {x['rule']}: {x['text']}" for x in dec["reasons"] if x["effect"] == "refuse")[:400])
        ack = self.db.query_one("SELECT 1 FROM jurisdiction_acks WHERE request_id=? AND from_country=? AND to_country=? AND decision=? AND pack_version=?",
                                (request_id, dec["from"], dec["to"], dec["decision"], dec["pack_version"]))
        if not ack:
            raise PtError(PtErr.E_ACCESS, f"jurisdiction review needed ({dec['decision']}, {dec['from'] or 'unknown'} -> {dec['to'] or 'unknown'}): acknowledge it first (jurisdiction_ack). "
                                          + "; ".join(x["text"] for x in dec["reasons"])[:400])
        return f"{dec['decision']}+ack:{dec['pack_version']}:{dec['from'] or '??'}->{dec['to'] or '??'}"

    def grant_access(self, request_id: str, secret: str) -> dict:
        r = self.db.query_one("SELECT target FROM requests WHERE id=?", (request_id,))
        security = self._security_for(r["target"]) if r else None
        jnote = self._jurisdiction_gate(request_id) if r else ""
        out = self.access.grant(request_id, secret, security, jnote)
        self._emit("GRANT", {"request_id": request_id, "grantee": out["deliver_to"]})
        return out  # engine's transport delivers out["secret"] to out["deliver_to"]

    def deny_access(self, request_id: str, reason: str) -> dict:
        self.access.deny(request_id, reason)
        self._emit("DENY", {"request_id": request_id})
        return {"request_id": request_id, "state": "DENIED"}

    def requests(self, direction: str = "incoming") -> list[dict]:
        rows = self.access.list(direction)
        for r in rows:                                                    # every request shows its jurisdiction decision (ordinary data: allow, no rules apply)
            try:
                r["jurisdiction"] = self.jurisdiction_check(r["target"], r.get("requester_country", ""))
            except Exception:
                r["jurisdiction"] = None
        return rows

    def contact(self, orcid: str, message: str) -> dict:
        me = self.identity.require_verified("contact")
        tid = "t" + sha256_text(f"{me.orcid}:{orcid}:{time.time()}")[:10]
        self._emit("CONTACT", {"thread_id": tid, "from": me.orcid, "to": orcid,
                               "message_sha": sha256_text(message)})
        return {"thread_id": tid}

    def researcher(self, orcid: str) -> dict:
        verified_viewer = self.identity.current().is_verified
        base = {"orcid": orcid, "verified": False, "name": orcid}
        base["reputation"] = self.votes.reputation(orcid)
        if verified_viewer:
            base["contactable"] = True
            base["profile_url"] = f"https://orcid.org/{orcid}"
        return base

    # ══ config / chain ═════════════════════════════════════════════════════
    def config(self) -> dict:
        return self.db.config_all()

    def config_set(self, patch: dict) -> dict:
        for k, v in (patch or {}).items():
            self.db.config_set(k, v)
        return self.db.config_all()

    def chain_export(self, fmt: str = "native") -> dict:
        return _custody.export(self.custody, fmt, self.identity.current().to_dict())

    def chain_verify(self) -> dict:
        return {"valid": self.custody.valid_chain(), "height": self.custody.height,
                "tip_hash": self.custody.tip()}

    # ══ shutdown ═══════════════════════════════════════════════════════════
    def close(self):
        for j in self._jobs.values():
            j.cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.custody.commit()

    # ══ internal ═══════════════════════════════════════════════════════════
    def _as_pf(self, ptorrent):
        if hasattr(ptorrent, "type"):
            return ptorrent
        if isinstance(ptorrent, dict):
            return _ptfile.parse(json.dumps(ptorrent))
        if isinstance(ptorrent, str) and os.path.exists(ptorrent):
            return _ptfile.load(ptorrent)
        return _ptfile.parse(ptorrent)

    def _infer_trusted(self, ptorrent) -> bool:
        # a path under inbox_root is treated as untrusted (from a peer)
        if isinstance(ptorrent, str) and os.path.exists(ptorrent):
            return not os.path.abspath(ptorrent).startswith(self.roots.inbox_root)
        return True

    def _security_for(self, file_hash: str) -> dict | None:
        art = self.artifacts.get(file_hash)
        if not art:
            return None
        return {"classification": "public" if art.tlp == "CLEAR" else "restricted",
                "level": 0, "labels": {"tlp": art.tlp}}

    def _require_job(self, job_id: str) -> _Job:
        j = self._jobs.get(job_id)
        if not j:
            raise PtError(PtErr.E_NOTFOUND, f"no job {job_id!r}")
        return j

    def _persist_job(self, j: _Job):
        pf = j.pf
        self.db.execute(
            "INSERT INTO jobs(id,type,name,color,status,doc,state,created,updated) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "status=excluded.status,state=excluded.state,updated=excluded.updated",
            (j.id, pf.type.value, pf.name, pf.color, j.status,
             json.dumps(pf.raw, ensure_ascii=False),
             json.dumps({"progress": j.progress, "error": j.error,
                         "trusted": j.trusted}, ensure_ascii=False),
             now_iso(), now_iso()))

    def _restore_jobs(self):
        for r in self.db.query("SELECT id,doc,status,state FROM jobs"):
            try:
                pf = _ptfile.parse(r["doc"])
            except PtError:
                continue
            st = json.loads(r["state"] or "{}")
            j = _Job(id=r["id"], pf=pf,
                     status=("PAUSED" if r["status"] == "RUNNING" else r["status"]),
                     progress=st.get("progress", {}), error=st.get("error", ""),
                     trusted=st.get("trusted", True))
            self._jobs[j.id] = j
