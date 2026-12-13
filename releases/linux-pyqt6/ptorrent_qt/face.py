"""The PTorrent Face: one widget holding the whole app. Standalone it sits in a plain window (``__main__``); in PtolemyDesktop
``PtolBus.launch(PTorrentFace)`` puts it in a PWindow. The PGui contract is met here: ``_ptol_thread`` (the event reader, stopped by
``quit()``) and ``_ptol_timers`` (the 30 s files check) are what minimize suspends and restore resumes, ``parent=`` is accepted."""
from .client import Call, Daemon, EventThread
from .jobs import JobsPage
from . import theme
from .qt import PLabel, PStatusBar, PVBoxLayout, PWidget, QTimer
from .wizard import SetupWizard, needs_wizard


class PTorrentFace(PWidget):
    def __init__(self, parent=None, daemon=None, theme_name="red-blue", first_run=True):
        super().__init__(parent)
        self.daemon = daemon or Daemon()
        self.t = theme.THEMES.get(theme_name, theme.RED_BLUE)
        self.setStyleSheet(theme.stylesheet(self.t))
        self.setWindowTitle("PTorrent")
        self.resize(1100, 640)
        lay = PVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.status = PStatusBar()
        self.jobs = JobsPage(self.daemon, None, self.t, self.say)
        lay.addWidget(self.jobs, 1)
        lay.addWidget(self.status)
        self.link = PLabel("connecting…")
        self.status.addPermanentWidget(self.link)
        self._ptol_thread = self.events = EventThread(self.daemon, self)
        self.jobs.events = self.events
        self.events.snapshot.connect(self.jobs.set_snapshot)
        self.events.downloads.connect(self.jobs.set_downloads)
        self.events.connected.connect(self._link)
        self._first_run, self._asked = first_run, False
        self.hide_on_close = False       # set by the tray: closing the window hides it and the daemon (and the seeds) go on
        self._ptol_timers = []
        self._ptol_id = None
        self._ptol_bus = None

    def ptol_start(self):
        self.events.start()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self.events.isRunning():
            self.events.start()

    def closeEvent(self, ev):
        if self.hide_on_close:
            ev.ignore()
            self.hide()
            return
        self.events.quit()
        self.events.wait(5000)
        super().closeEvent(ev)

    def say(self, msg, bad=False):
        self.status.showMessage(("⚠ " if bad else "") + msg, 8000)

    def _link(self, ok, text):
        self.link.setText(("● " + text) if ok else ("○ " + text))
        if ok and self._first_run and not self._asked:
            self._asked = True
            Call(lambda: (self.daemon.get("/api/wizard_api"), self.daemon.get("/api/downloads_status")), self._maybe_wizard, lambda m: self.say(m, True))

    def _maybe_wizard(self, both):
        info, dl = both
        if needs_wizard(info):
            SetupWizard(self.daemon, info, dl, self).exec()
