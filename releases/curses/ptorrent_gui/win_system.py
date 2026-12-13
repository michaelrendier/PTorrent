"""System windows: Settings and Help. The MAP is the web page (``app.js`` PAGES.settings; ``help.js``) and the daemon's API behind them (``settings_file``, ``downloads_status``, ``orcid_settings``,
``config`` / ``config_set``, ``jurisdiction_rules``). The console's own preferences (theme, quit confirmation, alarms) live in ``~/.config/ptorrent/gui.json`` (``config.py``).
"""
from __future__ import annotations

import json

from . import config as C
from .common import theme
from .forms import Field, FormScreen, section
from .ui import TextScreen


class SettingsWindow(FormScreen):
    title = "Settings"
    help_text = ["Console: how THIS terminal looks and behaves (kept in ~/.config/ptorrent/gui.json). Daemon: the settings the web page's Settings page shows (kept by the daemon, in ~/.ptorrent).",
                 "Folders, the ORCID API client, where this machine is (for border rules) and the raw engine config are the daemon's. Wikimedia and Google sign-in are set up in the web face."]

    def fetch(self, d):
        def g(path):
            try:
                return d.get(path)
            except Exception:  # noqa: BLE001
                return {}

        def r(m):
            try:
                return d.rpc(m)
            except Exception:  # noqa: BLE001
                return {}
        return {"settings": g("/api/settings_file"), "folders": g("/api/downloads_status"), "orcid": g("/api/orcid_settings"), "config": r("config"), "jur": r("jurisdiction_rules")}

    # ── console (local) ──
    def _local(self, key, v) -> None:
        C.set_(self.app.cfg, key, v)
        try:
            C.save(self.app.cfg)
        except OSError as ex:
            self.app.flash(f"could not save the console settings: {ex}", bad=True)
            return
        if key == "display.theme":
            theme.init(v)
        if key == "display.unicode":
            from .run import unicode_ok
            self.app.unicode_ok = unicode_ok(self.app.cfg)
        self.app.flash(f"saved: {key} = {v}")
        self.app.dirty = True

    def _prefs(self, _v=None) -> None:
        from .settings import SettingsScreen
        self.app.run_modal(lambda scr: SettingsScreen(scr, self.app.cfg, None).run())

    # ── daemon ──
    def _post(self, path, body, ok) -> None:
        self.app.store.act("settings", lambda d: d.post(path, body), ok, then=lambda _r: setattr(self, "stale", True))

    def _setting(self, k, v, cast=None) -> None:
        try:
            v = cast(v) if cast else v
        except ValueError:
            self.app.flash(f"{k}: {v!r} is not a number", bad=True)
            return
        self._post("/api/settings_file", {k: v}, f"saved: {k}")

    def _folder(self, k, v) -> None:
        create = self.app.ask(f"Create {v} if it does not exist?", default=True)
        self._post("/api/downloads_status", {k: v.strip(), "create": create}, f"{k} folder set: {v.strip()}")

    def _orcid(self, k, v) -> None:
        o = (self.data or {}).get("orcid") or {}
        body = {"client_id": o.get("client_id", ""), "redirect_uri": o.get("redirect_uri", "")}
        body[k] = v.strip()
        self._post("/api/orcid_settings", body, f"ORCID {k} saved")

    def _country(self, v) -> None:
        self.app.store.act("settings", lambda d: d.rpc("config_set", patch={"node.country": v.strip().upper()}),
                           f"this machine is in {v.strip().upper()}" if v.strip() else "country cleared", then=lambda _r: setattr(self, "stale", True))

    def _config(self, _v=None) -> None:
        cfg = (self.data or {}).get("config") or {}
        text = json.dumps(cfg, indent=2, ensure_ascii=False)
        out = self.app.editor(text, ".json")
        if out is None or out == text:
            return
        try:
            patch = json.loads(out)
        except ValueError as ex:
            self.app.popup("Not saved: that is not JSON", [str(ex)])
            return
        self.app.store.act("config", lambda d: d.rpc("config_set", patch=patch), "engine config saved", then=lambda _r: setattr(self, "stale", True))

    def _reset(self, _v=None) -> None:
        if self.app.ask("Reset the daemon's display settings to their defaults?", default=False):
            self._post("/api/settings_file", {"reset": True}, "settings reset")

    def fields(self) -> list[Field]:
        D = self.data or {}
        s, f, o, cfg, jur = (D.get(k) or {} for k in ("settings", "folders", "orcid", "config", "jur"))
        disp = lambda k, dflt=None: C.get(self.app.cfg, k, dflt)
        act = (jur.get("active") or {})
        return [
            section("Console (this terminal)"),
            Field("Colour theme", "choice", lambda: disp("display.theme", "bios-blue"), lambda v: self._local("display.theme", v), choices=lambda: theme.THEME_NAMES),
            Field("Unicode glyphs", "choice", lambda: disp("display.unicode", "auto"), lambda v: self._local("display.unicode", v), choices=["auto", "on", "off"]),
            Field("Confirm before quitting", "bool", lambda: disp("display.confirm_on_quit", True), lambda v: self._local("display.confirm_on_quit", bool(v))),
            Field("Notifications, alarms and the rest…", "action", set=self._prefs, help="opens the console preferences screen"),
            section("Daemon: display and seeding"),
            Field("Web theme", "choice", lambda: s.get("theme"), lambda v: self._setting("theme", v), choices=lambda: s.get("themes") or ["red-blue"]),
            Field("Auto-seed", "bool", lambda: s.get("auto_seed"), lambda v: self._setting("auto_seed", bool(v)), help="a job that finishes starts SEEDING"),
            Field("My address", "text", lambda: s.get("my_address"), lambda v: self._setting("my_address", v.strip()), help="where friends' daemons reach yours"),
            Field("Presence: passive after (s)", "text", lambda: s.get("presence_passive_after_s"), lambda v: self._setting("presence_passive_after_s", v, int)),
            Field("Presence: offline after (s)", "text", lambda: s.get("presence_offline_after_s"), lambda v: self._setting("presence_offline_after_s", v, int)),
            Field("Reset display settings", "action", set=self._reset),
            section("Folders (kept by this device's engine)"),
            Field(".ptorrent folder", "text", lambda: f.get("default"), lambda v: self._folder("default", v)),
            Field("Seeds folder", "text", lambda: f.get("seeds"), lambda v: self._folder("seeds", v)),
            section("ORCID (your own ORCID API client: orcid.org ▸ Developer tools)"),
            Field("Client id", "text", lambda: o.get("client_id"), lambda v: self._orcid("client_id", v)),
            Field("Client secret", "secret", lambda: o.get("secret_set"), lambda v: self._orcid("client_secret", v)),
            Field("Redirect address", "text", lambda: o.get("redirect_uri"), lambda v: self._orcid("redirect_uri", v)),
            section("Jurisdiction (where this machine is, for border rules)"),
            Field("This machine's country (ISO code)", "text", lambda: cfg.get("node.country") or jur.get("node_country"), self._country),
            Field("Rules pack", "ro", lambda: f"{act.get('version')} · {act.get('rules')} rules, {act.get('reviewed_rules')} reviewed" + ("  (baseline: only restricts; NOT legal advice)" if jur.get("baseline") else "")),
            section("Engine config (config / config_set)"),
            Field("Edit the raw config in your editor…", "action", set=self._config),
            section("Set up in the web face"),
            Field("Wikimedia login, Google email verification, API keys", "ro", lambda: "open the PTorrent web page ▸ Settings"),
        ]


HELP = [
    ("Getting started with PTorrent", [
        "PTorrent finds, fetches, evaluates and shares research datasets directly between researchers. There is no central server and no account: your ORCID is your identity, and everything stays on this computer (~/.ptorrent) unless you share it.",
        "This terminal is one face over the ptorrentd daemon (the others are the web page, the Linux desktop and Android). The daemon keeps running when you quit.",
    ]),
    ("The five-minute start", [
        "1. Tell it who you are: Profile (name and at least one email), then Users & identity to sign in with ORCID.",
        "2. Say where files go: Settings ▸ Folders (the .ptorrent folder and the seeds folder).",
        "3. Add a job: in Create / edit, c builds a .ptorrent with the form; a adds a file you already have. A new job waits in the queue; nothing is fetched until you start it.",
        "4. Start it: Jobs, put the cursor on it, s. Enter opens it; Left comes back to the same row.",
        "5. Share it (optional): Seeding, s chooses off / anon / identified. Restricted seeds need an access grant first.",
    ]),
    ("Moving around (like lynx)", [
        "Down / Up: next / previous item.  Right or Enter: open it.  Left: back, to the same item and place.  Space, +, ^F / b, -, ^B: page down / up.  ) / ( : half page.  ^A / ^E, Home / End: first / last.",
        "/ finds, n and N go to the next / previous match.  t tags the item (then s, p, a, x act on all tagged).  r reloads a window from the daemon.",
        "g goes to any window; 1-9 pick one by number; Backspace shows where you have been; ? is help; k is the key map of this window; = is info about the item; F1 is the menu; q quits (the daemon keeps running); Q quits at once.",
        "The mouse is never used, so your terminal's own text selection keeps working. Everything is on the keyboard.",
    ]),
    ("What the words mean", [
        ".ptorrent: a small JSON text file describing one job.  Job: one .ptorrent being worked on (QUEUED, PREFLIGHT, RUNNING, PAUSED, DONE, SEEDING, ERROR, BLOCKED).",
        "Seed: the file(s) a job names, held in your seeds folder, which you may offer to others.  Evaluate in situ: run a calculation on each record as it streams past, keep only the result, discard the data.",
        "ORCID: your free, permanent researcher ID; 'verified' means you proved you own it by signing in at orcid.org.  Custody chain: the numbered, linked record of every action; if an old entry is changed it shows INVALID.",
        "TLP: how widely a seed may be shared. CLEAR (anyone), GREEN (verified researchers), AMBER (only with a grant from the owner), AMBER+STRICT (grant per request, cannot be passed on), RED (named people only).",
        "Phonebook: the directory of where datasets live.  Grant: the owner's recorded yes to an access request.",
    ]),
    ("Your privacy, in plain terms", [
        "Your profile, keys and settings live in ~/.ptorrent on this computer. The daemon listens on 127.0.0.1 only. Contact details are never public: someone with a verified ORCID sees one only if you ticked 'shared'.",
        "Introductions: when a researcher downloads a seed from another researcher, both can get one email introducing them, to encourage collaboration. Encrypted seeds are sealed as <name>.ptenc with your passphrase (AES-256-GCM); there is no way to recover a lost passphrase.",
    ]),
    ("When something fails", [
        "A failure is never hidden: the status row (second from the bottom) says what failed and why, the Log window keeps the daemon's events with their payloads, and a job's error is on its card.",
        "If the daemon is not running, start the terminal again and answer the question it asks, or: systemctl --user start ptorrentd.",
    ]),
]


class HelpWindow(TextScreen):
    def __init__(self, app):
        lines = []
        for head, body in HELP:
            lines += [head.upper(), ""] + [ln for para in body for ln in (para, "")]
        super().__init__(app, "Help", lines)
