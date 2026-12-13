"""Custody chain: the tamper-evident record. Verify, list every transaction, export in four formats."""
import json

from .qt import PButton, PHBoxLayout, PLabel, PVBoxLayout
from . import widgets
from .widgets import DataTable, Page, fmt_ts

COLS = ["Block", "Type", "Time", "Actor", "Object", "Note"]
FORMATS = ["native", "case", "stix", "aff4"]


class CustodyPage(Page):
    title = "Custody"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        lay = PVBoxLayout(self)
        self.head = PLabel("Custody chain")
        lay.addWidget(self.head)
        self.tip = PLabel("")
        lay.addWidget(self.tip)
        bar = PHBoxLayout()
        bar.addWidget(PLabel("Export:"))
        for f in FORMATS:
            b = PButton(f)
            b.clicked.connect(lambda _c=False, f=f: self.export(f))
            bar.addWidget(b)
        bar.addStretch(1)
        self.n = PLabel("")
        bar.addWidget(self.n)
        lay.addLayout(bar)
        self.table = DataTable(COLS, stretch=(5,))
        lay.addWidget(self.table, 1)
        self.txs = []
        self.table.opened.connect(self.open_card)

    def refresh(self):
        d = self.daemon
        self.call(lambda: (d.rpc("chain_verify"), d.rpc("chain_export", fmt="native")), self._show, "custody")

    def _show(self, both):
        v, ce = both
        txs = [dict(t, block=b["index"]) for b in ce.get("blocks", []) for t in b.get("transactions", [])]
        self.head.setText(f"<b>Custody chain · height {v['height']} · {'✓ valid' if v['valid'] else '✗ INVALID'}</b>")
        self.tip.setText(f"tip {v['tip_hash']}")
        self.txs = txs
        self.n.setText(f"{len(txs)} transactions")
        self.table.set_rows([[t["block"], t.get("type"), fmt_ts(t.get("timestamp")), t.get("actor"), (t.get("object_hash") or "")[:16], t.get("note") or ""] for t in txs], list(range(len(txs))))
        self.table.scrollToBottom()

    def export(self, fmt):
        path = widgets.D.save_file(self, f"Export the chain ({fmt})", f"ptorrent_chain_{fmt}.json", "JSON (*.json)")
        if not path:
            return

        def ok(doc):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f, indent=2)
            self.say(f"exported {fmt} to {path}")
        self.call(lambda: self.daemon.rpc("chain_export", fmt=fmt), ok, fmt)

    def open_card(self, key=None):
        key = self.table.current_key() if key is None else key
        if key is None or not (0 <= key < len(self.txs)):
            return None
        from .detail_cards import InfoCard
        t = self.txs[key]
        return self.face.push_card(InfoCard.json_card(f"Block {t['block']} · {t.get('type')}", t, fmt_ts(t.get("timestamp"))))
