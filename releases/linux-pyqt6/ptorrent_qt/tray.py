"""The system-tray icon: the daemon's longevity. Closing the window only hides it; the daemon and the seeds go on. Only the tray's
Exit stops the daemon (after a question that says how many seeds are being served)."""
import sys

from . import daemonctl
from .client import Call
from .qt import PApplication, PMenu, PMessageBox, PSystemTrayIcon, QObject, QColor, QPixmap, QIcon, QPainter, Qt


def make_icon():
    """The Ptolemy mark drawn in code (blue circle O, red line I), so there is no image file to ship."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor("#0000ff")); p.setBrush(Qt.BrushStyle.NoBrush)
    pen = p.pen(); pen.setWidth(7); p.setPen(pen); p.drawEllipse(10, 10, 44, 44)
    pen = p.pen(); pen.setColor(QColor("#ff0000")); pen.setWidth(6); p.setPen(pen); p.drawLine(32, 2, 32, 62)
    p.end()
    return QIcon(pm)


def available():
    return PSystemTrayIcon.isSystemTrayAvailable()


class TrayController(QObject):
    """Owns the tray icon for one face. ``stopper`` (default :func:`daemonctl.stop`) and ``ask`` are injectable for tests."""

    def __init__(self, face, app=None, stopper=None, ask=None):
        super().__init__(face)
        self.face, self.app = face, app or PApplication.instance()
        self.stopper = stopper or daemonctl.stop
        self.ask = ask or self._ask
        self.seeding = self.total = 0
        self.last = {}
        self.icon = PSystemTrayIcon(make_icon(), self)
        self.menu = PMenu()
        self.act_open = self.menu.addAction("Open PTorrent")
        self.act_status = self.menu.addAction("…")
        self.act_status.setEnabled(False)
        self.menu.addSeparator()
        self.act_pause = self.menu.addAction("Pause all")
        self.act_resume = self.menu.addAction("Resume all")
        self.menu.addSeparator()
        self.act_exit = self.menu.addAction("Exit PTorrent (stops the daemon and seeding)")
        self.act_open.triggered.connect(self.show_face)
        self.act_pause.triggered.connect(lambda: Call(lambda: face.daemon.rpc("pause_all"), None, lambda m: face.say(m, True), group=face.calls))
        self.act_resume.triggered.connect(lambda: Call(lambda: face.daemon.rpc("resume_all"), None, lambda m: face.say(m, True), group=face.calls))
        self.act_exit.triggered.connect(self.exit_all)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(lambda r: self.show_face() if r == PSystemTrayIcon.ActivationReason.Trigger else None)
        face.hide_on_close = True
        if self.app:
            self.app.setQuitOnLastWindowClosed(False)
        face.events.snapshot.connect(self.on_snapshot)
        self.icon.setToolTip("PTorrent")
        self.icon.show()

    def notices(self, jobs):
        """[(title, text)] for jobs that changed to DONE, SEEDING or ERROR since the last snapshot (the first snapshot announces nothing)."""
        out = []
        if self.last:
            for j in jobs:
                was, now = self.last.get(j.get("id")), j.get("status")
                if was and was != now and now in ("DONE", "ERROR", "BLOCKED") and was in ("RUNNING", "PREFLIGHT", "PAUSED", "QUEUED"):
                    out.append((f"PTorrent: {now.lower()}", f"{j.get('name')}" + (f"\n{j['error'].splitlines()[0][:160]}" if now != "DONE" and j.get("error") else "")))
        self.last = {j.get("id"): j.get("status") for j in jobs if j.get("id")}
        return out

    def on_snapshot(self, snap):
        jobs = snap.get("jobs", [])
        for title, text in self.notices(jobs):
            self.icon.showMessage(title, text)
        self.total, self.seeding = len(jobs), sum(1 for j in jobs if j.get("status") == "SEEDING")
        self.act_status.setText(f"{self.seeding} seeding · {self.total} jobs")
        self.icon.setToolTip(f"PTorrent: {self.seeding} seeding, {self.total} jobs")

    def show_face(self):
        self.face.show(); self.face.raise_(); self.face.activateWindow()

    def _ask(self, text):
        return PMessageBox.question(None, "Exit PTorrent", text) == PMessageBox.StandardButton.Yes

    def exit_all(self):
        if not self.ask(f"Exit PTorrent?\n\nThe daemon will stop, so the {self.seeding} seed(s) being served stop with it.\nClosing the window instead keeps them running."):
            return False
        ok, msg = self.stopper()
        if not ok:
            self.face.say(msg, True)
            if not self.ask(f"{msg}\n\nClose the tray and the window anyway (the daemon stays running)?"):
                return False
        self.face.hide_on_close = False
        self.face.close()
        self.icon.hide()
        if self.app:
            self.app.quit()
        return True
