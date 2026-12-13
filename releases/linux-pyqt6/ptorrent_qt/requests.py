"""Access requests: who may have restricted data. request → clarify ↔ respond → grant / deny, with the jurisdiction decision beside each."""
from .qt import PButton, PHBoxLayout, PLabel, PTabWidget, PVBoxLayout, PWidget, PSplitter, Qt, PTextBrowser
from . import widgets
from .inspector import DECISION, decision_html
from .widgets import DataTable, Page, flag_of

COLS = ["Request", "State", "Target", "From", "Country", "Jurisdiction", "Message"]


class RequestsPage(Page):
    title = "Requests"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.dir = "incoming"
        self.rows = {}
        lay = PVBoxLayout(self)
        lay.addWidget(PLabel("<b>Access requests</b> · request → clarify ↔ respond → grant / deny. A grant delivers its secret only to the caller over this live transport; the chain records sha256(secret)."))
        row = PHBoxLayout()
        self.b_in, self.b_out = PButton("incoming"), PButton("outgoing")
        for b in (self.b_in, self.b_out):
            b.setCheckable(True)
            row.addWidget(b)
        self.b_in.setChecked(True)
        row.addStretch(1)
        lay.addLayout(row)
        sp = PSplitter(Qt.Orientation.Vertical)
        lay.addWidget(sp, 1)
        self.table = DataTable(COLS, stretch=(6,))
        sp.addWidget(self.table)
        box = PWidget()
        bl = PVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self.detail = PTextBrowser()
        self.detail.setHtml("<i>Select a request to see its jurisdiction decision.</i>")
        bl.addWidget(self.detail, 1)
        ar = PHBoxLayout()
        self.b_ack, self.b_grant, self.b_deny = PButton("Acknowledge the jurisdiction decision…"), PButton("Grant…"), PButton("Deny…")
        for b in (self.b_ack, self.b_grant, self.b_deny):
            ar.addWidget(b)
        ar.addStretch(1)
        bl.addLayout(ar)
        sp.addWidget(box)
        self.b_in.clicked.connect(lambda: self.set_dir("incoming"))
        self.b_out.clicked.connect(lambda: self.set_dir("outgoing"))
        self.table.itemSelectionChanged.connect(self._sel)
        self.table.opened.connect(lambda _k: self.open_card())
        self.b_ack.clicked.connect(self.ack)
        self.b_grant.clicked.connect(self.grant)
        self.b_deny.clicked.connect(self.deny)
        self._sel()

    def set_dir(self, d):
        self.dir = d
        self.b_in.setChecked(d == "incoming")
        self.b_out.setChecked(d == "outgoing")
        self.refresh()

    def refresh(self):
        d = self.dir
        self.call(lambda: self.daemon.rpc("requests", direction=d), self._show, "requests")

    def _show(self, rows):
        self.rows = {(r.get("id") or r.get("request_id")): r for r in rows}
        data = []
        for r in rows:
            j = r.get("jurisdiction")
            c = r.get("requester_country")
            data.append([r.get("id") or r.get("request_id"), r.get("state"), (r.get("target") or "")[:16], r.get("requester_orcid") or r.get("owner_orcid") or "",
                         f"{flag_of(c)} {c}" if c else "–", DECISION.get(j.get("decision"), j.get("decision")) if j else "–",
                         r.get("message") or ((r.get("thread") or [{}])[0].get("text", "") if r.get("thread") else "")])
        self.table.set_rows(data, list(self.rows))
        self._sel()

    def current(self):
        return self.rows.get(self.table.current_key())

    def _sel(self):
        r = self.current()
        open_in = bool(r and self.dir == "incoming" and r.get("state") in ("OPEN", "CLARIFY"))
        d = (r or {}).get("jurisdiction")
        self.b_ack.setEnabled(open_in and bool(d and d.get("needs_ack")))
        self.b_grant.setEnabled(open_in and (not d or bool(d.get("can_grant"))))
        self.b_deny.setEnabled(open_in)
        if r:
            c = r.get("requester_country")
            self.detail.setHtml(f"<b>Request {r.get('id') or r.get('request_id')}</b> · {r.get('state')} · from {r.get('requester_orcid')} · recipient country {flag_of(c) + ' ' + c if c else 'not stated'}" + decision_html(d))

    def ack(self):
        r = self.current()
        d = (r or {}).get("jurisdiction") or {}
        pre = (f"Conditions: {'; '.join(d['conditions'])}\nWrite “conditions met” and what you did.\n\n" if d.get("conditions") else "") + "Your note for the record (it goes on the custody chain as a hash):"
        note = widgets.D.prompt(self, "Acknowledge", pre)
        if note is not None:
            self.act(lambda: self.daemon.rpc("jurisdiction_ack", request_id=r["id"], note=note), "acknowledged and recorded", "acknowledge", then=lambda _x: self.refresh())

    def grant(self):
        r = self.current()
        sec = widgets.D.prompt(self, "Grant", "The key or secret to deliver to the requester (passed personally):", password=True)
        if sec:
            self.act(lambda: self.daemon.rpc("grant_access", request_id=r["id"], secret=sec), "granted", "grant", then=lambda _x: self.refresh())

    def deny(self):
        r = self.current()
        why = widgets.D.prompt(self, "Deny", "Reason:")
        if why is not None:
            self.act(lambda: self.daemon.rpc("deny_access", request_id=r["id"], reason=why), "denied", "deny", then=lambda _x: self.refresh())

    def open_card(self):
        r = self.current()
        if not r:
            return None
        from .detail_cards import InfoCard
        c = r.get("requester_country")
        body = f"<b>Request {r.get('id') or r.get('request_id')}</b> · {r.get('state')} · from {r.get('requester_orcid')} · recipient country {widgets.flag_of(c) + ' ' + c if c else 'not stated'}" + decision_html(r.get("jurisdiction"))
        acts = []
        if self.b_ack.isEnabled():
            acts.append(("Acknowledge…", self.ack))
        if self.b_grant.isEnabled():
            acts.append(("Grant…", self.grant))
        if self.b_deny.isEnabled():
            acts.append(("Deny…", self.deny))
        return self.face.push_card(InfoCard(f"Request {r.get('id') or r.get('request_id')}", body, acts, r.get("state") or ""))
