"""First-run setup wizard (a client of the daemon's ``wizard_api``). Three pages: this machine's role, the network (read-only Tailscale
status: installing Tailscale is a system change, so the commands are shown and never run), and the folders the installer made.
Finishing (or skipping) is recorded by the daemon in ``<engine>/profile/wizard.json``; the window opens once, not on every start."""
from .client import Call
from .qt import (PButton, PDialog, PHBoxLayout, PLabel, PLineEdit, PRadioButton, PStackedWidget, PTextBrowser, PVBoxLayout, PWidget, PCheckBox)

TS_HELP = ("Tailscale joins your devices (phone, laptop) into one private network, so a secondary device can reach this primary machine.\n"
           "It is optional. To install it on Linux (run these yourself; PTorrent never runs them):\n\n"
           "  curl -fsSL https://tailscale.com/install.sh | sh\n  sudo tailscale up")


def needs_wizard(info):
    s = (info or {}).get("state") or {}
    return not (s.get("completed") or s.get("skipped"))


class SetupWizard(PDialog):
    def __init__(self, daemon, info, downloads=None, parent=None):
        super().__init__(parent)
        self.daemon, self.info = daemon, info
        self.setWindowTitle("PTorrent setup")
        self.resize(640, 460)
        root = PVBoxLayout(self)
        self.pages = PStackedWidget()
        root.addWidget(self.pages, 1)

        p1 = PWidget()
        l1 = PVBoxLayout(p1)
        sysinfo = info.get("system", {})
        l1.addWidget(PLabel(f"<h2>Welcome</h2>This machine: <b>{sysinfo.get('hostname', '?')}</b> ({sysinfo.get('distro') or sysinfo.get('os', '?')})<br><br>Is this your main machine, or a second device that works with one you already have?"))
        self.primary = PRadioButton("This is my primary machine")
        self.secondary = PRadioButton("I already have a primary machine (this is a secondary)")
        self.primary.setChecked(True)
        self.addr = PLineEdit()
        self.addr.setPlaceholderText("address of the primary, e.g. yoga.tailnet-name.ts.net:8801")
        self.addr.setEnabled(False)
        self.secondary.toggled.connect(self.addr.setEnabled)
        for w in (self.primary, self.secondary, self.addr):
            l1.addWidget(w)
        l1.addStretch(1)
        self.pages.addWidget(p1)

        p2 = PWidget()
        l2 = PVBoxLayout(p2)
        ts = info.get("tailscale", {})
        if ts.get("installed") and ts.get("running"):
            me = ts.get("self", {})
            peers = "".join(f"<li>{p.get('short')} ({p.get('os')}) {'online' if p.get('online') else 'offline'}</li>" for p in ts.get("peers", []))
            body = f"<h2>Network</h2>Tailscale is running. This machine: <b>{me.get('name', '')}</b> ({me.get('ip4', '')}).<ul>{peers}</ul>"
        elif ts.get("installed"):
            body = f"<h2>Network</h2>Tailscale is installed but is {ts.get('state') or 'not running'}.<br><br>{TS_HELP.splitlines()[-1].strip()}"
        else:
            body = "<h2>Network</h2>Tailscale is not installed." 
        l2.addWidget(PLabel(body))
        tb = PTextBrowser()
        tb.setPlainText(TS_HELP)
        tb.setMaximumHeight(150)
        l2.addWidget(tb)
        self.listen = PCheckBox("Also answer on this machine's Tailscale address (needs a daemon restart)")
        self.listen.setChecked(bool((info.get("network") or {}).get("listen_tailscale")))
        self.listen.setEnabled(bool(ts.get("running")))
        l2.addWidget(self.listen)
        l2.addStretch(1)
        self.pages.addWidget(p2)

        p3 = PWidget()
        l3 = PVBoxLayout(p3)
        dd = (downloads or {}).get("default", "~/Downloads/PTorrent")
        l3.addWidget(PLabel(f"<h2>Folders</h2>Engine and database: <b>{info.get('engine_dir', '~/.ptorrent')}</b><br>"
                            f"Downloads and .ptorrent files: <b>{dd}</b><br>Seeds: <b>{(downloads or {}).get('seeds', dd + '/seeds')}</b><br><br>"
                            "The installer made these. You can change a job's folder later from its right-click menu.<br><br>Press Finish to start."))
        l3.addStretch(1)
        self.pages.addWidget(p3)

        row = PHBoxLayout()
        self.skip = PButton("Skip")
        self.back = PButton("Back")
        self.next = PButton("Next")
        self.msg = PLabel("")
        row.addWidget(self.msg, 1)
        for b in (self.skip, self.back, self.next):
            row.addWidget(b)
        root.addLayout(row)
        self.skip.clicked.connect(lambda: self._finish(skipped=True))
        self.back.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        self._go(0)

    def _go(self, d):
        i = self.pages.currentIndex() + d
        if d > 0 and i >= self.pages.count():
            return self._finish()
        self.pages.setCurrentIndex(max(0, i))
        last = self.pages.currentIndex() == self.pages.count() - 1
        self.back.setEnabled(self.pages.currentIndex() > 0)
        self.next.setText("Finish" if last else "Next")

    def role(self):
        return "secondary" if self.secondary.isChecked() else "primary"

    def _finish(self, skipped=False):
        dm, role, addr, listen = self.daemon, self.role(), self.addr.text().strip(), self.listen.isChecked()
        self.next.setEnabled(False)

        def go():
            if not skipped and self.listen.isEnabled():
                dm.post("/api/wizard_api", {"action": "listen", "enable": listen})
            return dm.post("/api/wizard_api", {"action": "finish", "role": role, "primary_address": addr if role == "secondary" else "", "skipped": skipped})

        def fail(m):
            self.msg.setText(m)
            self.next.setEnabled(True)
        Call(go, lambda _r: self.accept(), fail, group=getattr(self.parent(), 'calls', None))
