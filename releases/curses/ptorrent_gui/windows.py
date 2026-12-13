"""The curses face's windows (the sidebar of the Qt face, the ``g`` list here). Phase 2: Jobs (+ its detail card), Log. Same behaviour as the Qt Jobs page
(``releases/linux-pyqt6/ptorrent_qt/jobs.py``). The MAP is the web API and the web page (``releases/web/site/js/app.js``: PAGES.jobs, PAGES.log): the same
filters (sidebar filter, type, TLP, name), the same columns, progress text by its ``jobProgress`` rule, Start asks before fetching what is already on disk,
Remove never touches a file. Every daemon call goes through ``store.act`` (a worker thread; the answer comes back as a status message).
"""
from __future__ import annotations

import json
import time

from .common import theme
from .ui import ListScreen, TextScreen

FILTERS = [("All jobs", None), ("Running", ("RUNNING", "PREFLIGHT")), ("Queued", ("QUEUED",)), ("Paused", ("PAUSED",)), ("Done", ("DONE",)),
           ("Seeding", ("SEEDING",)), ("Error / blocked", ("ERROR", "BLOCKED"))]


TYPES = ["all types", "corpus", "dataset", "evaluation", "transfer", "phonebook"]
TLPS = ["any TLP", "CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED"]


def job_progress(j: dict) -> tuple[float, str]:
    """(fraction 0..1, text): the web page's ``jobProgress`` rule, as in the Qt face."""
    p = j.get("progress") or {}
    st = j.get("status")
    if isinstance(p.get("items"), dict):
        total = sum(int(v or 0) for v in p["items"].values())
        done = int(p.get("studied") or 0) + int(p.get("skipped") or 0)
        note = f"  · {p['seed_note']}" if p.get("seed_note") else ""
        return (done / total if total else 0.0), f"{done}/{total}  ✓{p.get('studied') or 0}  ✗{p.get('skipped') or 0}{note}"
    if p.get("tap_phase") and p.get("row_count") is None and st == "RUNNING":
        w = f" ({round(p['waited_s'] / 60)} min)" if p.get("waited_s") else ""
        return 0.0, f"waiting for the TAP service: {p['tap_phase']}{w}"
    if p.get("row_count") is not None:
        return (1.0 if st in ("DONE", "SEEDING") else 0.0), f"{p['row_count']} rows"
    if j.get("error"):
        return 0.0, j["error"].replace("PRE-FLIGHT FAILED:", "").strip().split("\n")[0].strip()
    return (1.0 if st in ("DONE", "SEEDING") else 0.0), ("Waiting…" if st == "QUEUED" else "")


def sigma_half(j: dict) -> str:
    t = (j.get("progress") or {}).get("tally")
    if not t or t.get("sigma_half_frac") is None:
        return "–"
    return f"½ {t['sigma_half_frac'] * 100:.0f}%"


def bar(frac: float, width: int, unicode_ok: bool = True) -> str:
    n = max(0, min(width, round(frac * width)))
    return ("█" * n + "░" * (width - n)) if unicode_ok else ("#" * n + "." * (width - n))


class JobsWindow(ListScreen):
    title = "Jobs"
    columns = [("Name", 0), ("Type", 10), ("Status", 9), ("Progress", 11), ("Items", 22), ("σ½", 6), ("TLP", 6)]
    empty_text = "No jobs. Create one in Create / edit, or add a .ptorrent through the daemon."
    help_text = ["Every job the daemon knows. Enter opens a job; t tags several; s start, p pause/resume, a abort, S seed or stop seeding, x remove from the queue.",
                 "f cycles the sidebar filter (All, Running, Queued, Paused, Done, Seeding, Error), y the type, l the TLP, / finds by name. Nothing here touches a file on disk except Start (which fetches)."]

    def __init__(self, app):
        super().__init__(app)
        self.filter_i = self.type_i = self.tlp_i = 0

    # ── rows ──
    def rows(self) -> list:
        want = FILTERS[self.filter_i][1]
        return [j for j in self.app.store.jobs if (want is None or j.get("status") in want)
                and (self.type_i == 0 or j.get("type") == TYPES[self.type_i])
                and (self.tlp_i == 0 or ((j.get("security") or {}).get("tlp") or "CLEAR") == TLPS[self.tlp_i])]

    def key_of(self, row):
        return row["id"]

    def cells(self, j) -> list[str]:
        frac, text = job_progress(j)
        sec = j.get("security") or {}
        prog = (bar(frac, 5, self.app.unicode_ok) + f"{frac * 100:3.0f}%") if j.get("status") in ("RUNNING", "DONE", "SEEDING", "PAUSED") else ""
        return [j.get("name", "?"), j.get("type", ""), j.get("status", ""), prog, text, sigma_half(j), sec.get("tlp") or "CLEAR"]

    def search_text(self, j) -> str:
        return f"{j.get('name', '')} {j.get('type', '')} {j.get('status', '')} {j.get('id', '')}"

    def row_attr(self, j) -> int:
        dl = (self.app.store.downloads or {}).get("jobs", {}).get(j["id"]) or {}
        if dl.get("problem") and not dl.get("ignored") and j.get("status") != "RUNNING":
            return theme.attr(theme.WARN)                       # files missing
        if j.get("status") == "RUNNING":
            return theme.attr(theme.HELP, bold=True)
        if j.get("status") in ("DONE", "SEEDING"):
            return theme.attr(theme.OK)
        if j.get("status") in ("ERROR", "BLOCKED"):
            return theme.attr(theme.WARN)
        return theme.attr(theme.BASE)

    def tag_allowed(self) -> bool:
        return True

    def hint(self) -> str:
        f = FILTERS[self.filter_i][0]
        extra = (f", {TYPES[self.type_i]}" if self.type_i else "") + (f", TLP {TLPS[self.tlp_i]}" if self.tlp_i else "")
        return f"{f}{extra}: {len(self._rows)} of {len(self.app.store.jobs)} jobs" + (f", {len(self.tags)} tagged" if self.tags else "")

    def open_row(self, j) -> None:
        self.app.push(JobCard(self.app, j["id"]))

    # ── commands ──
    def commands(self) -> dict:
        c = dict(super().commands())
        c.update({"f": ("filter", self.cycle_filter), "y": ("type", self.cycle_type), "l": ("TLP", self.cycle_tlp), "t": ("tag", self._tag_hint), "s": ("start", self.start), "p": ("pause/resume", self.pause_resume),
                  "a": ("abort", self.abort), "S": ("seed", self.seed), "x": ("remove", self.remove), "c": ("create", self.create)})
        return c

    def create(self) -> None:
        from .win_library import new_ptorrent
        new_ptorrent(self.app)

    def _tag_hint(self) -> None:                                # t itself is handled by ListScreen.key (it tags and moves down); this entry documents it in the footer
        pass

    def _recycle(self) -> None:
        self.nav.cur = 0
        self.refresh()
        self.app.dirty = True

    def cycle_filter(self) -> None:
        self.filter_i = (self.filter_i + 1) % len(FILTERS)
        self._recycle()

    def cycle_type(self) -> None:
        self.type_i = (self.type_i + 1) % len(TYPES)
        self._recycle()

    def cycle_tlp(self) -> None:
        self.tlp_i = (self.tlp_i + 1) % len(TLPS)
        self._recycle()

    def start(self) -> None:
        for j in self.targets():
            start_job(self.app, j)

    def pause_resume(self) -> None:
        for j in self.targets():
            paused = j.get("status") == "PAUSED"
            self.app.store.act("pause", lambda d, j=j, paused=paused: d.rpc("resume" if paused else "pause", job_id=j["id"]), f"{'resumed' if paused else 'paused'}: {j['name']}")

    def abort(self) -> None:
        ts = self.targets()
        if ts and self.app.ask(f"Abort {len(ts)} job(s)? Running work stops.", default=False):
            for j in ts:
                self.app.store.act("abort", lambda d, j=j: d.rpc("abort", job_id=j["id"]), f"aborted: {j['name']}")

    def seed(self) -> None:
        for j in self.targets():
            seed_toggle(self.app, j)

    def remove(self) -> None:
        ts = self.targets()
        if ts and self.app.ask(f"Remove {len(ts)} job(s) from the queue? No file on disk is touched.", default=False):
            for j in ts:
                self.app.store.act("remove", lambda d, j=j: d.post("/api/downloads_status", {"remove": j["id"]}), f"removed from the queue: {j['name']}")
            self.tags.clear()


def start_job(app, j: dict) -> None:
    """Start asks before fetching what is already on disk, and where to save (the Qt face's rule)."""
    d = ((app.store.downloads or {}).get("jobs") or {}).get(j["id"]) or {}
    if d.get("complete"):
        app.popup("Already downloaded", [f"Every file “{j['name']}” names is already in {d.get('location')}.", "Nothing is started, so nothing is fetched again."])
        return
    if d.get("on_disk") and j.get("status") == "QUEUED":
        if not app.ask(f"“{j['name']}” already has files on this machine. Download it again?", default=False):
            return
    loc = app.prompt(f"Save “{j['name'][:30]}” in: ", d.get("location") or "")
    if loc is None:
        return

    def go(dm):
        if loc and loc != d.get("location"):
            dm.post("/api/downloads_status", {"job": j["id"], "location": loc, "create": True})
        if j.get("status") == "DONE":
            dm.rpc("requeue", job_id=j["id"], reason="fetch again from the Start dialog")
        return dm.rpc("start", job_id=j["id"])
    app.store.act("start", go, f"started: {j['name']}")


def seed_toggle(app, j: dict) -> None:
    art = (j.get("progress") or {}).get("artifact")
    if not art:
        app.flash("this job has no artifact to seed", bad=True)
        return
    if j.get("status") == "SEEDING":
        app.store.act("unseed", lambda d: d.rpc("unseed", file_hash=art), "stopped seeding: back to DONE")
    else:
        app.store.act("seed", lambda d: d.rpc("seed", file_hash=art, list_mode="off"), "seeding (unlisted)")


class JobCard(TextScreen):
    """One job in full. Stays live: it re-reads the job from the store at every change. Left returns to the list with the same row."""

    def __init__(self, app, job_id: str):
        self.job_id = job_id
        j = self._job(app)
        super().__init__(app, (j or {}).get("name", job_id)[:40], [], live=self._lines)

    @staticmethod
    def _find(app, job_id):
        return next((x for x in app.store.jobs if x.get("id") == job_id), None)

    def _job(self, app=None):
        return self._find(app or self.app, self.job_id)

    def _lines(self) -> list[str]:
        j = self._job()
        if j is None:
            return ["This job is no longer in the daemon's queue.", "", "Left goes back."]
        frac, text = job_progress(j)
        sec = j.get("security") or {}
        out = [f"{j.get('name')}", "",
               f"  id        {j.get('id')}", f"  type      {j.get('type')}", f"  status    {j.get('status')}",
               f"  progress  {bar(frac, 20, self.app.unicode_ok)} {frac * 100:.0f}%  {text}",
               f"  σ½        {sigma_half(j)}", f"  TLP       {sec.get('tlp') or 'CLEAR'}   level {sec.get('level', '-')}"]
        if j.get("error"):
            out += ["", "Error:", f"  {j['error']}"]
        d = ((self.app.store.downloads or {}).get("jobs") or {}).get(j["id"]) or {}
        if d:
            out += ["", f"Location: {d.get('location') or '(not set)'}"]
            for f in (d.get("files") or [])[:30]:
                out.append(f"  {'✓' if f.get('present') else '✗'} {f.get('name')}")
        p = j.get("progress") or {}
        if p:
            out += ["", "Progress record:"] + ["  " + ln for ln in json.dumps(p, indent=1, ensure_ascii=False, default=str).splitlines()[:60]]
        return out

    def commands(self) -> dict:
        return {"s": ("start", lambda: self._do(start_job)), "p": ("pause/resume", self._pause), "S": ("seed", lambda: self._do(seed_toggle))}

    def _do(self, fn) -> None:
        j = self._job()
        if j:
            fn(self.app, j)

    def _pause(self) -> None:
        j = self._job()
        if j:
            paused = j.get("status") == "PAUSED"
            self.app.store.act("pause", lambda d: d.rpc("resume" if paused else "pause", job_id=j["id"]), "resumed" if paused else "paused")


def _iso_time(t) -> str:
    """The daemon sends ``ts`` as an ISO string (2026-12-13T22:41:25.579Z): show its HH:MM:SS (UTC, as sent). Anything else is shown as it came."""
    t = str(t or "")
    return t.split("T", 1)[1][:8] if "T" in t and len(t.split("T", 1)[1]) >= 8 else t[:8]


class LogWindow(ListScreen):
    """The daemon's event log as the web page shows it: Seq, Time, Kind, Job, Payload (``api/events``, id = seq). Follows the tail while the cursor is on the last row."""
    title = "Log"
    columns = [("Seq", 6), ("Time", 8), ("Kind", 18), ("Job", 10), ("Payload", 0)]
    empty_text = "No events yet."
    help_text = ["The events the daemon has sent this terminal since it connected (the SSE stream, id = seq); the daemon keeps its own, longer log.", "Enter opens one event in full."]

    def rows(self) -> list:
        with self.app.store.lock:
            return list(self.app.store.log)

    def key_of(self, ev):
        return ev.get("seq", id(ev))

    def cells(self, ev) -> list[str]:
        t = ev.get("ts")
        ts = time.strftime("%H:%M:%S", time.localtime(t)) if isinstance(t, (int, float)) else _iso_time(t)
        return [str(ev.get("seq", "")), ts, str(ev.get("kind", "")), str(ev.get("job_id") or ""), json.dumps(ev.get("payload"), ensure_ascii=False, default=str)]

    def open_row(self, ev) -> None:
        self.app.push(TextScreen(self.app, f"event {ev.get('seq', '')}", json.dumps(ev, indent=2, ensure_ascii=False, default=str).splitlines()))

    def refresh(self) -> None:
        at_end = (not self._rows) or self.nav.cur >= len(self._rows) - 1
        super().refresh()
        if at_end and self._rows:
            self.nav.end()

