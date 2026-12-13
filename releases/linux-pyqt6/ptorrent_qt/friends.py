"""Friends and chat. A friend request must be approved by the other person; messages go straight from this daemon to theirs, end-to-end encrypted.
All rules (who is a friend, what is shared, what is encrypted) live in ``ptorrentd/peers.py``; this window only draws and calls."""
import html
import webbrowser
import urllib.parse

from .client import Call
from .qt import (PButton, PCheckBox, PDialog, PGridLayout, PHBoxLayout, PLabel, PLineEdit, PPlainTextEdit, PScrollArea, PTextBrowser, PVBoxLayout, PWidget, QTimer, Qt)
from . import widgets
from .widgets import Detail, Page, fmt_ts, kv_html

ASTIME = lambda iso: (iso or "").replace("T", " ")[:16]  # noqa: E731
DOT = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


class ChatView(PWidget):
    """Text only, end to end encrypted, one per friend. Polls every 3 s until stopped. Used by the chat card and by the chat dialog."""

    def __init__(self, daemon, friend, parent=None, group=None):
        super().__init__(parent)
        self.daemon, self.f, self.group = daemon, friend, group
        lay = PVBoxLayout(self)
        self.note = PLabel(f"End-to-end encrypted between your daemon and theirs. Safety code {friend.get('safety_code')}: if you read it aloud and it matches theirs, nobody swapped a key.")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.log = PTextBrowser()
        lay.addWidget(self.log, 1)
        self.box = PPlainTextEdit()
        self.box.setPlaceholderText("Write a message")
        self.box.setMaximumHeight(80)
        lay.addWidget(self.box)
        row = PHBoxLayout()
        self.send_btn = PButton("Send")
        row.addStretch(1)
        row.addWidget(self.send_btn)
        lay.addLayout(row)
        self.send_btn.clicked.connect(self.send)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pull)
        self.timer.start(3000)
        self.pull()

    def stop(self):
        self.timer.stop()

    def pull(self):
        fid = urllib.parse.quote(self.f["id"])
        Call(lambda: self.daemon.get(f"/api/chat_api?friend={fid}&since=0&read=1"), self.draw, lambda m: self.note.setText(m), group=self.group)

    def draw(self, r):
        bar = self.log.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 30
        out = []
        for m in r.get("messages", []):
            who = "me" if m.get("dir") == "out" else (self.f.get("name") or self.f.get("email"))
            st = ""
            if m.get("dir") == "out":
                st = " · delivered" if m.get("state") == "delivered" else " · EXPIRED: not delivered in 14 days" if m.get("state") == "expired" else " · waiting: they are not reachable, it will be sent when they are"
            out.append(f"<p><b>{html.escape(who)}</b> <small>{html.escape(ASTIME(m.get('ts')))}{st}</small><br>{html.escape(m.get('text') or '')}</p>")
        self.log.setHtml("".join(out))
        if stick:
            bar.setValue(bar.maximum())

    def send(self):
        text = self.box.toPlainText().strip()
        if not text:
            return
        self.box.clear()
        Call(lambda: self.daemon.post("/api/chat_api", {"friend": self.f["id"], "text": text}), lambda _r: self.pull(),
             lambda m: (self.box.setPlainText(text), self.note.setText(m)), group=self.group)


class ChatDialog(PDialog):
    """The same chat in a dialog (kept for callers that want a window of its own)."""

    def __init__(self, parent, daemon, friend):
        super().__init__(parent)
        self.setWindowTitle(f"Chat with {friend.get('name') or friend.get('email')}")
        self.resize(560, 520)
        lay = PVBoxLayout(self)
        self.view = ChatView(daemon, friend)
        lay.addWidget(self.view)
        self.finished.connect(lambda _r: self.view.stop())
        self.note, self.log, self.box = self.view.note, self.view.log, self.view.box
        self.timer = self.view.timer

    def draw(self, r):
        self.view.draw(r)

    def send(self):
        self.view.send()


class ContactDialog(PDialog):
    def __init__(self, parent, daemon, friend):
        super().__init__(parent)
        self.setWindowTitle(f"{friend.get('name') or friend.get('email')}: what they let you see")
        self.resize(520, 420)
        lay = PVBoxLayout(self)
        self.view = Detail("asking their daemon…")
        lay.addWidget(self.view)
        Call(lambda: daemon.post("/api/friends_api", {"action": "contact", "id": friend["id"]}), self.show_it, lambda m: self.view.setPlainText(m))

    def show_it(self, r):
        p = r.get("profile") or {}
        rows = [(k.replace("_", " "), v) for k, v in p.items() if v and (not isinstance(v, list) or v)]
        verified = set(r.get("verified_emails") or [])
        rows = [(k, ", ".join(f"{x}{' ✔' if str(x).lower() in verified else ''}" for x in v) if isinstance(v, list) else v) for k, v in rows]
        head = "They ticked Share for you: this is their contact information." if r.get("shared") else "They have NOT shared their contact details with you: this is only their public profile."
        self.view.setHtml(f"<p>{html.escape(head)}</p>" + (kv_html(rows) if rows else "<p>Nothing there yet.</p>"))


class FriendsPage(Page):
    title = "Friends"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.data = {"me": {}, "friends": []}
        sa = PScrollArea()
        sa.setWidgetResizable(True)
        inner = PWidget()
        self.lay = PVBoxLayout(inner)
        sa.setWidget(inner)
        outer = PVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(sa)
        self.lay.addWidget(PLabel("<h2>Friends</h2>Researchers you know. A friend request must be approved by the other person. Messages go straight from your daemon to theirs, end-to-end encrypted: there is no server in the middle."))
        self.lay.addWidget(PLabel("<b>My address</b>"))
        self.problem = PLabel("")
        self.problem.setWordWrap(True)
        self.lay.addWidget(self.problem)
        r = PHBoxLayout()
        self.addr = PLineEdit()
        self.addr.setPlaceholderText("100.64.0.5:8801 or https://my-machine.example.ts.net")
        self.b_save = PButton("Save")
        r.addWidget(self.addr, 1)
        r.addWidget(self.b_save)
        self.lay.addLayout(r)
        self.b_ts = PButton("")
        self.b_listen = PButton("Also listen on the Tailscale address")
        tr = PHBoxLayout()
        tr.addWidget(self.b_ts)
        tr.addWidget(self.b_listen)
        tr.addStretch(1)
        self.lay.addLayout(tr)
        self.lay.addWidget(PLabel("<b>Add a friend</b> · their email identifies them; an ORCID iD is optional and only a claim; you need the address of their daemon."))
        g = PGridLayout()
        self.f = {k: PLineEdit() for k in ("email", "orcid", "name", "addr")}
        for i, (k, ph) in enumerate((("email", "name@university.edu"), ("orcid", "0000-0002-1825-0097 (optional)"), ("name", "their name (optional)"), ("addr", "their address: ip:port or https://…"))):
            self.f[k].setPlaceholderText(ph)
            g.addWidget(self.f[k], i // 2, i % 2)
        self.lay.addLayout(g)
        self.b_add = PButton("Send friend request")
        self.b_orcid = PButton("Search ORCID…")
        ar = PHBoxLayout()
        ar.addWidget(self.b_add)
        ar.addWidget(self.b_orcid)
        ar.addStretch(1)
        self.lay.addLayout(ar)
        self.listbox = PWidget()
        self.ll = PVBoxLayout(self.listbox)
        self.lay.addWidget(self.listbox)
        self.lay.addStretch(1)
        self.b_save.clicked.connect(self.save_addr)
        self.b_add.clicked.connect(self.add)
        self.b_orcid.clicked.connect(lambda: webbrowser.open("https://orcid.org/orcid-search/search?searchQuery=" + urllib.parse.quote(self.f["name"].text() or self.f["email"].text() or self.f["orcid"].text())))
        self.b_ts.clicked.connect(self.use_ts)
        self.b_listen.clicked.connect(self.listen)
        self.ts = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.load(False))

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
        self.timer.start(15000)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def refresh(self):
        self.load(True)
        self.call(lambda: self.daemon.get("/api/wizard_api"), self._wiz, "")

    def _wiz(self, w):
        ts = (w or {}).get("tailscale") or {}
        self.ts = ts if ts.get("running") and (ts.get("self") or {}).get("ip4") else None
        self.b_ts.setVisible(bool(self.ts))
        self.b_listen.setVisible(bool(self.ts) and not (w.get("network") or {}).get("listen_tailscale"))
        if self.ts:
            self.b_ts.setText(f"Use my Tailscale address {self.ts['self']['ip4']}:8801")

    def load(self, poll):
        d = self.daemon
        self.call(lambda: d.post("/api/friends_api", {"action": "presence"}) if poll else d.get("/api/friends_api"), self.draw, "friends")

    def counts(self):
        fr = self.data.get("friends", [])
        return sum(x.get("unread", 0) for x in fr), sum(1 for x in fr if x.get("state") == "incoming")

    def draw(self, data):
        self.data = data
        me = data.get("me") or {}
        if not self.addr.hasFocus():
            self.addr.setText(me.get("address") or "")
        self.problem.setText(me.get("problem") or "")
        while self.ll.count():
            w = self.ll.takeAt(0).widget()
            if w:
                w.deleteLater()
        fr = data.get("friends", [])
        by = lambda *st: [x for x in fr if x.get("state") in st]  # noqa: E731
        who = lambda x: f"<b>{html.escape(x.get('name') or x.get('email') or '')}</b>" + (f" {html.escape(x['email'])}" if x.get("name") else "") + (f" · ORCID {x['orcid']} (a typed claim)" if x.get("orcid") else "")  # noqa: E731
        inc = by("incoming")
        if inc:
            self._h(f"Waiting for your answer ({len(inc)})")
            for x in inc:
                self._row(who(x) + f"<br><small>their daemon: {html.escape(x.get('address') or '')}</small>", [("Approve", lambda x=x: self.do("approve", x, "approved: you are friends")), ("Decline", lambda x=x: self.do("decline", x, "declined"))])
        friends = by("friends")
        self._h(f"Friends ({len(friends)})")
        if not friends:
            self.ll.addWidget(PLabel("No friends yet. Add one above: you need their email and the address of their daemon."))
        for x in friends:
            p = x.get("presence")
            head = f"{DOT.get((p or {}).get('color'), '🔴')} {html.escape((p or {}).get('label') or '…')}  " + who(x) + (f"<br><small>{x['queued']} message(s) waiting until they are reachable</small>" if x.get("queued") else "")
            share = PCheckBox("Share my contact info")
            share.setChecked(bool(x.get("share")))
            share.setToolTip("Ticked: this friend can read your emails, school mailboxes, phone numbers, links and bio. Unticked: only your public profile.")
            share.toggled.connect(lambda on, x=x: self.do("share", x, "contact info shared" if on else "contact info no longer shared", share=on))
            self._row(head, [(f"Chat ({x['unread']} new)" if x.get("unread") else "Chat", lambda x=x: self.chat(x)), ("Their info", lambda x=x: self.info(x)),
                             ("Safety code", lambda x=x: widgets.D.info(self, "Safety code", f"{x.get('safety_code')}\n\nCompare this code with your friend's, by voice or in person: if it is the same on both sides, nobody swapped a key.")),
                             ("Remove", lambda x=x: widgets.D.confirm(self, "Remove", f"Remove {x.get('name') or x.get('email')} from your friends? Chat with them stops.") and self.do("remove", x, "removed"))], extra=share)
        out = by("outgoing")
        if out:
            self._h("Requests you sent")
            for x in out:
                self._row(who(x) + f"<br><small>{'not delivered: ' + html.escape(x['last_error']) if x.get('last_error') else 'waiting for them to approve'}</small>", [("Send again", lambda x=x: self.do("resend", x, "sent again")), ("Cancel", lambda x=x: self.do("remove", x, "cancelled"))])
        past = by("declined", "removed")
        if past:
            self.ll.addWidget(PLabel(f"<i>Declined or removed ({len(past)}): kept on record: " + html.escape("; ".join(f"{x.get('name') or x.get('email')}: {x.get('state')}" for x in past)) + "</i>"))
        self.face.set_counts(*self.counts())

    def _h(self, text):
        self.ll.addWidget(PLabel(f"<h3>{html.escape(text)}</h3>"))

    def _row(self, html_text, buttons, extra=None):
        w = PWidget()
        l = PVBoxLayout(w)
        lab = PLabel(html_text)
        lab.setWordWrap(True)
        l.addWidget(lab)
        r = PHBoxLayout()
        for text, fn in buttons:
            b = PButton(text)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            r.addWidget(b)
        if extra is not None:
            r.addWidget(extra)
        r.addStretch(1)
        l.addLayout(r)
        self.ll.addWidget(w)

    def do(self, action, x, ok_msg, **extra):
        body = dict(action=action, id=x["id"], **extra)
        self.act(lambda: self.daemon.post("/api/friends_api", body), ok_msg, action, then=lambda _r: self.load(False))

    def chat(self, x):
        from .detail_cards import ChatCard
        self.face.push_card(ChatCard(self.face, x))

    def info(self, x):
        from .detail_cards import InfoCard
        card = InfoCard(f"{x.get('name') or x.get('email')}: what they let you see", "<i>asking their daemon…</i>")
        self.face.push_card(card)

        def show(r):
            p = r.get("profile") or {}
            rows = [(k.replace("_", " "), v) for k, v in p.items() if v and (not isinstance(v, list) or v)]
            verified = set(r.get("verified_emails") or [])
            rows = [(k, ", ".join(f"{y}{' ✔' if str(y).lower() in verified else ''}" for y in v) if isinstance(v, list) else v) for k, v in rows]
            head = "They ticked Share for you: this is their contact information." if r.get("shared") else "They have NOT shared their contact details with you: this is only their public profile."
            card.set_html(f"<p>{html.escape(head)}</p>" + (kv_html(rows) if rows else "<p>Nothing there yet.</p>"))
        self.call(lambda: self.daemon.post("/api/friends_api", {"action": "contact", "id": x["id"]}), show, "their info")

    def save_addr(self):
        a = self.addr.text().strip()
        self.act(lambda: self.daemon.post("/api/settings_file", {"my_address": a}), "address saved: friends' daemons will use it to reach yours" if a else "address cleared", "address", then=lambda _r: self.load(False))

    def use_ts(self):
        if self.ts:
            self.addr.setText(f"{self.ts['self']['ip4']}:8801")
            self.save_addr()

    def listen(self):
        self.act(lambda: self.daemon.post("/api/wizard_api", {"action": "listen", "enable": True}), "saved: restart ptorrentd (systemctl --user restart ptorrentd) and it will listen on the Tailscale address", "listen")

    def add(self):
        v = {k: w.text().strip() for k, w in self.f.items()}

        def ok(r):
            self.say("friend request sent: they must approve it" if r.get("delivered") else f"request saved but not delivered: {r.get('error')}", not r.get("delivered"))
            if r.get("delivered"):
                for w in self.f.values():
                    w.clear()
            self.load(False)
        self.call(lambda: self.daemon.post("/api/friends_api", {"action": "add", "email": v["email"], "orcid": v["orcid"], "name": v["name"], "address": v["addr"]}), ok, "add friend")
