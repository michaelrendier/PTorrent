"""The Jobs window: a Transmission-like list (filters on the left, table, status line), as the web page's Jobs page behaves.

Behaviour matched from ``releases/web/site/js/app.js``: row tints (running pink, finished blue, files missing red); progress text from
the same rule as ``jobProgress``; the right-click menu (Start…, Pause/Resume, Stop, Seed/Stop seeding, Remove from queue…); Start asks before
fetching a job whose files are already on disk; bulk Resume when several paused rows are selected. Every daemon call runs off the GUI thread.
"""
from .client import Call, RpcError
from .qt import (PAbstractItemView, PHBoxLayout, PHeaderView, PLabel, PListWidget, PListWidgetItem, PMenu, PMessageBox, PProgressBar,
                 PSplitter, PTableWidget, PTableWidgetItem, PVBoxLayout, PWidget, QColor, QBrush, Qt)

FILTERS = [("All jobs", None), ("Running", ("RUNNING", "PREFLIGHT")), ("Queued", ("QUEUED",)), ("Paused", ("PAUSED",)),
           ("Done", ("DONE",)), ("Seeding", ("SEEDING",)), ("Error / blocked", ("ERROR", "BLOCKED"))]
COLS = ["Name", "Type", "Status", "Progress", "σ½", "Detail"]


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
        first = j["error"].replace("PRE-FLIGHT FAILED:", "").strip().split("\n")[0].strip()
        return 0.0, first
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


class JobsPage(PWidget):
    """Jobs: filter list | table. ``daemon`` is a :class:`client.Daemon`; ``events`` the :class:`client.EventThread` (asked to refresh after an action)."""

    def __init__(self, daemon, events=None, theme=None, notify=None, parent=None):
        super().__init__(parent)
        self.daemon, self.events, self.notify = daemon, events, notify or (lambda msg, bad=False: None)
        self.theme, self.jobs, self.dl, self.filter, self._rows = theme or {}, [], {}, None, []
        lay = PHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        split = PSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(split)
        self.side = PListWidget()
        for label, _ in FILTERS:
            PListWidgetItem(label, self.side)
        self.side.setMaximumWidth(220)
        self.side.setCurrentRow(0)
        self.side.currentRowChanged.connect(self._set_filter)
        split.addWidget(self.side)
        self.table = PTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(PAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(PAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(PAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, PHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, PHeaderView.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.itemDoubleClicked.connect(lambda *_: self.start_selected())
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)

    # ── data in ──────────────────────────────────────────────────────────────
    def set_snapshot(self, snap):
        self.jobs = list(snap.get("jobs", []))
        for i, (label, sts) in enumerate(FILTERS):
            n = len(self.jobs) if sts is None else sum(1 for j in self.jobs if j["status"] in sts)
            self.side.item(i).setText(f"{label}  ({n})")
        self._fill()

    def set_downloads(self, d):
        self.dl = d.get("jobs", {})
        self._fill()

    def _set_filter(self, row):
        self.filter = FILTERS[row][1] if row >= 0 else None
        self._fill()

    def visible_jobs(self):
        return [j for j in self.jobs if self.filter is None or j["status"] in self.filter]

    def selected_jobs(self):
        ids = {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.table.selectedIndexes()}
        return [j for j in self.jobs if j["id"] in ids]

    def _fill(self):
        keep = {j["id"] for j in self.selected_jobs()}
        rows = self.visible_jobs()
        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for r, j in enumerate(rows):
            frac, text = job_progress(j)
            cells = [j["name"], j["type"], j["status"], None, sigma_half(j), text]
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
                self.table.selectRow(r) if len(keep) == 1 else self.table.item(r, 0).setSelected(True)
        self.table.blockSignals(False)
        self.table.setUpdatesEnabled(True)
        self._rows = rows

    # ── actions ──────────────────────────────────────────────────────────────
    def _act(self, label, fn, ok_msg):
        def ok(_r):
            self.notify(ok_msg)
            if self.events:
                self.events.refresh()

        Call(fn, ok, lambda m: self.notify(f"{label}: {m}", True))

    def _on_disk_text(self, j):
        d = self.dl.get(j["id"]) or {}
        return "\n".join(f"  {x.get('path', '?')}" for x in (d.get("on_disk") or [])[:8])

    def start_selected(self):
        for j in self.selected_jobs()[:1]:
            d = self.dl.get(j["id"]) or {}
            if d.get("complete"):
                PMessageBox.information(self, "Already downloaded", f"Every file “{j['name']}” names is already in {d.get('location')}.\nNothing is started, so nothing is fetched again.")
                return
            if d.get("on_disk") and j["status"] == "QUEUED":
                if PMessageBox.question(self, "Download again?", f"“{j['name']}” already has these on this machine:\n\n{self._on_disk_text(j)}\n\nDownload it again?") != PMessageBox.StandardButton.Yes:
                    return
            dm = self.daemon

            def go():
                if j["status"] == "DONE":
                    dm.rpc("requeue", job_id=j["id"], reason="fetch again from the Start dialog")
                return dm.rpc("start", job_id=j["id"])
            self._act("start", go, f"started {j['name']}")

    def _menu(self, pos):
        sel = self.selected_jobs()
        if not sel:
            return
        m = PMenu(self)
        dm = self.daemon
        if len(sel) > 1:
            paused = [j for j in sel if j["status"] == "PAUSED"]
            a = m.addAction(f"Resume {len(paused)} paused of {len(sel)} selected")
            a.setEnabled(bool(paused))
            a.triggered.connect(lambda: self._act("resume", lambda: [dm.rpc("resume", job_id=j["id"]) for j in paused], f"resumed {len(paused)}"))
        else:
            j = sel[0]
            running, paused = j["status"] == "RUNNING", j["status"] == "PAUSED"
            art = (j.get("progress") or {}).get("artifact")
            seeding = j["status"] == "SEEDING"
            acts = [("Start…", self.start_selected, running),
                    ("Resume" if paused else "Pause", lambda: self._act("pause", lambda: dm.rpc("resume" if paused else "pause", job_id=j["id"]), "resumed" if paused else "paused"), not (running or paused)),
                    ("Stop (abort)", lambda: self._act("abort", lambda: dm.rpc("abort", job_id=j["id"]), "aborted"), not (running or paused)),
                    None,
                    ("Stop seeding" if seeding else "Seed", lambda: self._act("seed", (lambda: dm.rpc("unseed", file_hash=art)) if seeding else (lambda: dm.rpc("seed", file_hash=art, list_mode="off")), "stopped seeding" if seeding else "seeding (unlisted)"), not (art and (seeding or j["status"] == "DONE"))),
                    None,
                    ("Remove from queue…", lambda: self.remove(j), False)]
            for e in acts:
                if e is None:
                    m.addSeparator()
                    continue
                label, fn, off = e
                a = m.addAction(label)
                a.setEnabled(not off)
                a.triggered.connect(lambda _c=False, f=fn: f())
        m.exec(self.table.viewport().mapToGlobal(pos))

    def remove(self, j):
        if PMessageBox.question(self, "Remove from queue", f"Remove “{j['name']}” from the queue?\n\nNo file on disk is touched. The .ptorrent file stays where it is.") != PMessageBox.StandardButton.Yes:
            return
        self._act("remove", lambda: self.daemon.post("/api/downloads_status", {"remove": j["id"]}), f"removed {j['name']} from the queue")
