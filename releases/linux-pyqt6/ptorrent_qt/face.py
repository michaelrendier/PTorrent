"""The PTorrent Face: one widget holding the whole app: sidebar, pages, menus, presence light. Standalone it sits in a plain window (``__main__``); in
PtolemyDesktop ``PtolBus.launch(PTorrentFace)`` puts it in a PWindow. PGui contract: ``_ptol_thread`` (the event reader, stopped by ``quit()``) and
``_ptol_timers`` (heartbeat, files check) are what minimize suspends and restore resumes; ``parent=`` is accepted.

The face owns the data (one snapshot, events folded in) and hands it to the pages; a page never talks to the event stream itself."""
import time

from . import theme as themes
from . import widgets
from .cards import CARD_QSS, Card, CardStack
from .client import Call, CallGroup, Daemon, EventThread
from .editor import EditorPage
from .friends import FriendsPage
from .helpwin import PAGE_HELP, HelpPage
from .jobs import JobsPage
from .log import LogPage
from .phonebook import PhonebookPage
from .profile import ProfilePage
from .qt import (PButton, PHBoxLayout, PLabel, PListWidget, PListWidgetItem, PPlainMenuBar, PSplitter, PStatusBar, PVBoxLayout, PWidget, QKeySequence, QShortcut, QTimer, Qt)
from .requests import RequestsPage
from .seeding import SeedingPage
from .settings import SettingsPage
from .users import UsersPage
from .custody import CustodyPage
from .wizard import SetupWizard, needs_wizard

PAGES = [("Jobs", JobsPage), ("Seeding", SeedingPage), ("Phonebook", PhonebookPage), ("Custody", CustodyPage), ("Requests", RequestsPage), ("Friends", FriendsPage),
         ("Users", UsersPage), ("Profile", ProfilePage), ("Create / edit", EditorPage), ("Settings", SettingsPage), ("Log", LogPage), ("Help", HelpPage)]
LIGHT = {"green": "#7ad37a", "yellow": "#f2c14e", "red": "#ff5252"}
HEARTBEAT_S = 30
FILES_S = 30


class PTorrentFace(PWidget):
    def __init__(self, parent=None, daemon=None, theme_name="red-blue", first_run=True):
        super().__init__(parent)
        self.daemon = daemon or Daemon()
        self.theme_name = theme_name if theme_name in themes.THEMES else "red-blue"
        self.t = themes.THEMES[self.theme_name]
        self.setWindowTitle("PTorrent")
        self.resize(1200, 720)
        self.closing = False
        self.calls = CallGroup()          # this window's calls in flight: drained by shutdown(), never shared with another window
        self.hide_on_close = False       # set by the tray: closing the window hides it and the daemon (and the seeds) go on
        self.profile_name = ""
        self.snap, self.dl = {}, {}
        self._first_run, self._asked = first_run, False
        self.last_input = time.monotonic()
        self._unread = self._incoming = 0
        root = PVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.menubar = PPlainMenuBar()
        root.addWidget(self.menubar)
        split = PSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)
        self.nav = PListWidget()
        self.nav.setMaximumWidth(190)
        self.cards = CardStack()
        split.addWidget(self.nav)
        split.addWidget(self.cards)
        split.setStretchFactor(1, 1)
        self.pages, self.roots = {}, {}
        for name, cls in PAGES:
            page = cls(self)
            self.pages[name] = page
            card = Card(name, page, (PAGE_HELP.get(name, "").split(". ")[0])[:110])
            card._root = True                                  # a sidebar window is kept when another is chosen, so its state survives
            self.roots[name] = card
            PListWidgetItem(name, self.nav)
        self.nav.setCurrentRow(0)
        self.cards.set_root(self.roots["Jobs"])
        self.nav.currentRowChanged.connect(self.show_page_index)
        for key in ("Alt+Left", "Esc"):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(self.back)
        self.status = PStatusBar()
        root.addWidget(self.status)
        self.link = PLabel("connecting…")
        self.marks = PLabel("")
        self.light = PButton("● OFFLINE")
        self.light.setFlat(True)
        self.light.setToolTip("Presence. Click to change: red OFFLINE, yellow PASSIVE, green ONLINE, then automatic. Automatic: green while this window is in use, yellow while open but not in use, red once the app has been closed for a while.")
        for w in (self.marks, self.light, self.link):
            self.status.addPermanentWidget(w)
        self.light.clicked.connect(self.cycle_presence)
        # data: one reader thread (PGui: stopped on minimize), two timers
        self._ptol_thread = self.events = EventThread(self.daemon, self)
        self.events.snapshot.connect(self.on_snapshot)
        self.events.downloads.connect(self.on_downloads)
        self.events.event.connect(self.on_event)
        self.events.connected.connect(self._link)
        self.beat = QTimer(self)
        self.beat.timeout.connect(self.heartbeat)
        self.files = QTimer(self)
        self.files.timeout.connect(self.reload_downloads)
        self._ptol_timers = [self.beat, self.files]
        self._ptol_id = None
        self._ptol_bus = None
        self.build_menus()
        self.apply_theme(self.theme_name)

    # ── navigation ──
    def show_page(self, name):
        self.nav.setCurrentRow([n for n, _ in PAGES].index(name))

    def show_page_index(self, i):
        """Choosing a window in the sidebar starts a fresh stack at that window (the cards laid on the old one are closed)."""
        if i < 0:
            return
        name = PAGES[i][0]
        self.cards.set_root(self.roots[name])
        page = self.pages[name]
        page.refresh()
        if name == "Log":
            page.redraw()
        self.say(PAGE_HELP.get(name, ""))
        if hasattr(page, "on_snapshot") and self.snap:
            page.on_snapshot(self.snap)

    def current_page(self):
        return self.pages[PAGES[max(0, self.nav.currentRow())][0]]

    def push_card(self, card):
        """Lay a detail card on top of the current one; Back (Esc, Alt+Left, the button) returns to what was under it."""
        self.cards.push(card)
        return card

    def back(self):
        return self.cards.pop()

    # ── menus and keys ──
    def build_menus(self):
        mb, jobs = self.menubar, self.pages["Jobs"]

        def add(menu, text, fn, key=None):
            a = menu.addAction(text)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _c=False: fn())
            return a
        m = mb.addMenu("&File")
        add(m, "&New .ptorrent…", self.new_ptorrent, "Ctrl+N")
        add(m, "&Open from the library…", self.open_ptorrent, "Ctrl+O")
        add(m, "Add .ptorrent as a &job…", jobs.add_job_from_file)
        add(m, "A&dopt the .ptorrent folder", jobs.adopt_folder)
        m.addSeparator()
        add(m, "Setup &wizard…", self.run_wizard)
        add(m, "&Close window (the daemon keeps running)", self.close, "Ctrl+W")
        m = mb.addMenu("&Job")
        sel = lambda f: (lambda: f(jobs.selected()) if jobs.selected() else self.say("select a job first", True))  # noqa: E731
        add(m, "&Start…", sel(jobs.start_job), "S")
        add(m, "&Pause / Resume", sel(jobs.pause_resume), "Space")
        add(m, "S&top (abort)", sel(jobs.abort), "Del")
        add(m, "S&eed / Stop seeding", sel(jobs.seed_toggle))
        m.addSeparator()
        add(m, "&Encrypt seed…", sel(lambda j: jobs.crypt(j, "encrypt")))
        add(m, "&Decrypt seed…", sel(lambda j: jobs.crypt(j, "decrypt")))
        add(m, "&Move seed…", sel(jobs.move_seed))
        add(m, "Set &location…", jobs.locate_selected)
        add(m, "&Remove from queue…", sel(jobs.remove))
        m.addSeparator()
        add(m, "Pause &all", lambda: jobs.act(lambda: self.daemon.rpc("pause_all"), "all paused", "pause"))
        add(m, "Resume a&ll", lambda: jobs.act(lambda: self.daemon.rpc("resume_all"), "all resumed", "resume"))
        m = mb.addMenu("&View")
        tm = m.addMenu("&Theme")
        for k, label in (("red-blue", "Red & Blue"), ("darker-blue", "Darker Blue"), ("darker-red", "Darker Red"), ("light", "Light")):
            add(tm, label, lambda k=k: self.pick_theme(k))
        add(m, "Details &panel", lambda: jobs.insp.setVisible(not jobs.insp.isVisible()), "Ctrl+I")
        add(m, "&Search jobs", lambda: (self.show_page("Jobs"), jobs.q.setFocus()), "Ctrl+F")
        m = mb.addMenu("&Help")
        add(m, "&Help", lambda: self.show_page("Help"), "F1")
        add(m, "&About", lambda: widgets.D.info(self, "About PTorrent", "PTorrent: find, fetch, evaluate and share research datasets between researchers.\nThis window is the Linux PyQt6 face over the ptorrentd daemon.\nGPL v3 (PyQt6); core LGPL-3.0-or-later."))

    def new_ptorrent(self):
        self.show_page("Create / edit")
        self.pages["Create / edit"].new()

    def open_ptorrent(self):
        self.show_page("Create / edit")

    def pick_theme(self, name):
        self.apply_theme(name)
        self.call(lambda: self.daemon.post("/api/settings_file", {"theme": name}), None, "theme")

    def apply_theme(self, name):
        self.theme_name = name if name in themes.THEMES else "red-blue"
        self.t = themes.THEMES[self.theme_name]
        self.setStyleSheet(themes.stylesheet(self.t) + CARD_QSS.format(**self.t))
        jobs = self.pages.get("Jobs")
        if jobs:
            jobs.theme = self.t
            jobs._fill()

    def call(self, fn, ok=None, label=""):
        return Call(fn, ok, lambda m: self.say(f"{label + ': ' if label else ''}{m}", True), group=self.calls)

    # ── life cycle ──
    def ptol_start(self):
        self.events.start()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self.events.isRunning():
            self.events.start()
        for t, ms in ((self.beat, HEARTBEAT_S * 1000), (self.files, FILES_S * 1000)):
            if not t.isActive():
                t.start(ms)
        self.heartbeat()

    def closeEvent(self, ev):
        if self.hide_on_close:
            ev.ignore()
            self.hide()
            return
        self.shutdown()
        super().closeEvent(ev)

    def shutdown(self, timeout_ms=15000):
        """Stop everything this window runs, gracefully and in order, before anything is destroyed: every timer, the cards (a chat's poll), the event reader, and every
        call in flight. Safe to call twice. Returns True when every thread really ended. New calls are refused from here on."""
        self.closing = True
        for t in self.findChildren(QTimer):
            t.stop()
        for c in list(self.cards.cards):
            if not getattr(c, "_root", False):
                c.closed()
        stopped = self.events.stop_and_wait(min(timeout_ms, 12000))
        self.calls.close()
        drained = self.calls.drain(timeout_ms)
        return bool(stopped and drained)

    def eventFilter(self, obj, ev):
        if ev.type() in (ev.Type.MouseButtonPress, ev.Type.KeyPress, ev.Type.Wheel, ev.Type.MouseMove):
            self.last_input = time.monotonic()
        return False

    # ── data in ──
    def refresh_now(self):
        self.events.refresh()
        self.reload_downloads()

    def reload_downloads(self):
        self.call(lambda: self.daemon.get("/api/downloads_status"), self.on_downloads, "")

    def on_snapshot(self, snap):
        self.snap = snap
        for p in self.pages.values():
            if p is self.current_page() or isinstance(p, (JobsPage,)):
                p.on_snapshot(snap)
        top = self.cards.top
        if top is not None and top is not self.roots.get(PAGES[max(0, self.nav.currentRow())][0]) and hasattr(top, "on_snapshot"):
            top.on_snapshot(snap)             # a detail card stays live

    def on_downloads(self, d):
        self.dl = d
        self.pages["Jobs"].set_downloads(d)
        top = self.cards.top
        if top is not None and hasattr(top, "refresh") and top.__class__.__name__ == "JobCard":
            top.refresh()

    def on_event(self, ev):
        self.pages["Log"].add(ev)
        if self.current_page() is self.pages["Log"]:
            self.pages["Log"].redraw()

    def _link(self, ok, text):
        self.link.setText(("● " + text) if ok else ("○ " + text))
        if ok:
            self.reload_downloads()
            self.call(lambda: self.daemon.get("/api/profile"), lambda d: setattr(self, "profile_name", d.get("name", "")), "")
        if ok and self._first_run and not self._asked:
            self._asked = True
            Call(lambda: (self.daemon.get("/api/wizard_api"), self.daemon.get("/api/downloads_status")), self._maybe_wizard, lambda m: self.say(m, True), group=self.calls)
            Call(lambda: self.daemon.get("/api/settings_file"), lambda s: self.apply_theme(s.get("theme", self.theme_name)), lambda m: None, group=self.calls)

    def _maybe_wizard(self, both):
        info, dl = both
        if needs_wizard(info):
            SetupWizard(self.daemon, info, dl, self).exec()

    def run_wizard(self):
        Call(lambda: (self.daemon.get("/api/wizard_api"), self.daemon.get("/api/downloads_status")), lambda both: SetupWizard(self.daemon, both[0], both[1], self).exec(), lambda m: self.say(m, True), group=self.calls)

    # ── presence ──
    def heartbeat(self):
        idle = int(time.monotonic() - self.last_input)
        focused = self.isActiveWindow() and self.isVisible()
        self.call(lambda: self.daemon.post("/api/presence_api", {"action": "heartbeat", "focused": focused, "idle_s": idle}), self.paint_light, "presence")
        self.call(self._marks_fetch, self.paint_marks, "")

    def _marks_fetch(self):
        out = {}
        for k, path in (("email", "/api/email_api"), ("orcid", "/api/orcid_status")):
            try:
                out[k] = self.daemon.get(path)
            except Exception:
                out[k] = None
        return out

    def paint_marks(self, m):
        parts = []
        if m.get("email") and any(r.get("verified") for r in m["email"].get("emails", [])):
            parts.append("✉ email verified")
        if m.get("orcid") and m["orcid"].get("state") == "VERIFIED":
            parts.append("iD ORCID verified")
        self.marks.setText("  ".join(parts))

    def paint_light(self, s):
        c = LIGHT.get(s.get("color"), LIGHT["red"])
        self.light.setText(f"● {s.get('label', 'OFFLINE')}" + (" (set by you)" if s.get("mode") == "manual" else ""))
        self.light.setStyleSheet(f"QPushButton {{ color: {c}; border: none; font-weight: bold; }}")

    def cycle_presence(self):
        self.call(lambda: self.daemon.post("/api/presence_api", {"action": "cycle"}), self.paint_light, "presence")

    # ── small things pages use ──
    def say(self, msg, bad=False):
        self.status.showMessage(("⚠ " if bad else "") + msg, 12000)

    def set_counts(self, unread, incoming):
        self._unread, self._incoming = unread, incoming
        n = unread + incoming
        self.nav.item([x for x, _ in PAGES].index("Friends")).setText(f"Friends ({n})" if n else "Friends")
