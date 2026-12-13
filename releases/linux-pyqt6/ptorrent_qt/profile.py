"""Profile: who you are to other researchers. Stored only on this device (~/.ptorrent/profile.settings and the picture beside it).
Only an email is required. Emails, school mailboxes and phone numbers are never public: a researcher with a verified ORCID and a "share" tick can read them."""
import html

from .client import Call
from .qt import (PButton, PCheckBox, PComboBox, PGridLayout, PHBoxLayout, PLabel, PLineEdit, PPlainTextEdit, PScrollArea, PTextEdit, PVBoxLayout, PWidget, QBuffer, QByteArray, QImage,
                 QIODevice, QPixmap, Qt, QDesktopServices, QUrl)
from . import widgets
from .widgets import Detail, Page, country_list, flag_of, kv_html

LINES = ("discipline", "emails", "school_emails", "phones", "social")
TEXT = ("name", "institution", "orcid", "bio")


def lines(text):
    """One entry per line, commas also split, blanks dropped, order kept (the web page's ``lines``)."""
    out = []
    for part in (text or "").replace(",", "\n").splitlines():
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


def square_png(path_or_bytes, size=256):
    """A centred square crop at ``size`` px as PNG bytes (the page does the same before it saves the avatar)."""
    img = QImage(path_or_bytes) if isinstance(path_or_bytes, str) else QImage.fromData(path_or_bytes)
    if img.isNull():
        raise ValueError("that file is not a picture this window can read")
    side = min(img.width(), img.height())
    img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side).scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


class ProfilePage(Page):
    title = "Profile"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.doc, self.emails, self.editing, self.new_image = None, None, False, None
        outer = PVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sa = PScrollArea()
        sa.setWidgetResizable(True)
        outer.addWidget(sa)
        inner = PWidget()
        self.lay = PVBoxLayout(inner)
        sa.setWidget(inner)
        head = PHBoxLayout()
        self.avatar = PLabel("")
        self.avatar.setFixedSize(96, 96)
        self.title_l = PLabel("")
        self.title_l.setWordWrap(True)
        head.addWidget(self.avatar)
        head.addWidget(self.title_l, 1)
        self.lay.addLayout(head)
        # view
        self.view_box = PWidget()
        vl = PVBoxLayout(self.view_box)
        vl.setContentsMargins(0, 0, 0, 0)
        self.view = Detail()
        self.view.setMinimumHeight(260)
        vl.addWidget(self.view)
        self.email_box = PWidget()
        self.el = PVBoxLayout(self.email_box)
        vl.addWidget(self.email_box)
        self.b_edit = PButton("Edit profile")
        self.b_peers = PButton("What peers see")
        r = PHBoxLayout()
        r.addWidget(self.b_edit)
        r.addWidget(self.b_peers)
        r.addStretch(1)
        vl.addLayout(r)
        self.lay.addWidget(self.view_box)
        # edit
        self.edit_box = PWidget()
        el = PVBoxLayout(self.edit_box)
        el.setContentsMargins(0, 0, 0, 0)
        g = PGridLayout()
        self.f, self.share = {}, {}
        spec = [("name", "Name", "line"), ("discipline", "Discipline(s)", "multi"), ("institution", "Institution", "line"), ("country", "Country (the rules of your country apply to cybersecurity seeds)", "country"),
                ("orcid", "ORCID", "line"), ("emails", "Email(s): required", "multi"), ("school_emails", "School / institute mailbox", "multi"), ("phones", "Phone number", "multi"),
                ("social", "Social media / links", "multi"), ("bio", "About", "multi")]
        for i, (k, label, kind) in enumerate(spec):
            if kind == "line":
                w = PLineEdit()
            elif kind == "country":
                w = PComboBox()
                w.addItem("— not set —", "")
                for c, n in country_list():
                    w.addItem(f"{flag_of(c)}  {n}", c)
            else:
                w = PPlainTextEdit()
                w.setMaximumHeight(70)
            self.f[k] = w
            sh = PCheckBox("share")
            self.share[k] = sh
            g.addWidget(PLabel(label), i, 0)
            g.addWidget(w, i, 1)
            g.addWidget(sh, i, 2)
        el.addLayout(g)
        self.introduce = PCheckBox("Introductions: when I download a seed from another researcher (or one of mine is downloaded), send my contact details to them")
        el.addWidget(self.introduce)
        self.b_pick = PButton("Upload image…")
        el.addWidget(self.b_pick)
        el.addWidget(PLabel("Email is the only required field. “share” = peers may see this field while you are online and seeding. Contact details start unshared."))
        r2 = PHBoxLayout()
        self.b_save, self.b_cancel = PButton("Save / update current profile"), PButton("Cancel")
        r2.addWidget(self.b_save)
        r2.addWidget(self.b_cancel)
        r2.addStretch(1)
        el.addLayout(r2)
        self.lay.addWidget(self.edit_box)
        self.primary = PCheckBox("")
        self.lay.addWidget(self.primary)
        self.primary_note = PLabel("")
        self.primary_note.setWordWrap(True)
        self.lay.addWidget(self.primary_note)
        self.lay.addStretch(1)
        self.b_edit.clicked.connect(lambda: self.set_editing(True))
        self.b_cancel.clicked.connect(lambda: self.set_editing(False))
        self.b_save.clicked.connect(self.save)
        self.b_pick.clicked.connect(self.pick_image)
        self.b_peers.clicked.connect(self.peers)
        self.primary.clicked.connect(self.set_primary)
        self.set_editing(False)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.editing:
            self.refresh()

    def refresh(self):
        d = self.daemon

        def fetch():
            def g(f):
                try:
                    return f()
                except Exception:
                    return None
            return {"doc": d.get("/api/profile"), "email": g(lambda: d.get("/api/email_api")), "dev": g(lambda: d.get("/api/devices_api"))}
        self.call(fetch, self._show, "profile")
        self.load_avatar()

    def load_avatar(self):
        d = self.daemon

        def fetch():
            try:
                with d._req("/api/avatar") as r:
                    return r.read()
            except Exception:
                return None

        def ok(b):
            pm = QPixmap()
            if b and pm.loadFromData(b):
                self.avatar.setPixmap(pm.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                self.avatar.setText("no picture")
        self.call(fetch, ok, "")

    def _show(self, s):
        self.doc, self.emails = s["doc"], s["email"]
        d = self.doc
        flag = f"{flag_of(d.get('country'))} {d.get('country')}" if d.get("country") else ""
        self.title_l.setText(f"<h2>{html.escape(d.get('name') or 'No name yet')}</h2>" + html.escape(" · ".join(x for x in (d.get("institution"), flag, f"ORCID {d['orcid']}" if d.get("orcid") else "") if x) or "Your profile stays on this device."))
        pub = d.get("public") or {}
        row = lambda k, label, v: (label + ("" if pub.get(k) else "  [not shared]"), ", ".join(v) if isinstance(v, list) else v)  # noqa: E731
        self.view.setHtml(kv_html([row("discipline", "Discipline(s)", d.get("discipline", [])), row("institution", "Institution", d.get("institution")), row("country", "Country", flag),
                                   row("orcid", "ORCID", d.get("orcid")), row("emails", "Email(s)", d.get("emails", [])), row("school_emails", "School / institute mailbox(es)", d.get("school_emails", [])),
                                   row("phones", "Phone(s)", d.get("phones", [])), row("social", "Social / links", d.get("social", [])), row("bio", "About", d.get("bio"))])
                          + f"<p><small>Stored only on this device (~/.ptorrent/profile.settings). {'Last saved ' + d['updated'] if d.get('updated') else 'Not saved yet.'}</small></p>")
        self.draw_emails()
        dev = s.get("dev")
        host = next((x for x in (dev or {}).get("devices", []) if x["id"] == "host"), None)
        self.primary.setVisible(bool(host))
        self.primary_note.setVisible(bool(host))
        if host:
            self.primary.setText(f"This machine ({host['name']}) is my primary machine")
            self.primary.setChecked(dev.get("primary") == "host")
            other = next((x for x in dev["devices"] if x["id"] == dev.get("primary") and dev.get("primary") != "host"), None)
            self.primary_note.setText(f"Currently the primary machine is “{other['name']}”; ticking this makes this machine primary instead." if other else "The primary machine is the one that holds your files and runs the daemon your other devices reach.")

    def draw_emails(self):
        while self.el.count():
            w = self.el.takeAt(0).widget()
            if w:
                w.deleteLater()
        rows = {r["email"].lower(): r for r in (self.emails or {}).get("emails", [])}
        google_ready = bool((self.emails or {}).get("google_ready"))
        for e in (self.doc or {}).get("emails", []) + (self.doc or {}).get("school_emails", []):
            r = rows.get(e.lower())
            w = PWidget()
            l = PHBoxLayout(w)
            l.setContentsMargins(0, 0, 0, 0)
            if r and r.get("verified"):
                cross = "also on your ORCID record" if r.get("orcid_listed") is True else "not public on your ORCID record" if r.get("orcid_listed") is False else "not cross-checked (sign in with ORCID)"
                l.addWidget(PLabel(f"✔ {html.escape(e)} · verified ({r.get('method')}) · {cross}"))
            else:
                l.addWidget(PLabel(html.escape(e) + " · not verified"))
                if google_ready or e.lower().endswith(("@gmail.com", "@googlemail.com")):
                    b = PButton("Verify with Google")
                    b.clicked.connect(lambda _c=False, e=e: self.google(e))
                    l.addWidget(b)
                b2 = PButton("Send link…")
                b2.clicked.connect(lambda _c=False, e=e: self.send_link(e))
                l.addWidget(b2)
            l.addStretch(1)
            self.el.addWidget(w)
        if (self.emails or {}).get("orcid_verified") and any(r.get("verified") for r in rows.values()):
            b = PButton("Check against ORCID again")
            b.clicked.connect(lambda: self.act(lambda: self.daemon.post("/api/email_api", {"action": "recheck"}), "checked against your ORCID record", "recheck", then=lambda _r: self.refresh()))
            self.el.addWidget(b)

    def google(self, email):
        self.call(lambda: self.daemon.post("/api/google_begin", {"email": email}), lambda r: QDesktopServices.openUrl(QUrl(r["authorize_url"])), "Google")

    def send_link(self, email):
        def ok(r):
            self.say(f"A link was sent to {email}. Open it on the computer where PTorrent runs; it works once, for 24 hours." if r.get("state") == "sent"
                     else f"The message to {email} is queued: {'; '.join(r.get('problems') or []) or 'the mailer is not ready'}.", r.get("state") != "sent")
        self.call(lambda: self.daemon.post("/api/email_api", {"action": "start", "email": email, "base": self.daemon.base + "/"}), ok, "email")

    def peers(self):
        self.call(lambda: self.daemon.get("/api/profile_public"), lambda r: widgets.D.info(self, "What peers see", "\n".join(f"{k}: {v}" for k, v in r.items() if v)), "profile")

    def set_primary(self):
        on = self.primary.isChecked()
        self.act(lambda: self.daemon.post("/api/devices_api", {"action": "primary", "id": "host" if on else ""}), "this machine is now your primary machine" if on else "no primary machine selected", "primary", then=lambda _r: self.refresh())

    # ── edit ──
    def set_editing(self, on):
        self.editing = on
        self.view_box.setVisible(not on)
        self.edit_box.setVisible(on)
        if on and self.doc:
            d = self.doc
            for k in TEXT:
                (self.f[k].setPlainText if k == "bio" else self.f[k].setText)(d.get(k, ""))
            for k in LINES:
                self.f[k].setPlainText("\n".join(d.get(k, [])))
            self.f["country"].setCurrentIndex(max(0, self.f["country"].findData(d.get("country") or "")))
            for k, w in self.share.items():
                w.setChecked(bool((d.get("public") or {}).get(k)))
            self.introduce.setChecked(d.get("introduce") is not False)
            self.new_image = None

    def collect(self):
        v = {}
        for k in TEXT:
            w = self.f[k]
            v[k] = (w.toPlainText() if k == "bio" else w.text()).strip() if k != "bio" else w.toPlainText()
        for k in LINES:
            v[k] = lines(self.f[k].toPlainText())
        v["country"] = self.f["country"].currentData() or ""
        v["introduce"] = self.introduce.isChecked()
        v["public"] = {k: w.isChecked() for k, w in self.share.items()}
        return v

    def save(self):
        body, img, d = self.collect(), self.new_image, self.daemon

        def go():
            doc = d.post("/api/profile", body)
            if img:
                d.put_raw("/api/avatar", img, "image/png")
            return doc

        def ok(_doc):
            self.say("profile saved on this device")
            self.set_editing(False)
            self.refresh()
        self.call(go, ok, "profile")

    def pick_image(self):
        p = widgets.D.open_file(self, "Choose a picture", "", "Pictures (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
        if not p:
            return
        try:
            self.new_image = square_png(p)
        except ValueError as ex:
            self.say(str(ex), True)
            return
        pm = QPixmap()
        pm.loadFromData(self.new_image)
        self.avatar.setPixmap(pm.scaled(96, 96))
        self.say("picture cropped to a centred 256 px square; it is saved when you press Save")
