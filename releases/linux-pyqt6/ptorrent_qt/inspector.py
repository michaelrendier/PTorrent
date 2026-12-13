"""The inspector under the job list (Transmission's Details): Overview, Items, Evaluation, Custody, Security. It reads; the daemon decides."""
import html
import json

from .client import Call
from .qt import (PButton, PComboBox, PHBoxLayout, PLabel, PTabWidget, PTextBrowser, PVBoxLayout, PWidget, QTimer, Qt)
from .widgets import D, DataTable, Detail, country_list, flag_of, fmt_ts, kv_html
from . import widgets

DECISION = {"allow": "ALLOW", "conditional": "CONDITIONAL", "hold": "HOLD", "refuse": "REFUSE"}
TABS = ["Overview", "Items", "Evaluation", "Custody", "Security"]
ITEM_ICON = {"OK": "✓", "OK_UNCHANGED": "✓", "SKIPPED": "✗", "ERROR": "✗", "MALFORMED": "✗", "ROBOTS_DENIED": "⊘", "ACTIVE": "▶", "DEFERRED": "…"}


def decision_html(d):
    """The jurisdiction decision, as the web page words it (rules are data; a refusal cannot be overridden)."""
    if not d:
        return "<i>no decision</i>"
    ctry = lambda c: f"{flag_of(c)} {c}" if c else "unknown"  # noqa: E731
    out = [f"<p><b>{DECISION.get(d.get('decision'), d.get('decision'))}</b> &nbsp; {html.escape(ctry(d.get('from')))} → {html.escape(ctry(d.get('to')))}"
           f"{' &nbsp; ' + html.escape(', '.join(d['classes'])) if d.get('classes') else ''}{' (rules not yet reviewed)' if d.get('unreviewed') else ''}</p>"]
    for x in d.get("reasons") or []:
        cite = f"<br><i>{html.escape(x['citation'])}</i>" if x.get("citation") else ""
        rev = "" if x.get("status") == "reviewed" else " · unreviewed"
        out.append(f"<p><tt>{html.escape(str(x.get('side')))} · {html.escape(str(x.get('rule')))} · {html.escape(str(x.get('effect', '')).upper())}{rev}</tt> {html.escape(x.get('text') or '')}{cite}</p>")
    if d.get("conditions"):
        out.append(f"<p><b>Conditions:</b> {html.escape('; '.join(d['conditions']))}</p>")
    out.append(f"<p><i>rules pack {html.escape(str(d.get('pack_version')))}. A refusal cannot be overridden; a hold or condition needs a recorded acknowledgement. Not legal advice.</i></p>")
    return "".join(out)


class Inspector(PWidget):
    """One job at a time. ``set_job(job, downloads_entry)`` redraws the current tab; heavier tabs fetch only when shown."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page, self.job, self.dl = page, None, None
        self.daemon = page.daemon
        lay = PVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = PTabWidget()
        lay.addWidget(self.tabs)
        self.overview = Detail("Select a job.")
        self.items = DataTable(["#", "", "Tag", "Status", "Via", "Robots", "URL", "Detail"], stretch=(6, 7))
        self.eval = PTextBrowser()
        self.custody = DataTable(["Block", "Type", "Time", "Actor", "Object", "Note"], stretch=(5,))
        self.security = PWidget()
        sl = PVBoxLayout(self.security)
        self.country = PComboBox()
        self.country.addItem("— the recipient's country —", "")
        for code, name in country_list():
            self.country.addItem(f"{flag_of(code)}  {name}", code)
        self.decision = PTextBrowser()
        self.secinfo = PTextBrowser()
        sl.addWidget(PLabel("<b>Where can this go?</b> Judged on both ends and the road between: where this machine is (Settings ▸ Jurisdiction) and where the recipient is."))
        sl.addWidget(self.country)
        sl.addWidget(self.decision, 1)
        sl.addWidget(self.secinfo, 1)
        ov = PWidget()
        ol = PVBoxLayout(ov)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.addWidget(self.overview, 1)
        bar = PHBoxLayout()
        self.btn_loc = PButton("Set location…")
        bar.addWidget(self.btn_loc)
        bar.addStretch(1)
        ol.addLayout(bar)
        self.btn_loc.clicked.connect(lambda: page.locate_job(self.job))
        ev = PWidget()
        el = PVBoxLayout(ev)
        el.setContentsMargins(0, 0, 0, 0)
        el.addWidget(self.eval, 1)
        row = PHBoxLayout()
        self.btn_local, self.btn_situ = PButton("Evaluate here (keeps the data)"), PButton("Evaluate in situ (discards each piece)")
        row.addWidget(self.btn_local)
        row.addWidget(self.btn_situ)
        row.addStretch(1)
        el.addLayout(row)
        self.btn_local.clicked.connect(lambda: self.run_eval("local"))
        self.btn_situ.clicked.connect(lambda: self.run_eval("in_situ"))
        for w, name in ((ov, "Overview"), (self.items, "Items"), (ev, "Evaluation"), (self.custody, "Custody"), (self.security, "Security")):
            self.tabs.addTab(w, name)
        self.tabs.currentChanged.connect(lambda _i: self.load_tab())
        self.country.currentIndexChanged.connect(lambda _i: self.check_jurisdiction())
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.load_tab)
        self.eval_state = None

    def _call(self, fn, ok=None, err=None):
        return Call(fn, ok, err, group=self.page.face.calls)

    # ── data in ──
    def set_job(self, job, dl=None):
        same = job and self.job and job["id"] == self.job["id"]
        self.job, self.dl = job, dl
        self.load_tab(light=same)

    def tab_name(self):
        return TABS[self.tabs.currentIndex()]

    def load_tab(self, light=False):
        j, name = self.job, self.tab_name()
        if j is None:
            self.overview.setHtml("<i>Select a job (↑↓, click).</i>")
            return
        if name == "Overview":
            self.draw_overview()
        elif name == "Items":
            if not light or self.items.rowCount() == 0:
                self._call(lambda: self.daemon.rpc("items", job_id=j["id"], offset=0, limit=100000), lambda r: self._items(j["id"], r), lambda m: self.page.say(f"items: {m}", True))
        elif name == "Evaluation":
            self.load_eval()
        elif name == "Custody":
            if not light or self.custody.rowCount() == 0:
                self._call(lambda: self.daemon.rpc("chain_export", fmt="native"), lambda r: self._custody(j, r), lambda m: self.page.say(f"custody: {m}", True))
        elif name == "Security":
            self.draw_security()

    def draw_overview(self):
        from .jobs import job_progress
        j, d = self.job, self.dl
        _, ptxt = job_progress(j)
        files = "–"
        if d:
            state = {"ok": "all there", "locked": "encrypted (locked)", "none": "none expected"}.get(d.get("state"), "MISSING" if d.get("problem") else "not downloaded yet")
            files = state + "  " + "  ".join(f"{'✓' if f.get('present') else '✗'} {f.get('name')}" + (f" ({f['size']:,} B)" if f.get("present") else "") for f in d.get("files", []))
        saved = f"{d.get('location')}{'' if d.get('own') else ' (default)'}" if d else "–"
        self.overview.setHtml(kv_html([("Name", j["name"]), ("Id", j["id"]), ("Type", j["type"]), ("Status", j["status"]), ("Colour", j.get("color")),
                                       ("Files", files), ("Saved in", saved), ("Progress", ptxt or "–"), ("Error", j.get("error") or "–"), ("Raw progress", json.dumps(j.get("progress")))]))

    def _items(self, job_id, items):
        if not self.job or self.job["id"] != job_id:
            return
        rows = [[i.get("idx"), ITEM_ICON.get(i.get("status"), "○"), i.get("tag"), i.get("status"), i.get("resolved_via"), i.get("robots_state"), i.get("url"), i.get("detail") or ""] for i in items]
        self.items.set_rows(rows, [i.get("idx") for i in items])

    def _custody(self, job, ce):
        txs = [dict(t, block=b["index"]) for b in ce.get("blocks", []) for t in b.get("transactions", [])
               if job["id"] in json.dumps(t) or job["name"] in json.dumps(t)]
        self.custody.set_rows([[t["block"], t.get("type"), fmt_ts(t.get("timestamp")), t.get("actor"), (t.get("object_hash") or "")[:16], t.get("note") or ""] for t in txs], list(range(len(txs))))

    def load_eval(self):
        j = self.job
        self._call(lambda: self.daemon.get(f"/api/evaluate_api?job={j['id']}"), lambda st: self._eval(j["id"], st), lambda m: self.eval.setPlainText(m))

    def _eval(self, job_id, st):
        if not self.job or self.job["id"] != job_id:
            return
        self.eval_state = st
        tally = (self.job.get("progress") or {}).get("tally")
        out = []
        if not st.get("declared"):
            out.append("<p>This .ptorrent declares no evaluation modules.</p>")
        else:
            out.append(f"<h3>Evaluation modules</h3><p>Data: <b>{html.escape(str(st.get('data_state') or 'not downloaded here'))}</b> {html.escape(st.get('detail') or '')}"
                       f"{' · running (' + str(st.get('running')) + ')…' if st.get('running') else ''}</p>"
                       "<p>The local engine runs every module over the files in their folder, keeps the data, and marks it USED when all runs have finished. The in situ engine fetches each seed, uses it and discards it.</p>")
            out.append(kv_html([(m["name"], f"{m['language']}, {m['mode']} mode, sha256 {m['sha256'][:16]}…") for m in st["declared"]]))
            runs = st.get("runs") or []
            if runs:
                out.append(f"<b>Runs ({len(runs)})</b>")
                for r in runs[-12:]:
                    out.append(f"<br>{html.escape(r['engine'])} · {html.escape(r['module'])} · {html.escape(r['input_name'].split('/')[-1])} · <b>{html.escape(r['status'])}</b> · {r['seconds']:.2f} s · input {r['input_sha256'][:12]}…{' · ' + html.escape(r['detail']) if r.get('detail') else ''}")
        if tally:
            out.append("<h3>σ-face tally</h3>" + kv_html([(k, round(v, 6) if isinstance(v, float) else v) for k, v in tally.items()]) + "<p><i>Faces and fractions come from the core's .peval tally; this window computes nothing.</i></p>")
        elif self.job["type"] == "evaluation":
            out.append("<p>No tally yet: the σ-face tally appears when the evaluation has streamed its rows.</p>")
        self.eval.setHtml("".join(out))
        busy = bool(st.get("running"))
        self.btn_local.setEnabled(bool(st.get("can_local")) and not busy)
        self.btn_situ.setEnabled(bool(st.get("can_in_situ")) and not busy)
        if busy:
            self.timer.start(2000)

    def run_eval(self, which):
        j = self.job
        if not j:
            return
        self._call(lambda: self.daemon.post("/api/evaluate_api", {"job": j["id"], "which": which}),
             lambda _r: (self.page.say(f"{'local' if which == 'local' else 'in situ'} evaluation started"), self.load_eval()),
             lambda m: self.page.say(f"evaluate: {m}", True))

    def draw_security(self):
        s = self.job.get("security") or {}
        self.secinfo.setHtml(kv_html([("TLP", s.get("tlp") or "CLEAR"), ("Level", s.get("level")), ("Classification", s.get("classification")), ("Embargo until", s.get("embargo_until") or "–"),
                                      ("Contact ORCID", s.get("contact_orcid") or "–"), ("Acknowledge required", str(bool(s.get("acknowledge_required"))))])
                             + "<p><i>Derived by the core on add() from the .ptorrent's cybersecurity answers; a marking can never be silently downgraded (E_MARKING_DOWNGRADE).</i></p>")
        has_seed = bool((self.job.get("progress") or {}).get("artifact"))
        self.country.setEnabled(has_seed)
        if not has_seed:
            self.decision.setHtml("<p>No seed yet: once this job has produced a seed, check here where it may be sent.</p>")
        else:
            self.check_jurisdiction()

    def check_jurisdiction(self):
        j = self.job
        code = self.country.currentData()
        art = ((j or {}).get("progress") or {}).get("artifact")
        if not j or not art or not code:
            return
        self._call(lambda: self.daemon.rpc("jurisdiction_check", file_hash=art, to_country=code), lambda d: self.decision.setHtml(decision_html(d)),
             lambda m: self.decision.setPlainText(m))
