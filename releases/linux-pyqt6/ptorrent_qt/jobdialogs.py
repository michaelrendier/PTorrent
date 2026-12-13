"""The small dialogs the Jobs window opens: save-where, encrypt/decrypt a seed, move a seed, and the missing-seed question.

Each is a plain QDialog with a ``values()`` method and a ``problem()`` check, so the logic is testable without showing anything.
``widgets.Dialogs`` (the object ``widgets.D``) opens them; tests replace ``D`` and never see a window.
"""
from .client import Call
from .qt import (PButton, PCheckBox, PDialog, PHBoxLayout, PLabel, PLineEdit, PProgressBar, PVBoxLayout, QTimer, ECHO_HIDDEN)

MIN_PASSPHRASE = 12


def _buttons(dlg, labels):
    row = PHBoxLayout()
    row.addStretch(1)
    out = {}
    for key, text in labels:
        b = PButton(text)
        row.addWidget(b)
        out[key] = b
    return row, out


class FolderDialog(PDialog):
    """Transmission's "Save where": a folder and 'create it if missing'."""

    def __init__(self, parent, title, note="", initial=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 200)
        lay = PVBoxLayout(self)
        if note:
            n = PLabel(note)
            n.setWordWrap(True)
            lay.addWidget(n)
        lay.addWidget(PLabel("Save where"))
        self.dir = PLineEdit(initial)
        lay.addWidget(self.dir)
        self.make = PCheckBox("create the folder if it does not exist")
        lay.addWidget(self.make)
        row, b = _buttons(self, [("cancel", "Cancel"), ("ok", "OK")])
        lay.addLayout(row)
        b["cancel"].clicked.connect(self.reject)
        b["ok"].clicked.connect(self.accept)

    def values(self):
        return self.dir.text().strip(), self.make.isChecked()


class CryptDialog(PDialog):
    """Encrypt (AES-256-GCM, passphrase twice, at least 12 characters, optional removal of the plain copy) or decrypt."""

    def __init__(self, parent, mode, name, n):
        super().__init__(parent)
        self.mode = mode
        enc = mode == "encrypt"
        self.setWindowTitle("Encrypt seed" if enc else "Decrypt seed")
        self.resize(520, 300)
        lay = PVBoxLayout(self)
        t = PLabel(f"“{name}”: {n} file(s) become <name>.ptenc (AES-256-GCM, a fresh key per file, wrapped by your passphrase). Nobody can recover them without it: there is no reset. Minimum {MIN_PASSPHRASE} characters."
                   if enc else f"“{name}”: {n} encrypted file(s) are restored beside their .ptenc. A wrong passphrase changes nothing.")
        t.setWordWrap(True)
        lay.addWidget(t)
        self.pw, self.pw2 = PLineEdit(), PLineEdit()
        for e in (self.pw, self.pw2):
            e.setEchoMode(ECHO_HIDDEN)
        lay.addWidget(PLabel("Passphrase"))
        lay.addWidget(self.pw)
        self.remove_plain = PCheckBox("remove the plain copies after a verified round trip")
        if enc:
            lay.addWidget(PLabel("Repeat passphrase"))
            lay.addWidget(self.pw2)
            lay.addWidget(self.remove_plain)
        self.msg = PLabel("")
        lay.addWidget(self.msg)
        row, b = _buttons(self, [("cancel", "Cancel"), ("ok", "Encrypt" if enc else "Decrypt")])
        lay.addLayout(row)
        b["cancel"].clicked.connect(self.reject)
        b["ok"].clicked.connect(self._ok)

    def problem(self):
        if self.mode == "encrypt":
            if self.pw.text() != self.pw2.text():
                return "the two passphrases differ"
            if len(self.pw.text()) < MIN_PASSPHRASE:
                return f"the passphrase needs at least {MIN_PASSPHRASE} characters"
        elif not self.pw.text():
            return "enter the passphrase"
        return ""

    def _ok(self):
        p = self.problem()
        if p:
            self.msg.setText(p)
        else:
            self.accept()

    def values(self):
        return self.pw.text(), self.mode == "encrypt" and self.remove_plain.isChecked()


class MissingDialog(PDialog):
    """A job's seed files are gone. ``choice`` is 'ignore', 'remove' or 'start'."""

    def __init__(self, parent, name, location, files_text):
        super().__init__(parent)
        self.choice = None
        self.setWindowTitle("Seed files are missing")
        lay = PVBoxLayout(self)
        t = PLabel(f"<b style='color:#ff5252'>Seed files are missing</b><br>“{name}” expects its files in {location}, and some are not there (moved or lost). "
                   f"It is pulled from seeding until they are back.<pre>{files_text}</pre>")
        t.setWordWrap(True)
        lay.addWidget(t)
        row, b = _buttons(self, [("ignore", "Ignore (deal with it later)"), ("remove", "Remove from queue"), ("start", "Start (fetch again)…")])
        lay.addLayout(row)
        for k, btn in b.items():
            btn.clicked.connect(lambda _c=False, k=k: self._pick(k))

    def _pick(self, k):
        self.choice = k
        self.accept()


class MoveDialog(PDialog):
    """Move Seed: pick a folder, start the daemon's move, follow its progress."""

    def __init__(self, parent, daemon, job_id, name, location):
        super().__init__(parent)
        self.daemon, self.job_id = daemon, job_id
        self.setWindowTitle("Move seed")
        self.resize(560, 280)
        lay = PVBoxLayout(self)
        lay.addWidget(PLabel(f"Move the seed files of “{name}” to another folder. Another drive: copied, sha256-verified, then the original removed."))
        self.dest = PLineEdit(location)
        lay.addWidget(self.dest)
        self.make = PCheckBox("create the folder if it does not exist")
        lay.addWidget(self.make)
        self.bar = PProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setVisible(False)
        lay.addWidget(self.bar)
        self.msg = PLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        row, b = _buttons(self, [("close", "Close"), ("go", "Move")])
        lay.addLayout(row)
        self.go = b["go"]
        b["close"].clicked.connect(self.reject)
        self.go.clicked.connect(self.start)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.state = ""

    def start(self):
        self.go.setEnabled(False)
        d, mk = self.dest.text().strip(), self.make.isChecked()
        Call(lambda: self.daemon.post("/api/seed_move", {"job": self.job_id, "dest": d, "create": mk}), lambda s: (self.show_state(s), self.timer.start(1000)),
             lambda m: (self.msg.setText(m), self.go.setEnabled(True)), group=getattr(self.parent(), "calls", None))

    def poll(self):
        Call(lambda: self.daemon.get(f"/api/seed_move?job={self.job_id}"), self.show_state, lambda m: self.msg.setText(m), group=getattr(self.parent(), "calls", None))

    def show_state(self, s):
        self.state = s.get("state", "")
        tot = max(1, s.get("bytes_total") or 1)
        if self.state in ("running", "done"):
            self.bar.setVisible(True)
            self.bar.setValue(int(1000 * (s.get("bytes_done") or 0) / tot))
        if self.state == "running":
            self.msg.setText(f"moving… {(s.get('bytes_done') or 0) / 1e9:.2f} of {tot / 1e9:.2f} GB")
        else:
            self.timer.stop()
            self.go.setEnabled(True)
            if self.state == "done":
                self.msg.setText(f"moved {len(s.get('files') or [])} file(s) to {s.get('to')}; the job now looks there")
            elif self.state == "failed" or s.get("error"):
                self.msg.setText(f"failed: {s.get('error') or s.get('detail') or 'see the files list'}")
