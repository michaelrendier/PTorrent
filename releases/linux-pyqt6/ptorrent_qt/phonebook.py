"""Phonebook: where datasets live (the Alexandrian library). Search, filter, verify, vote."""
import json

from .qt import (PButton, PCheckBox, PHBoxLayout, PLabel, PLineEdit, PSplitter, PVBoxLayout, QTimer, Qt)
from . import widgets
from .widgets import DataTable, Detail, Page, fmt_ts

COLS = ["Name", "Domain", "API", "Dump", "Size GB", "Verified", "Status", "TLP", "Seen"]


class PhonebookPage(Page):
    title = "Phonebook"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.rows = {}
        lay = PVBoxLayout(self)
        bar = PHBoxLayout()
        self.q = PLineEdit()
        self.q.setPlaceholderText("⌕ search the phonebook…")
        self.api_only, self.dump_only = PCheckBox("has API"), PCheckBox("has dump")
        self.b_all = PButton("Verify all")
        self.sched, self.count = PLabel(""), PLabel("")
        for w in (self.q, self.api_only, self.dump_only, self.b_all):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.sched)
        bar.addWidget(self.count)
        lay.addLayout(bar)
        sp = PSplitter(Qt.Orientation.Vertical)
        lay.addWidget(sp, 1)
        self.table = DataTable(COLS, stretch=(0,))
        sp.addWidget(self.table)
        box = widgets.PWidget()
        bl = PVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self.detail = Detail("Select an entry.")
        bl.addWidget(self.detail, 1)
        row = PHBoxLayout()
        self.b_verify, self.b_up, self.b_down = PButton("Verify now"), PButton("▲ vote"), PButton("▼ vote")
        for b in (self.b_verify, self.b_up, self.b_down):
            row.addWidget(b)
        row.addStretch(1)
        bl.addLayout(row)
        sp.addWidget(box)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.refresh)
        for w in (self.q,):
            w.textChanged.connect(lambda _t: self.timer.start())
        for w in (self.api_only, self.dump_only):
            w.toggled.connect(lambda _b: self.timer.start())
        self.table.itemSelectionChanged.connect(self._sel)
        self.table.opened.connect(lambda _k: self.open_card())
        self.b_all.clicked.connect(lambda: self.act(lambda: self.daemon.rpc("phonebook_verify", key="all"), "verifying all", "verify"))
        self.b_verify.clicked.connect(self.verify_one)
        self.b_up.clicked.connect(lambda: self.vote("up"))
        self.b_down.clicked.connect(lambda: self.vote("down"))
        self._sel()

    def refresh(self):
        p = {"q": self.q.text()}
        if self.api_only.isChecked():
            p["api"] = True
        if self.dump_only.isChecked():
            p["dump"] = True
        self.call(lambda: self.daemon.rpc("phonebook_search", **p), self._show, "phonebook")
        self.call(lambda: self.daemon.get("/api/phonebook_schedule"), self._sched, "")

    def _sched(self, x):
        if x.get("enabled"):
            self.sched.setText(f"auto-verify every {round(x['interval_seconds'] / 60)} min · {x['due']} due · last pass {fmt_ts(x['last_run']) if x.get('last_run') else 'not yet'}")
        else:
            self.sched.setText("auto-verify is off")

    def _show(self, rows):
        self.rows = {e["key"]: e for e in rows if "key" in e}
        data = [[e["name"], " ".join(e.get("domain_tags") or []), "yes" if e.get("api") else "–", "yes" if e.get("dumps") else "–",
                 e.get("size_gb") if e.get("size_gb") is not None else "–", e.get("last_verified") or "never", e.get("verify_status") or "–", e.get("tlp") or "CLEAR", e.get("seen_count", "")]
                for e in rows]
        self.table.set_rows(data, [e.get("key", i) for i, e in enumerate(rows)])
        self.count.setText(f"{len(rows)} entr{'y' if len(rows) == 1 else 'ies'}")

    def current(self):
        return self.rows.get(self.table.current_key())

    def _sel(self):
        e = self.current()
        for b in (self.b_verify, self.b_up, self.b_down):
            b.setEnabled(bool(e))
        if e:
            self.detail.show_kv(sorted(e.items()), e["name"])

    def verify_one(self):
        e = self.current()
        if e:
            self.act(lambda: self.daemon.rpc("phonebook_verify", key=e["key"]), "verify requested", "verify")

    def vote(self, value):
        e = self.current()
        if not e:
            return
        reason = None
        if value == "down":
            reason = widgets.D.prompt(self, "Down vote", "Reason for a down vote (required):")
            if not reason:
                return
        kw = {"target": e["key"], "value": value}
        if reason:
            kw["reason"] = reason
        self.act(lambda: self.daemon.rpc("vote", **kw), "voted", "vote")

    def open_card(self):
        e = self.current()
        if not e:
            return None
        from .detail_cards import InfoCard
        return self.face.push_card(InfoCard(e["name"], widgets.kv_html(sorted(e.items())), [("Verify now", self.verify_one), ("▲ vote", lambda: self.vote("up")), ("▼ vote", lambda: self.vote("down"))],
                                            f"{e.get('verify_status') or 'not verified'} · {e.get('tlp') or 'CLEAR'}"))
