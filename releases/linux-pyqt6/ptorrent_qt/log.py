"""Event log: everything the engine did, newest at the bottom (follow-tail pinned to the bottom, as the web page does)."""
import json

from .qt import PCheckBox, PHBoxLayout, PLabel, PVBoxLayout
from .widgets import DataTable, Page, fmt_ts

COLS = ["Seq", "Time", "Kind", "Job", "Payload"]
KEEP = 5000


class LogPage(Page):
    title = "Log"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.events = []
        lay = PVBoxLayout(self)
        bar = PHBoxLayout()
        self.follow = PCheckBox("follow tail")
        self.follow.setChecked(True)
        bar.addWidget(self.follow)
        bar.addStretch(1)
        bar.addWidget(PLabel("live from /api/events (id = seq)"))
        lay.addLayout(bar)
        self.table = DataTable(COLS, stretch=(4,))
        lay.addWidget(self.table, 1)
        self.table.opened.connect(self.open_card)

    def add(self, ev):
        self.events.append(ev)
        if len(self.events) > KEEP:
            del self.events[: len(self.events) - KEEP]
        self._dirty = True

    def refresh(self):
        self.redraw()

    def redraw(self):
        self.table.set_rows([[e.get("seq"), fmt_ts(e.get("ts")), e.get("kind"), e.get("job_id") or "", json.dumps(e.get("payload"))] for e in self.events], [e.get("seq") for e in self.events])
        if self.follow.isChecked():
            self.table.scrollToBottom()

    def open_card(self, seq=None):
        seq = self.table.current_key() if seq is None else seq
        ev = next((e for e in self.events if e.get("seq") == seq), None)
        if ev is None:
            return None
        from .detail_cards import InfoCard
        return self.face.push_card(InfoCard.json_card(f"Event {ev.get('seq')} · {ev.get('kind')}", ev, fmt_ts(ev.get("ts"))))
