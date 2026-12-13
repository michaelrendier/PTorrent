"""Settings: display (themes), presence, seeding, Google/ORCID/Wikimedia keys, folders, jurisdiction, mail readiness, engine config.

Secrets (client secrets, bot passwords) are write-only: the daemon says only whether one is set; an empty box keeps the stored one.
Display and presence live in ``~/.ptorrent/ptorrent.settings``; the daemon keeps a default copy beside it."""
import json

from .qt import (PButton, PCheckBox, PComboBox, PGroupBox, PHBoxLayout, PLabel, PLineEdit, PPlainTextEdit, PScrollArea, PSpinBox, PVBoxLayout, PWidget, ECHO_HIDDEN, Qt)
from . import theme, widgets
from .widgets import Detail, Page, country_list, flag_of, kv_html

THEME_LABELS = {"red-blue": "Red & Blue", "darker-blue": "Darker Blue", "darker-red": "Darker Red", "light": "Light"}


def secret_field(placeholder):
    e = PLineEdit()
    e.setEchoMode(ECHO_HIDDEN)
    e.setPlaceholderText(placeholder)
    return e


class SettingsPage(Page):
    title = "Settings"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        sa = PScrollArea()
        sa.setWidgetResizable(True)
        inner = PWidget()
        self.lay = PVBoxLayout(inner)
        sa.setWidget(inner)
        outer = PVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(sa)
        self.lay.addWidget(PLabel("<h2>Settings</h2>"))
        self._display()
        self._presence_seeding()
        self._google_orcid()
        self._wikimedia()
        self._folders()
        self._jurisdiction()
        self._mail()
        self._config()
        self.lay.addStretch(1)
        self.loaded = {}

    def box(self, title):
        g = PGroupBox(title)
        l = PVBoxLayout(g)
        self.lay.addWidget(g)
        return l

    def row(self, layout, label, *widgets_):
        r = PHBoxLayout()
        if label:
            lab = PLabel(label)
            lab.setMinimumWidth(150)
            r.addWidget(lab)
        for w in widgets_:
            r.addWidget(w, 1 if isinstance(w, PLineEdit) else 0)
        r.addStretch(0)
        layout.addLayout(r)

    # ── sections ──
    def _display(self):
        l = self.box("Display")
        self.theme = PComboBox()
        for k, v in THEME_LABELS.items():
            self.theme.addItem(v, k)
        self.b_reset = PButton("Reset settings to the defaults")
        self.row(l, "Theme", self.theme, self.b_reset)
        n = PLabel("Kept in ~/.ptorrent/ptorrent.settings. A copy of the defaults, ptorrent.settings.default, sits beside it: if the settings file is deleted or damaged it is restored from the default copy (a damaged one is kept as .bad-<time>).")
        n.setWordWrap(True)
        l.addWidget(n)
        self.theme.activated.connect(lambda _i: self.set_theme(self.theme.currentData()))
        self.b_reset.clicked.connect(self.reset_settings)

    def _presence_seeding(self):
        l = self.box("Presence (the light at the bottom) and seeding")
        self.passive, self.offline = PSpinBox(), PSpinBox()
        for s in (self.passive, self.offline):
            s.setRange(1, 10080)
            s.setSuffix(" min")
        b1, b2 = PButton("Save"), PButton("Save")
        self.row(l, "Passive after", self.passive, b1)
        self.row(l, "Offline after", self.offline, b2)
        b1.clicked.connect(lambda: self.save_setting({"presence_passive_after_s": self.passive.value() * 60}, "passive time saved"))
        b2.clicked.connect(lambda: self.save_setting({"presence_offline_after_s": self.offline.value() * 60}, "offline time saved"))
        self.auto = PCheckBox("Auto-seed: a job that finishes with an artifact starts SEEDING at once (unchecked: seed by hand, right-click ▸ Seed)")
        l.addWidget(self.auto)
        self.auto.clicked.connect(lambda on: self.save_setting({"auto_seed": bool(on)}, "auto-seed on: a job that finishes starts SEEDING" if on else "manual seed: use right-click ▸ Seed on a finished job"))
        n = PLabel("A file marked TLP:RED, held for responsible disclosure, or needing a verified identity is refused: the job stays DONE and says why.")
        n.setWordWrap(True)
        l.addWidget(n)

    def _google_orcid(self):
        l = self.box("Google (verify your email)")
        self.g_id, self.g_secret = PLineEdit(), secret_field("client secret")
        b = PButton("Save Google settings")
        self.row(l, "Client id", self.g_id)
        self.row(l, "Client secret", self.g_secret)
        l.addWidget(b)
        b.clicked.connect(lambda: self.post_secret("/api/google_settings", {"client_id": self.g_id.text().strip(), "client_secret": self.g_secret.text().strip()}, self.g_secret, "Google settings saved"))
        l = self.box("ORCID (your own ORCID API client)")
        self.o_id, self.o_secret, self.o_red = PLineEdit(), secret_field("client secret"), PLineEdit()
        self.o_red.setPlaceholderText("https://127.0.0.1/PTorrent")
        b = PButton("Save ORCID settings")
        self.row(l, "Client id", self.o_id)
        self.row(l, "Client secret", self.o_secret)
        self.row(l, "Redirect address", self.o_red)
        l.addWidget(b)
        n = PLabel("Register a free Public API client at orcid.org ▸ Developer tools, with the redirect address typed exactly as above. The secret is stored only on this device (mode 600), never shown again, never sent to peers, never written to the custody chain.")
        n.setWordWrap(True)
        l.addWidget(n)
        b.clicked.connect(lambda: self.post_secret("/api/orcid_settings", {"client_id": self.o_id.text().strip(), "client_secret": self.o_secret.text().strip(), "redirect_uri": self.o_red.text().strip()}, self.o_secret, "ORCID settings saved on this device"))

    def _wikimedia(self):
        l = self.box("Wikimedia login (a higher rate limit for Wikipedia downloads)")
        self.wm_text = PLabel("")
        self.wm_text.setWordWrap(True)
        l.addWidget(self.wm_text)
        self.wm_on = PCheckBox("Sign in to Wikipedia")
        self.wm_method = PComboBox()
        self.wm_method.addItem("OAuth 2 (recommended)", "oauth2")
        self.wm_method.addItem("Bot password", "bot_password")
        self.wm_proj, self.wm_cid, self.wm_sec = PLineEdit(), PLineEdit(), secret_field("client secret")
        self.wm_bu, self.wm_bp = PLineEdit(), secret_field("bot password")
        l.addWidget(self.wm_on)
        for label, w in (("Method", self.wm_method), ("Applicable project", self.wm_proj), ("OAuth client id", self.wm_cid), ("OAuth client secret", self.wm_sec), ("Bot user", self.wm_bu), ("Bot password", self.wm_bp)):
            self.row(l, label, w)
        r = PHBoxLayout()
        self.b_wm_save, self.b_wm_test, self.b_wm_forget = PButton("Save Wikimedia login"), PButton("Test it now"), PButton("Forget it")
        for b in (self.b_wm_save, self.b_wm_test, self.b_wm_forget):
            r.addWidget(b)
        r.addStretch(1)
        l.addLayout(r)
        self.b_wm_save.clicked.connect(self.save_wm)
        self.b_wm_test.clicked.connect(lambda: self.call(lambda: self.daemon.post("/api/wikimedia_login_test", {}), lambda r: self.say(f"Wikimedia: {r.get('note') if r.get('ok') else r.get('error')}", not r.get("ok")), "Wikimedia"))
        self.b_wm_forget.clicked.connect(lambda: self.act(lambda: self.daemon.delete("/api/wikimedia_login"), "Wikimedia login forgotten", "Wikimedia", then=lambda _r: self.refresh()))

    def _folders(self):
        l = self.box("Folders (kept by this device's engine)")
        self.fd_pt, self.fd_seeds = PLineEdit(), PLineEdit()
        self.fd_mk = PCheckBox("create a folder that does not exist")
        self.b_fd = PButton("Save folders")
        b_pick1, b_pick2 = PButton("…"), PButton("…")
        self.row(l, ".ptorrent files", self.fd_pt, b_pick1)
        self.row(l, "Seeds", self.fd_seeds, b_pick2)
        self.row(l, "", self.fd_mk, self.b_fd)
        b_pick1.clicked.connect(lambda: self._pick(self.fd_pt))
        b_pick2.clicked.connect(lambda: self._pick(self.fd_seeds))
        self.b_fd.clicked.connect(self.save_folders)

    def _jurisdiction(self):
        l = self.box("Jurisdiction (where this machine is, and the rules for crossing borders)")
        self.country = PComboBox()
        self.country.addItem("— unknown (restricted seeds are held for review) —", "")
        for c, n in country_list():
            self.country.addItem(f"{flag_of(c)}  {n}", c)
        self.row(l, "This machine is in", self.country)
        self.jr_view = Detail()
        self.jr_view.setMaximumHeight(130)
        l.addWidget(self.jr_view)
        self.pack = PPlainTextEdit()
        self.pack.setPlaceholderText("paste a jurisdiction rules pack (JSON) here, or choose a file")
        self.pack.setMaximumHeight(100)
        l.addWidget(self.pack)
        r = PHBoxLayout()
        self.b_pack_file, self.b_pack_go = PButton("Choose a pack file…"), PButton("Import and activate")
        r.addWidget(self.b_pack_file)
        r.addWidget(self.b_pack_go)
        r.addStretch(1)
        l.addLayout(r)
        n = PLabel("Only a REVIEWED rule (a named reviewer and a date) can allow anything; an unreviewed rule can only hold or refuse. A pack is never overwritten: a changed pack needs a new version.")
        n.setWordWrap(True)
        l.addWidget(n)
        self.country.activated.connect(lambda _i: self.act(lambda: self.daemon.rpc("config_set", patch={"node.country": self.country.currentData()}),
                                                          f"this machine is in {self.country.currentData()}" if self.country.currentData() else "location cleared", "location"))
        self.b_pack_file.clicked.connect(self.pick_pack)
        self.b_pack_go.clicked.connect(self.import_pack)

    def _mail(self):
        l = self.box("Mail (introductions and email verification)")
        self.mail = Detail()
        self.mail.setMaximumHeight(110)
        l.addWidget(self.mail)

    def _config(self):
        l = self.box("Engine config (config / config_set)")
        self.cfg = PPlainTextEdit()
        self.cfg.setMinimumHeight(110)
        l.addWidget(self.cfg)
        self.b_cfg = PButton("Apply (config_set)")
        l.addWidget(self.b_cfg)
        self.b_cfg.clicked.connect(self.apply_config)

    # ── load ──
    def refresh(self):
        d = self.daemon

        def fetch():
            def g(f):
                try:
                    return f()
                except Exception:
                    return None
            return {"stg": g(lambda: d.get("/api/settings_file")) or {}, "google": g(lambda: d.get("/api/google_settings")) or {}, "orcid": g(lambda: d.get("/api/orcid_settings")) or {},
                    "wm": g(lambda: d.get("/api/wikimedia_login")) or {}, "dl": g(lambda: d.get("/api/downloads_status")) or {}, "jr": g(lambda: d.rpc("jurisdiction_rules")) or {},
                    "intro": g(lambda: d.get("/api/introductions_api")) or {}, "cfg": g(lambda: d.rpc("config")) or {}}
        self.call(fetch, self._show, "settings")

    def _show(self, s):
        self.loaded = s
        stg = s["stg"]
        self.theme.setCurrentIndex(max(0, self.theme.findData(stg.get("theme") or "red-blue")))
        self.passive.setValue(round((stg.get("presence_passive_after_s") or 300) / 60))
        self.offline.setValue(round((stg.get("presence_offline_after_s") or 300) / 60))
        self.auto.setChecked(stg.get("auto_seed") is True)
        g, o, wm = s["google"], s["orcid"], s["wm"]
        self.g_id.setText(g.get("client_id", ""))
        self.g_secret.setPlaceholderText("set (leave blank to keep)" if g.get("secret_set") else "client secret")
        self.o_id.setText(o.get("client_id", ""))
        self.o_secret.setPlaceholderText("set (leave blank to keep)" if o.get("secret_set") else "client secret")
        self.o_red.setText(o.get("redirect_uri", ""))
        x = wm.get("explanation") or {}
        self.wm_text.setText(" ".join(filter(None, (x.get("why"), x.get("scope"), x.get("which"), x.get("account")))) or "")
        self.wm_on.setChecked(wm.get("enabled") is True)
        self.wm_method.setCurrentIndex(max(0, self.wm_method.findData(wm.get("method") or "oauth2")))
        self.wm_proj.setText(wm.get("project") or "en.wikipedia.org")
        self.wm_cid.setText(wm.get("client_id", ""))
        self.wm_bu.setText(wm.get("bot_user", ""))
        self.wm_sec.setPlaceholderText("set (leave blank to keep)" if wm.get("secret_set") else "client secret")
        self.wm_bp.setPlaceholderText("set (leave blank to keep)" if wm.get("bot_password_set") else "bot password")
        dl = s["dl"]
        self.fd_pt.setText(dl.get("default", ""))
        self.fd_seeds.setText(dl.get("seeds", ""))
        jr = s["jr"]
        self.country.setCurrentIndex(max(0, self.country.findData(jr.get("node_country") or "")))
        a = jr.get("active") or {}
        self.jr_view.setHtml(kv_html([("Rules pack", a.get("version")), ("Rules", f"{a.get('rules', 0)} ({a.get('reviewed_rules', 0)} reviewed, {a.get('unreviewed_rules', 0)} not yet)"), ("Maintainer", a.get("maintainer")), ("Updated", a.get("updated"))]))
        m = (s["intro"] or {}).get("mail") or {}
        self.mail.setHtml(kv_html([("Mailer ready", "yes" if m.get("ready") else "NO"), ("PHP", m.get("php")), ("sendmail", m.get("sendmail")), ("From address set", "yes" if m.get("from_set") else "no (PTOL_MAIL_FROM)"), ("Problems", "; ".join(m.get("problems") or []) or "none")]))
        self.cfg.setPlainText(json.dumps(s["cfg"], indent=2))

    # ── actions ──
    def set_theme(self, name):
        self.face.apply_theme(name)
        self.save_setting({"theme": name}, f"theme: {THEME_LABELS.get(name, name)}")

    def save_setting(self, patch, ok_msg):
        self.act(lambda: self.daemon.post("/api/settings_file", patch), ok_msg, "settings")

    def reset_settings(self):
        if widgets.D.confirm(self, "Reset", "Reset the display and presence settings to the defaults?"):
            self.act(lambda: self.daemon.post("/api/settings_file", {"reset": True}), "settings reset to the defaults", "settings", then=lambda s: (self.face.apply_theme(s.get("theme", "red-blue")), self.refresh()))

    def post_secret(self, path, body, secret_box, ok_msg):
        self.act(lambda: self.daemon.post(path, body), ok_msg, "save", then=lambda _r: (secret_box.clear(), self.refresh()))

    def save_wm(self):
        body = {"enabled": self.wm_on.isChecked(), "method": self.wm_method.currentData(), "project": self.wm_proj.text().strip(), "client_id": self.wm_cid.text().strip(),
                "client_secret": self.wm_sec.text().strip(), "bot_user": self.wm_bu.text().strip(), "bot_password": self.wm_bp.text().strip()}
        self.act(lambda: self.daemon.post("/api/wikimedia_login", body), "Wikimedia login saved and ON: Wikipedia downloads sign in" if body["enabled"] else "Wikimedia login saved (off)", "Wikimedia",
                 then=lambda _r: (self.wm_sec.clear(), self.wm_bp.clear(), self.refresh()))

    def _pick(self, edit):
        d = widgets.D.choose_dir(self, "Folder", edit.text())
        if d:
            edit.setText(d)

    def save_folders(self):
        create, dl = self.fd_mk.isChecked(), self.loaded.get("dl", {})
        pt, sd = self.fd_pt.text().strip(), self.fd_seeds.text().strip()

        def go():
            if pt != dl.get("default"):
                self.daemon.post("/api/downloads_status", {"default": pt, "create": create})
            if sd != dl.get("seeds"):
                self.daemon.post("/api/downloads_status", {"seeds": sd, "create": create})
        self.act(go, "folders saved on this device's engine", "folders", then=lambda _r: (self.face.reload_downloads(), self.refresh()))

    def pick_pack(self):
        p = widgets.D.open_file(self, "Jurisdiction rules pack", "", "JSON (*.json)")
        if p:
            with open(p, encoding="utf-8") as f:
                self.pack.setPlainText(f.read())

    def import_pack(self):
        try:
            pack = json.loads(self.pack.toPlainText())
        except ValueError as ex:
            self.say(f"not JSON: {ex}", True)
            return
        self.act(lambda: self.daemon.rpc("jurisdiction_import", pack=pack, activate=True), "rules pack imported and active", "jurisdiction", then=lambda _r: self.refresh())

    def apply_config(self):
        try:
            patch = json.loads(self.cfg.toPlainText())
        except ValueError as ex:
            self.say(f"not JSON: {ex}", True)
            return
        self.act(lambda: self.daemon.rpc("config_set", patch=patch), "config applied", "config", then=lambda _r: self.refresh())
