"""The cards that open on top of a window: a job's information (tabbed, live), a chat, and a plain information card with actions."""
import html
import json

from . import widgets
from .cards import Card
from .inspector import Inspector
from .qt import PButton, PHBoxLayout, PLabel, PProgressBar, PTextBrowser, PVBoxLayout, PWidget, Qt


class InfoCard(Card):
    """Read-only information as HTML, with buttons. ``actions``: [(label, callable)]. Used for an artifact, a phonebook entry, a request, a transaction, an event."""

    def __init__(self, title, html_text="", actions=(), hint=""):
        view = PTextBrowser()
        view.setOpenExternalLinks(True)
        view.setHtml(html_text)
        super().__init__(title, view, hint)
        self.view = view
        self.buttons = {}
        for label, fn in actions:
            b = PButton(label)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            self.buttons[label] = self.add_action(b)

    def set_html(self, text):
        self.view.setHtml(text)

    @staticmethod
    def json_card(title, obj, hint=""):
        return InfoCard(title, f"<pre>{html.escape(json.dumps(obj, indent=2, ensure_ascii=False))}</pre>", hint=hint)


class JobCard(Card):
    """One job, full size: name, status, progress, the same actions as its right-click menu, and the tabs (Overview, Items, Evaluation, Custody, Security).
    It stays live (``on_snapshot``) and closes itself, saying so, if the job is removed."""

    def __init__(self, face, job):
        self.face, self.jobs_page = face, face.pages["Jobs"]
        body = PWidget()
        lay = PVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        top = PHBoxLayout()
        self.status = PLabel("")
        self.status.setTextFormat(Qt.TextFormat.RichText)
        top.addWidget(self.status, 1)
        lay.addLayout(top)
        self.bar = PProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.ptext = PLabel("")
        self.ptext.setWordWrap(True)
        lay.addWidget(self.ptext)
        self.btnrow = PHBoxLayout()
        lay.addLayout(self.btnrow)
        self.insp = Inspector(self.jobs_page)
        lay.addWidget(self.insp, 1)
        super().__init__(job["name"], body, f"{job['type']} · {job['id']}")
        self.job_id, self.job = job["id"], job
        self.buttons = []
        self.update_job(job)

    def update_job(self, job):
        from .jobs import job_progress
        self.job = job
        frac, text = job_progress(job)
        self.status.setText(f"<h2>{html.escape(job['name'])}</h2><b>{html.escape(job['status'])}</b> · {html.escape(job['type'])}")
        self.bar.setValue(int(frac * 1000))
        self.bar.setFormat(f"{frac * 100:.0f}%")
        self.ptext.setText(text)
        dl = (self.face.dl.get("jobs") or {}).get(job["id"])
        self.jobs_page.dl.setdefault(job["id"], dl or {})
        while self.btnrow.count():
            w = self.btnrow.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.buttons = []
        for e in self.jobs_page.menu_entries(job):
            if e is None:
                continue
            label, fn, off = e
            b = PButton(label.rstrip("…") if label.endswith("…") else label)
            b.setEnabled(not off)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            self.btnrow.addWidget(b)
            self.buttons.append((label, b))
        self.btnrow.addStretch(1)
        self.insp.set_job(job, dl)

    def on_snapshot(self, snap):
        j = next((x for x in snap.get("jobs", []) if x["id"] == self.job_id), None)
        if j is None:
            self.face.say(f"“{self.job.get('name')}” is no longer in the queue", True)
            if self.stack:
                self.stack.pop() if self.stack.top is self else None
            return
        if j != self.job:
            self.update_job(j)

    def refresh(self):
        self.update_job(self.job)


class ChatCard(Card):
    """A chat with one friend, as a card: end-to-end encrypted, text only, polled every 3 s while it is the top card."""

    def __init__(self, face, friend):
        from .friends import ChatView
        self.view = ChatView(face.daemon, friend, group=face.calls)
        super().__init__(f"Chat: {friend.get('name') or friend.get('email')}", self.view, f"safety code {friend.get('safety_code')}")

    def closed(self):
        self.view.stop()
