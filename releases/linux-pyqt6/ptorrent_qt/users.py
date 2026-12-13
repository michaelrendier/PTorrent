"""Users & identity: ORCID sign-in, the engine's identity, devices (one account, many devices) and the six-digit authenticator.

ORCID returns the browser to the redirect address registered for the client (a web address), never to this window. So the flow here is: open
the authorize address in the system browser, then paste the address the browser ends on into this window; the code and state in it finish the sign-in.
"""
import html
import urllib.parse

from .qt import (PButton, PGroupBox, PHBoxLayout, PLabel, PLineEdit, PScrollArea, PVBoxLayout, PWidget, QDesktopServices, QTimer, QUrl, Qt, PTextBrowser)
from . import widgets
from .widgets import DataTable, Detail, Page, fmt_ts, kv_html, pixmap_from_data_url


def parse_orcid_return(text):
    """(code, state) from the address ORCID returned the browser to (?code=…&state=… in the query or the fragment)."""
    u = urllib.parse.urlsplit((text or "").strip())
    q = urllib.parse.parse_qs(u.query) or urllib.parse.parse_qs(u.fragment)
    code, state = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code or not state:
        raise ValueError("that address has no code and state in it: copy the whole address the browser shows after you approve")
    return code, state


class UsersPage(Page):
    title = "Users"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.state = {}
        sa = PScrollArea()
        sa.setWidgetResizable(True)
        inner = PWidget()
        lay = PVBoxLayout(inner)
        sa.setWidget(inner)
        outer = PVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(sa)
        lay.addWidget(PLabel("<h2>Users &amp; identity</h2>"))
        # ── ORCID ──
        g = PGroupBox("Sign in with ORCID")
        gl = PVBoxLayout(g)
        self.orcid_view = Detail()
        self.orcid_view.setMaximumHeight(150)
        gl.addWidget(self.orcid_view)
        r = PHBoxLayout()
        self.b_signin, self.b_forget = PButton("Sign in with ORCID"), PButton("Remove the verified identity from this device")
        r.addWidget(self.b_signin)
        r.addWidget(self.b_forget)
        r.addStretch(1)
        gl.addLayout(r)
        self.ret = PLineEdit()
        self.ret.setPlaceholderText("after you approve: paste the address your browser ends on")
        self.b_finish = PButton("Finish sign-in")
        r2 = PHBoxLayout()
        r2.addWidget(self.ret, 1)
        r2.addWidget(self.b_finish)
        gl.addLayout(r2)
        self.orcid_note = PLabel("")
        self.orcid_note.setWordWrap(True)
        gl.addWidget(self.orcid_note)
        lay.addWidget(g)
        # ── identity ──
        g2 = PGroupBox("Identity (the engine's)")
        l2 = PVBoxLayout(g2)
        self.id_view = Detail()
        self.id_view.setMaximumHeight(130)
        l2.addWidget(self.id_view)
        r3 = PHBoxLayout()
        self.orcid_in = PLineEdit()
        self.orcid_in.setPlaceholderText("0000-0002-1825-0097")
        self.b_set, self.b_clear = PButton("Set ORCID"), PButton("Clear")
        for w in (self.orcid_in, self.b_set, self.b_clear):
            r3.addWidget(w)
        l2.addLayout(r3)
        l2.addWidget(PLabel("A typed iD is only a claim; only the sign-in above proves control of it. Votes need a VERIFIED identity (no self-votes, a down vote needs a reason)."))
        lay.addWidget(g2)
        # ── devices ──
        g3 = PGroupBox("Devices (one account, many devices)")
        l3 = PVBoxLayout(g3)
        l3.addWidget(PLabel("Each device has its own long-lived credential and its own QR code. A new device scans a QR from a trusted device, then a trusted device approves it here. The QR holds a one-time code (ten minutes), never a password."))
        self.dev = DataTable(["Name", "Kind", "Status", "Introduced by", "Approved by", "Last seen", "Primary"], stretch=(0,))
        self.dev.setMinimumHeight(150)
        l3.addWidget(self.dev)
        r4 = PHBoxLayout()
        self.b_approve, self.b_deny, self.b_revoke, self.b_rename, self.b_primary = (PButton(t) for t in ("Approve", "Deny", "Revoke", "Rename…", "Make primary"))
        for b in (self.b_approve, self.b_deny, self.b_revoke, self.b_rename, self.b_primary):
            r4.addWidget(b)
        r4.addStretch(1)
        l3.addLayout(r4)
        r5 = PHBoxLayout()
        self.adv = PLineEdit()
        self.adv.setPlaceholderText("https://<address>/PTorrent/")
        self.b_adv, self.b_find = PButton("Save address"), PButton("Find my addresses")
        for w in (PLabel("Address devices use"), self.adv, self.b_adv, self.b_find):
            r5.addWidget(w)
        l3.addLayout(r5)
        self.net = PLabel("")
        l3.addWidget(self.net)
        r6 = PHBoxLayout()
        self.dev_name = PLineEdit()
        self.dev_name.setPlaceholderText("name for the new device")
        self.b_invite = PButton("New device QR")
        r6.addWidget(self.dev_name)
        r6.addWidget(self.b_invite)
        l3.addLayout(r6)
        self.qr = PLabel("")
        self.qr.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.qr_text = PLabel("")
        self.qr_text.setWordWrap(True)
        self.qr_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l3.addWidget(self.qr)
        l3.addWidget(self.qr_text)
        self.b_qrsave = PButton("Save as a picture…")
        self.b_qrsave.setVisible(False)
        l3.addWidget(self.b_qrsave)
        lay.addWidget(g3)
        # ── totp ──
        g4 = PGroupBox("Six-digit code (2FA)")
        l4 = PVBoxLayout(g4)
        self.totp_note = PLabel("")
        self.totp_note.setWordWrap(True)
        l4.addWidget(self.totp_note)
        self.totp_qr = PLabel("")
        l4.addWidget(self.totp_qr)
        self.totp_secret = PLabel("")
        self.totp_secret.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l4.addWidget(self.totp_secret)
        r7 = PHBoxLayout()
        self.totp_code = PLineEdit()
        self.totp_code.setPlaceholderText("6 digits (or a recovery code to turn off)")
        self.b_totp_begin, self.b_totp_confirm, self.b_totp_off = PButton("Set up an authenticator…"), PButton("Turn on"), PButton("Turn off")
        for w in (self.totp_code, self.b_totp_begin, self.b_totp_confirm, self.b_totp_off):
            r7.addWidget(w)
        l4.addLayout(r7)
        self.recovery = PTextBrowser()
        self.recovery.setMaximumHeight(160)
        self.recovery.setVisible(False)
        l4.addWidget(self.recovery)
        lay.addWidget(g4)
        lay.addStretch(1)
        self.b_signin.clicked.connect(self.signin)
        self.b_finish.clicked.connect(self.finish)
        self.b_forget.clicked.connect(self.forget)
        self.b_set.clicked.connect(lambda: self.act(lambda: self.daemon.rpc("identity_set", orcid=self.orcid_in.text().strip()), "ORCID set (ISO 7064 checked by the core)", "identity", then=lambda _r: self.refresh()))
        self.b_clear.clicked.connect(lambda: self.act(lambda: self.daemon.rpc("identity_clear"), "identity cleared", "identity", then=lambda _r: self.refresh()))
        for b, a in ((self.b_approve, "approve"), (self.b_deny, "deny")):
            b.clicked.connect(lambda _c=False, a=a: self.dev_action(a))
        self.b_revoke.clicked.connect(self.revoke)
        self.b_rename.clicked.connect(self.rename)
        self.b_primary.clicked.connect(lambda: self.dev_action("primary"))
        self.b_adv.clicked.connect(lambda: self.dev_post({"action": "advertise", "url": self.adv.text().strip()}, "address saved"))
        self.b_find.clicked.connect(self.find)
        self.b_invite.clicked.connect(self.invite)
        self.b_qrsave.clicked.connect(self.save_qr)
        self.dev.itemSelectionChanged.connect(self._dev_sel)
        self.b_totp_begin.clicked.connect(self.totp_begin)
        self.b_totp_confirm.clicked.connect(self.totp_confirm)
        self.b_totp_off.clicked.connect(self.totp_off)
        self.devs = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.load_devices)
        self._qr_pm = None

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
        self.timer.start(5000)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def refresh(self):
        d = self.daemon

        def fetch():
            def g(f):
                try:
                    return f()
                except Exception:
                    return None
            return {"orcid": g(lambda: d.get("/api/orcid_status")) or {"state": "NONE"}, "settings": g(lambda: d.get("/api/orcid_settings")) or {},
                    "snap": g(lambda: d.rpc("snapshot")), "totp": g(lambda: d.get("/api/totp_api"))}
        self.call(fetch, self._show, "users")
        self.load_devices()

    def _show(self, s):
        oi, os_ = s["orcid"], s["settings"]
        self.state = s
        ready = bool(os_.get("client_id") and os_.get("secret_set") and os_.get("redirect_uri"))
        self.b_signin.setEnabled(ready)
        self.b_forget.setEnabled(oi.get("state") == "VERIFIED")
        prof = oi.get("profile_orcid")
        self.orcid_view.setHtml(kv_html([("Status", f"VERIFIED by ORCID on {oi.get('verified_at')}" if oi.get("state") == "VERIFIED" else "not signed in"), ("ORCID iD", oi.get("orcid")), ("Name at ORCID", oi.get("name")),
                                         ("Profile iD", None if not prof else (prof if oi.get("state") != "VERIFIED" else f"{prof} (matches)" if oi.get("matches_profile") else f"{prof}  DIFFERENT from the verified iD"))]))
        self.orcid_note.setText(("You are sent to orcid.org to sign in and approve. ORCID signs a token naming your iD; PTorrent checks that signature and that your record has a verified email. "
                                 "Then paste the address your browser ends on (it contains code= and state=).") if ready else "Not ready: Settings ▸ ORCID needs your own ORCID API client id, client secret and redirect address (free: orcid.org ▸ Developer tools).")
        ident = ((s.get("snap") or {}).get("identity")) or {}
        self.id_view.setHtml(kv_html([("State", ident.get("state")), ("ORCID", ident.get("orcid")), ("Name", ident.get("name")), ("Verified at", ident.get("verified_at")), ("Method", ident.get("method"))]))
        t = s.get("totp") or {}
        self.b_totp_off.setEnabled(bool(t.get("enabled")))
        self.b_totp_begin.setEnabled(not t.get("enabled"))
        self.totp_note.setText(f"ON · a new device must give the six-digit code. {t.get('recovery_left')} recovery codes left." if t.get("enabled") else "Not set up. Turn it on and a new device must also give the current six digits from your authenticator app.")

    # ── ORCID ──
    def signin(self):
        def ok(r):
            QDesktopServices.openUrl(QUrl(r["authorize_url"]))
            self.say("the ORCID sign-in page is open in your browser; paste the address it ends on")
        self.call(lambda: self.daemon.post("/api/orcid_begin", {}), ok, "ORCID sign-in")

    def finish(self):
        try:
            code, state = parse_orcid_return(self.ret.text())
        except ValueError as ex:
            self.say(str(ex), True)
            return
        self.act(lambda: self.daemon.post("/api/orcid_complete", {"code": code, "state": state}), "signed in with ORCID", "ORCID", then=lambda _r: (self.ret.clear(), self.refresh()))

    def forget(self):
        self.act(lambda: self.daemon.post("/api/orcid_forget", {}), "verified identity removed from this device", "ORCID", then=lambda _r: self.refresh())

    # ── devices ──
    def load_devices(self):
        self.call(lambda: self.daemon.get("/api/devices_api"), self._devices, "devices")

    def _devices(self, st):
        self.devs = {d["id"]: d for d in st["devices"]}
        names = {i: d["name"] for i, d in self.devs.items()}
        rows = [[d["name"] + (" (this device)" if d["id"] == st.get("you") else ""), d["kind"], d["status"].upper(), names.get(d.get("introduced_by"), d.get("introduced_by") or "–"),
                 names.get(d.get("approved_by"), d.get("approved_by") or "–"), fmt_ts(d.get("last_seen")), "★" if d["id"] == st.get("primary") else ""] for d in st["devices"]]
        self.dev.set_rows(rows, [d["id"] for d in st["devices"]])
        self.primary, self.you = st.get("primary"), st.get("you")
        if not self.adv.hasFocus():
            self.adv.setText(st.get("advertise") or self.adv.text())
        self._dev_sel()

    def cur_dev(self):
        return self.devs.get(self.dev.current_key())

    def _dev_sel(self):
        d = self.cur_dev()
        st = d["status"] if d else ""
        self.b_approve.setEnabled(st == "pending")
        self.b_deny.setEnabled(st == "pending")
        self.b_revoke.setEnabled(st == "active" and d["id"] != "host")
        self.b_rename.setEnabled(bool(d) and st != "revoked")
        self.b_primary.setEnabled(st == "active" and d["id"] != getattr(self, "primary", None))

    def dev_post(self, body, ok_msg):
        self.act(lambda: self.daemon.post("/api/devices_api", body), ok_msg, "devices", then=lambda _r: self.load_devices())

    def dev_action(self, a):
        d = self.cur_dev()
        if d:
            self.dev_post({"action": a, "id": d["id"]}, {"approve": "approved", "deny": "denied", "primary": f"{d['name']} is now your primary machine"}[a])

    def revoke(self):
        d = self.cur_dev()
        if d and widgets.D.confirm(self, "Revoke", f"Revoke “{d['name']}”? Its credential stops working at once."):
            self.dev_post({"action": "revoke", "id": d["id"]}, "revoked")

    def rename(self):
        d = self.cur_dev()
        n = widgets.D.prompt(self, "Rename", "Device name", d["name"]) if d else None
        if n:
            self.dev_post({"action": "rename", "id": d["id"], "name": n}, "renamed")

    def find(self):
        def ok(n):
            self.net.setText(f"LAN {n.get('lan') or '–'} · public {n.get('public') or '–'} · suggestions: " + "  ".join(n.get("suggestions") or []))
        self.call(lambda: self.daemon.post("/api/network_status", {"detect": True}), ok, "addresses")

    def invite(self):
        body = {"action": "invite", "base": self.adv.text().strip() or "https://127.0.0.1/PTorrent/", "name": self.dev_name.text().strip()}

        def ok(r):
            self._qr_pm = pixmap_from_data_url(r.get("png"))
            self.qr.setPixmap(self._qr_pm.scaled(280, 280, Qt.AspectRatioMode.KeepAspectRatio))
            self.qr_text.setText(f"{r.get('url')}\nvalid {r.get('expires_in', 0) // 60} minutes, once. A picture of this code can be sent by a messenger.")
            self.b_qrsave.setVisible(True)
        self.call(lambda: self.daemon.post("/api/devices_api", body), ok, "invite")

    def save_qr(self):
        p = widgets.D.save_file(self, "Save the QR code", "ptorrent-invite-qr.png", "PNG (*.png)")
        if p and self._qr_pm is not None:
            self._qr_pm.save(p, "PNG")
            self.say(f"saved {p}")

    # ── totp ──
    def totp_begin(self):
        def ok(r):
            self.totp_qr.setPixmap(pixmap_from_data_url(r.get("png")).scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio))
            self.totp_secret.setText(f"1. Add it to your authenticator (+ ▸ Scan a QR code), or type this key: {r.get('secret')}\n2. Type the six digits it shows now and press Turn on.")
        self.call(lambda: self.daemon.post("/api/totp_api", {"action": "begin"}), ok, "authenticator")

    def totp_confirm(self):
        code = self.totp_code.text().strip()

        def ok(c):
            self.recovery.setVisible(True)
            self.recovery.setPlainText("Saved. Keep these recovery codes somewhere safe: each works once if you lose the phone. They are not shown again.\n\n" + "\n".join(c.get("recovery_codes") or []))
            self.totp_qr.clear()
            self.totp_secret.clear()
            self.totp_code.clear()
            self.refresh()
        self.call(lambda: self.daemon.post("/api/totp_api", {"action": "confirm", "code": code}), ok, "authenticator")

    def totp_off(self):
        code = self.totp_code.text().strip()
        self.act(lambda: self.daemon.post("/api/totp_api", {"action": "disable", "code": code}), "authenticator turned off", "authenticator", then=lambda _r: (self.totp_code.clear(), self.refresh()))
