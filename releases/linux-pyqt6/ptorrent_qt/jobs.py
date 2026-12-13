"""The Jobs window: a Transmission-like list (filters on the left, table, inspector underneath), as the web page's Jobs page behaves.

Matched from ``releases/web/site/js/app.js``: row tints (running pink, finished blue, files missing red); progress text by the same rule as
``jobProgress``; the right-click menu; Start asks before fetching what is already on disk; bulk Resume; the missing-seed question (once per job
per visit, never silent); Set location, Encrypt/Decrypt seed, Move seed, Remove from queue. Every daemon call runs off the GUI thread.
"""
import json
import os

from .qt import (PAbstractItemView, PButton, PComboBox, PHBoxLayout, PHeaderView, PLabel, PLineEdit, PListWidget, PListWidgetItem, PMenu, PProgressBar,
                 PSplitter, PTableWidget, PTableWidgetItem, PVBoxLayout, PWidget, QBrush, QColor, Qt)
from .inspector import Inspector
from . import widgets
from .widgets import Page

FILTERS = [("All jobs", None), ("Running", ("RUNNING", "PREFLIGHT")), ("Queued", ("QUEUED",)), ("Paused", ("PAUSED",)),
           ("Done", ("DONE",)), ("Seeding", ("SEEDING",)), ("Error / blocked", ("ERROR", "BLOCKED"))]
COLS = ["Name", "Type", "Status", "Progress", "Detail", "σ½", "TLP", "Id"]
TYPES = ["all types", "corpus", "dataset", "evaluation", "transfer", "phonebook"]
TLPS = ["any TLP", "CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED"]


def job_progress(j):
    """(fraction 0..1, text): the web page's ``jobProgress``, same rules."""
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


def sigma_half(j):
    t = (j.get("progress") or {}).get("tally")
    if not t or t.get("sigma_half_frac") is None:
        return "–"
    return f"½ {t['sigma_half_frac'] * 100:.0f}%"


def tint_kind(j, dl):
    """'missing' | 'run' | 'done' | None, from the job and its ``downloads_status`` entry."""
    d = (dl or {}).get(j["id"]) or {}
    if d.get("problem") and not d.get("ignored") and j.get("status") != "RUNNING":
        return "missing"
    if j.get("status") == "RUNNING":
        return "run"
    if j.get("status") in ("DONE", "SEEDING"):
        return "done"
    return None


def files_text(d, limit=8):
    return "\n".join(f"  {'✓' if f.get('present') else '✗'} {f.get('name')}" for f in (d.get("files") or [])[:limit]) or "\n".join(f"  {x.get('path', '?')}" for x in (d.get("on_disk") or [])[:limit])


class JobsPage(Page):
    title = "Jobs"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.theme = face.t
        self.jobs, self.dl, self.filter = [], {}, None
        self._handled, self._missing_open = set(), False
        outer = PVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        bar = PHBoxLayout()
        self.q = PLineEdit()
        self.q.setPlaceholderText("⌕ filter by name…")
        self.type = PComboBox()
        self.type.addItems(TYPES)
        self.tlp = PComboBox()
        self.tlp.addItems(TLPS)
        self.count = PLabel("")
        for w in (PLabel("Show"), self.type, self.tlp, self.q):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.count)
        outer.addLayout(bar)
        tools = PHBoxLayout()
        self.tool = {}
        for key, text, tip in (("add", "Add…", "Add a .ptorrent file as a job (not started)"), ("start", "Start", "Start the selected job"), ("pause", "Pause / Resume", "Pause or resume the selected job"),
                               ("stop", "Stop", "Stop (abort) the selected job"), ("remove", "Remove…", "Remove the selected job from the queue; no file is touched"),
                               ("info", "Information", "Open the selected job as a card (also: Enter or double-click)")):
            b = PButton(text)
            b.setToolTip(tip)
            tools.addWidget(b)
            self.tool[key] = b
        tools.addStretch(1)
        outer.addLayout(tools)
        split = PSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(split, 1)
        self.side = PListWidget()
        for label, _ in FILTERS:
            PListWidgetItem(label, self.side)
        self.side.setMaximumWidth(210)
        self.side.setCurrentRow(0)
        split.addWidget(self.side)
        vs = PSplitter(Qt.Orientation.Vertical)
        split.addWidget(vs)
        split.setStretchFactor(1, 1)
        self.table = PTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(PAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(PAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(PAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        for c in (0, 4):
            hh.setSectionResizeMode(c, PHeaderView.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        widgets.pixel_scroll(self.table)
        vs.addWidget(self.table)
        self.insp = Inspector(self)
        vs.addWidget(self.insp)
        vs.setSizes([420, 220])
        self.side.currentRowChanged.connect(self._set_filter)
        self.q.textChanged.connect(lambda _t: self._fill())
        self.type.currentIndexChanged.connect(lambda _i: self._fill())
        self.tlp.currentIndexChanged.connect(lambda _i: self._fill())
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.itemActivated.connect(lambda *_: self.open_card())
        self.tool["add"].clicked.connect(lambda: self.add_job_from_file())
        self.tool["start"].clicked.connect(self.start_selected)
        self.tool["pause"].clicked.connect(lambda: self.selected() and self.pause_resume(self.selected()))
        self.tool["stop"].clicked.connect(lambda: self.selected() and self.abort(self.selected()))
        self.tool["remove"].clicked.connect(lambda: self.selected() and self.remove(self.selected()))
        self.tool["info"].clicked.connect(self.open_card)
        self.table.itemSelectionChanged.connect(self._selection)

    # ── data in ──
    def set_snapshot(self, snap):
        self.jobs = list(snap.get("jobs", []))
        for i, (label, sts) in enumerate(FILTERS):
            n = len(self.jobs) if sts is None else sum(1 for j in self.jobs if j["status"] in sts)
            self.side.item(i).setText(f"{label}  ({n})")
        self._fill()

    on_snapshot = set_snapshot

    def set_downloads(self, d):
        self.dl = d.get("jobs", {})
        self._fill()
        self.check_missing()

    def _set_filter(self, row):
        self.filter = FILTERS[row][1] if row >= 0 else None
        self._fill()

    def visible_jobs(self):
        qq, ty, tl = self.q.text().lower(), self.type.currentIndex(), self.tlp.currentIndex()
        return [j for j in self.jobs if (self.filter is None or j["status"] in self.filter) and (ty == 0 or j["type"] == self.type.currentText())
                and (tl == 0 or (j.get("security") or {}).get("tlp", "CLEAR") == self.tlp.currentText()) and (not qq or qq in j["name"].lower())]

    def selected_jobs(self):
        ids = {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.table.selectedIndexes() if self.table.item(i.row(), 0)}
        return [j for j in self.jobs if j["id"] in ids]

    def selected(self):
        s = self.selected_jobs()
        return s[0] if s else None

    def _fill(self):
        keep = {j["id"] for j in self.selected_jobs()}
        rows = self.visible_jobs()
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for r, j in enumerate(rows):
            frac, text = job_progress(j)
            sec = j.get("security") or {}
            cells = [j["name"], j["type"], j["status"], None, text, sigma_half(j), sec.get("tlp") or "CLEAR", j["id"]]
            kind = tint_kind(j, self.dl)
            for c, v in enumerate(cells):
                if c == 3:
                    bar = self.table.cellWidget(r, 3)
                    if not isinstance(bar, PProgressBar):
                        bar = PProgressBar()
                        bar.setRange(0, 1000)
                        self.table.setCellWidget(r, 3, bar)
                    bar.setValue(int(frac * 1000))
                    bar.setFormat(f"{frac * 100:.0f}%")
                    continue
                it = self.table.item(r, c)
                new = it is None
                if new:
                    it = PTableWidgetItem()
                it.setText(str(v))
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, j["id"])
                if kind and self.theme:
                    base = QColor(self.theme["tint_" + kind])
                    base.setAlpha(70 if kind != "missing" else 110)
                    it.setBackground(QBrush(base))
                else:
                    it.setBackground(QBrush())
                if new:
                    self.table.setItem(r, c, it)
            if j["id"] in keep:
                self.table.item(r, 0).setSelected(True)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)
        self.count.setText(f"{len(rows)} of {len(self.jobs)}")
        self._selection()

    def _selection(self):
        j = self.selected()
        self.insp.set_job(j, self.dl.get(j["id"]) if j else None)
        for k in ("start", "pause", "stop", "remove", "info"):
            self.tool[k].setEnabled(bool(j))

    def open_card(self, job=None):
        """Lay the job's information card on top of this window (Back returns here)."""
        from .detail_cards import JobCard
        j = job or self.selected()
        if not j:
            self.say("select a job first", True)
            return None
        return self.face.push_card(JobCard(self.face, j))

    # ── the missing-seed question: once per job per visit, never two at once ──
    def check_missing(self):
        if self._missing_open:
            return
        for x in self.jobs:
            if (self.dl.get(x["id"]) or {}).get("complete"):
                self._handled.discard(x["id"])
        j = next((x for x in self.jobs if (self.dl.get(x["id"]) or {}).get("problem") and not (self.dl.get(x["id"]) or {}).get("ignored")
                  and x["status"] != "RUNNING" and x["id"] not in self._handled), None)
        if not j:
            return
        self._handled.add(j["id"])
        d = self.dl[j["id"]]
        self._missing_open = True
        try:
            choice = widgets.D.missing(self, j["name"], d.get("location"), files_text(d))
        finally:
            self._missing_open = False
        if choice == "ignore":
            self.act(lambda: self.daemon.post("/api/downloads_status", {"ignore": j["id"]}), f"ignored: {j['name']} stays red")
        elif choice == "remove":
            self.remove(j, ask=False)
        elif choice == "start":
            self.start_job(j)

    # ── actions ──
    def start_selected(self):
        j = self.selected()
        if j:
            self.start_job(j)

    def start_job(self, j):
        d = self.dl.get(j["id"]) or {}
        if d.get("complete"):
            widgets.D.info(self, "Already downloaded", f"Every file “{j['name']}” names is already in {d.get('location')}.\nNothing is started, so nothing is fetched again.")
            return
        if d.get("on_disk") and j["status"] == "QUEUED":
            if not widgets.D.confirm(self, "Download again?", f"“{j['name']}” already has these on this machine:\n\n{files_text(d)}\n\nDownload it again?"):
                return
        pick = widgets.D.folder(self, "Start", f"Where “{j['name']}” is saved.", d.get("location") or "")
        if pick is None:
            return
        loc, create = pick
        dm = self.daemon

        def go():
            if loc and loc != d.get("location"):
                dm.post("/api/downloads_status", {"job": j["id"], "location": loc, "create": create})
            if j["status"] == "DONE":
                dm.rpc("requeue", job_id=j["id"], reason="fetch again from the Start dialog")
            return dm.rpc("start", job_id=j["id"])
        self.act(go, f"started {j['name']}", "start")

    def pause_resume(self, j):
        paused = j["status"] == "PAUSED"
        self.act(lambda: self.daemon.rpc("resume" if paused else "pause", job_id=j["id"]), "resumed" if paused else "paused", "pause")

    def abort(self, j):
        self.act(lambda: self.daemon.rpc("abort", job_id=j["id"]), "aborted", "abort")

    def seed_toggle(self, j):
        art = (j.get("progress") or {}).get("artifact")
        if not art:
            self.say("this job has no artifact to seed", True)
            return
        if j["status"] == "SEEDING":
            self.act(lambda: self.daemon.rpc("unseed", file_hash=art), "stopped seeding: back to DONE", "unseed")
        else:
            self.act(lambda: self.daemon.rpc("seed", file_hash=art, list_mode="off"), "seeding (unlisted)", "seed")

    def remove(self, j, ask=True):
        if ask and not widgets.D.confirm(self, "Remove from queue", f"Remove “{j['name']}” from the queue?\n\nNo file on disk is touched. The .ptorrent file stays where it is."):
            return
        self.act(lambda: self.daemon.post("/api/downloads_status", {"remove": j["id"]}), f"removed {j['name']} from the queue", "remove")

    def locate_selected(self):
        self.locate_job(self.selected())

    def locate_job(self, j):
        if not j:
            return
        d = self.dl.get(j["id"]) or {}
        pick = widgets.D.folder(self, "Set location", f"Where the files of “{j['name']}” are. Point it at the folder they are in now.", d.get("location") or "")
        if pick is None:
            return
        loc, create = pick
        self.act(lambda: self.daemon.post("/api/downloads_status", {"job": j["id"], "location": loc, "create": create}), f"location set: {loc}", "location")

    def crypt(self, j, mode):
        def got(st):
            enc = mode == "encrypt"
            n = sum(1 for f in st.get("files", []) if (f.get("plain") if enc else f.get("encrypted")))
            if not n:
                self.say("none of this job's seed files is present to encrypt" if enc else "none of this job's seed files is encrypted", True)
                return
            vals = widgets.D.crypt(self, mode, j["name"], n)
            if vals is None:
                return
            pw, rm = vals
            self.act(lambda: self.daemon.post("/api/seed_crypt", {"job": j["id"], "action": mode, "passphrase": pw, "remove_plain": rm}),
                     "encrypted" if enc else "decrypted", mode, then=lambda _r: self.face.reload_downloads())
        self.call(lambda: self.daemon.get(f"/api/seed_crypt?job={j['id']}"), got, mode)

    def move_seed(self, j):
        d = self.dl.get(j["id"]) or {}
        if not [f for f in d.get("files", []) if f.get("present") or f.get("encrypted")]:
            self.say("this job has no seed files in its folder to move (if they are somewhere else, use Set location…)", True)
            return
        if j["status"] in ("RUNNING", "PREFLIGHT"):
            self.say("the job is running: pause or abort it first", True)
            return
        widgets.D.move(self, self.daemon, j["id"], j["name"], d.get("location") or "")
        self.face.reload_downloads()

    def resume_selected(self):
        paused = [j for j in self.selected_jobs() if j["status"] == "PAUSED"]
        self.act(lambda: [self.daemon.rpc("resume", job_id=j["id"]) for j in paused], f"resumed {len(paused)}", "resume")

    def add_job_from_file(self, path=None):
        path = path or widgets.D.open_file(self, "Add a .ptorrent as a job", os.path.expanduser("~"), ".ptorrent files (*.ptorrent *.json);;All files (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as ex:
            self.say(f"{path}: {ex}", True)
            return
        self.act(lambda: self.daemon.rpc("add", ptorrent=doc, start=False), f"added {doc.get('name', os.path.basename(path))} (not started)", "add")

    def adopt_folder(self):
        def ok(r):
            self.say(f"{len(r['added'])} added, {len(r['linked'])} already jobs, {len(r['refused'])} refused · {r['folder']}", bool(r["refused"]))
            self.face.refresh_now()
        self.call(lambda: self.daemon.post("/api/downloads_status", {"adopt": True}), ok, "adopt")

    def _menu(self, pos):
        sel = self.selected_jobs()
        if not sel:
            return
        m = PMenu(self)
        if len(sel) > 1:
            paused = [j for j in sel if j["status"] == "PAUSED"]
            a = m.addAction(f"Resume {len(paused)} paused of {len(sel)} selected")
            a.setEnabled(bool(paused))
            a.triggered.connect(self.resume_selected)
        else:
            for e in self.menu_entries(sel[0]):
                if e is None:
                    m.addSeparator()
                    continue
                label, fn, off = e
                a = m.addAction(label)
                a.setEnabled(not off)
                a.triggered.connect(lambda _c=False, f=fn: f())
        m.exec(self.table.viewport().mapToGlobal(pos))

    def menu_entries(self, j):
        """[(label, callable, disabled)] for one job, as the web page's right-click menu (None = separator)."""
        d = self.dl.get(j["id"]) or {}
        running, paused, seeding = j["status"] == "RUNNING", j["status"] == "PAUSED", j["status"] == "SEEDING"
        art = (j.get("progress") or {}).get("artifact")
        locked = any(f.get("encrypted") for f in d.get("files", []))
        plain = any(f.get("present") for f in d.get("files", []))
        return [("Start…", lambda: self.start_job(j), running),
                ("Resume" if paused else "Pause", lambda: self.pause_resume(j), not (running or paused)),
                ("Stop (abort)", lambda: self.abort(j), not (running or paused)), None,
                ("Stop seeding" if seeding else "Seed", lambda: self.seed_toggle(j), not (art and (seeding or j["status"] == "DONE"))),
                ("Encrypt seed…", lambda: self.crypt(j, "encrypt"), not plain), ("Decrypt seed…", lambda: self.crypt(j, "decrypt"), not locked), None,
                ("Move Seed…", lambda: self.move_seed(j), not (plain or locked) or running), ("Set location…", self.locate_selected, False),
                ("Remove from queue…", lambda: self.remove(j), False)]
