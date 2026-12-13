"""Create / edit a .ptorrent: the library, a form per part of the file, the Sanitize step, and a review that asks the CORE.

The form models the file's main fields; every other key of a loaded file is kept as it was. The core derives the security block (``ptorrent_build``),
checks a document (``preflight``) and is the only judge of whether it can be saved (``library_file``). Document logic: ``ptdoc.py`` (no Qt).
"""
import copy
import html
import json

from . import ptdoc, widgets
from .client import Call
from .qt import (PButton, PCheckBox, PComboBox, PFormLayout, PHBoxLayout, PLabel, PLineEdit, PListWidget, PListWidgetItem, PPlainTextEdit, PScrollArea, PSpinBox, PSplitter, PTabWidget,
                 PTextBrowser, PVBoxLayout, PWidget, Qt)
from .widgets import Page, country_list

FN_TABULAR = ["σ_face_bao_residual", "σ_face_rotation_curve", "σ_face_spectral", "σ_face_cmb_residual", "σ_face_photometric", "σ_face_multiband", "σ_face_cmb_peaks"]


def _rules():
    try:
        from ptorrent_core import sanitizers
        return list(sanitizers.RULES)
    except Exception:
        return []


def form(*rows):
    w = PWidget()
    f = PFormLayout(w)
    for label, widget in rows:
        f.addRow(label, widget)
    return w


class EditorPage(Page):
    title = "Create / edit"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.rules = _rules()
        self.state = ptdoc.fresh()
        self.state["sanitize"] = {"rules": [], "extra": {}, "script": ""}
        self.lib_name = ""
        self.doc, self.warnings, self.loading = {}, [], False
        outer = PHBoxLayout(self)
        sp = PSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(sp)
        # library
        left = PWidget()
        ll = PVBoxLayout(left)
        ll.addWidget(PLabel("<b>Library</b>"))
        self.lib_dir = PLabel("")
        self.lib_dir.setWordWrap(True)
        ll.addWidget(self.lib_dir)
        self.lib = PListWidget()
        ll.addWidget(self.lib, 1)
        r = PHBoxLayout()
        self.b_new, self.b_open = PButton("New"), PButton("Open")
        r.addWidget(self.b_new)
        r.addWidget(self.b_open)
        ll.addLayout(r)
        left.setMaximumWidth(300)
        sp.addWidget(left)
        # tabs
        right = PWidget()
        rl = PVBoxLayout(right)
        self.tabs = PTabWidget()
        rl.addWidget(self.tabs, 1)
        self.status = PLabel("")
        self.status.setWordWrap(True)
        rl.addWidget(self.status)
        sp.addWidget(right)
        sp.setStretchFactor(1, 1)
        self._basics()
        self._source()
        self._evaluation()
        self._security()
        self._sanitize()
        self._distribution()
        self._review()
        self.b_new.clicked.connect(self.new)
        self.b_open.clicked.connect(self.open_selected)
        self.lib.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.tabs.currentChanged.connect(lambda i: self.rebuild() if self.tabs.tabText(i) == "Review" else None)
        self.sync_visibility()

    # ── the tabs ──
    def scroll(self, widget):
        sa = PScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(widget)
        return sa

    def _basics(self):
        self.f_type = PComboBox()
        for k, v in ptdoc.TYPES.items():
            self.f_type.addItem(f"{k}: {v}", k)
        self.f_name, self.f_desc = PLineEdit(), PPlainTextEdit()
        self.f_desc.setMaximumHeight(70)
        self.f_color = PComboBox()
        self.f_color.addItems(ptdoc.COLORS)
        self.f_tags, self.f_bin, self.f_reqbin = PLineEdit(), PLineEdit(), PLineEdit()
        self.f_tags.setPlaceholderText("CAPS, comma-separated")
        self.f_bin.setPlaceholderText("monad_<name>.bin (the core derives one when empty)")
        self.tabs.addTab(self.scroll(form(("Type", self.f_type), ("Name", self.f_name), ("Description", self.f_desc), ("Colour", self.f_color), ("Primary tags", self.f_tags), ("Bin", self.f_bin), ("Requires bin", self.f_reqbin))), "Basics")
        for w in (self.f_name, self.f_tags, self.f_bin, self.f_reqbin):
            w.textChanged.connect(lambda _t: self.touch())
        self.f_desc.textChanged.connect(self.touch)
        self.f_color.currentIndexChanged.connect(lambda _i: self.touch())
        self.f_type.currentIndexChanged.connect(lambda _i: (self.touch(), self.sync_visibility()))

    def _source(self):
        self.f_seeds = PPlainTextEdit()
        self.f_seeds.setPlaceholderText("one per line:  TAG url")
        self.f_seeds.setMinimumHeight(110)
        self.f_mode = PComboBox()
        self.f_mode.addItems([""] + ptdoc.SOURCE_MODES)
        self.f_endpoint, self.f_format, self.f_url, self.f_valcol = PLineEdit(), PLineEdit(), PLineEdit(), PLineEdit()
        self.f_query = PPlainTextEdit()
        self.f_query.setMaximumHeight(80)
        self.dm = {k: PLineEdit() for k in ("type", "dimensions", "units", "native_format", "access")}
        self.pb = {k: PLineEdit() for k in ("dataset_url", "license", "citation", "maintainer", "size_records", "size_gb")}
        self.f_res = PLineEdit()
        self.f_res.setPlaceholderText(", ".join(ptdoc.RESOLUTION))
        self.f_maxpages, self.f_maxdepth = PSpinBox(), PSpinBox()
        self.f_maxpages.setRange(0, 10_000_000)
        self.f_maxpages.setValue(500)
        self.f_maxdepth.setRange(0, 100)
        self.f_delay = PLineEdit()
        self.f_delay.setPlaceholderText("seconds between requests to one site (default 1.0)")
        self.f_ua = PLineEdit()
        rows = [("Seeds", self.f_seeds), ("Source mode", self.f_mode), ("Endpoint", self.f_endpoint), ("Format", self.f_format), ("URL", self.f_url), ("Value column", self.f_valcol), ("Query", self.f_query)]
        rows += [(f"Data model: {k}", w) for k, w in self.dm.items()] + [(f"Phonebook: {k}", w) for k, w in self.pb.items()]
        rows += [("Resolution ladder", self.f_res), ("Max pages", self.f_maxpages), ("Max depth", self.f_maxdepth), ("Politeness delay (s)", self.f_delay)]
        self.src_form = form(*rows)
        self.tabs.addTab(self.scroll(self.src_form), "Source")
        for w in [self.f_endpoint, self.f_format, self.f_url, self.f_valcol, self.f_res, self.f_delay, self.f_ua] + list(self.dm.values()) + list(self.pb.values()):
            w.textChanged.connect(lambda _t: self.touch())
        for w in (self.f_seeds, self.f_query):
            w.textChanged.connect(self.touch)
        self.f_mode.currentIndexChanged.connect(lambda _i: self.touch())

    def _evaluation(self):
        self.ev = {k: PLineEdit() for k in ("j_col", "j_num_col", "j_den_col", "j_expr", "prediction", "methodology")}
        self.ev_fn = PComboBox()
        self.ev_fn.addItems([""] + FN_TABULAR)
        self.ev_rows = PLineEdit()
        self.ev_rows.setPlaceholderText("max rows (empty = all)")
        self.ev_modules = PPlainTextEdit()
        self.ev_modules.setPlaceholderText('evaluation.modules: a JSON list, e.g. [{"name": "x", "language": "python", "source": "…"}]')
        self.ev_modules.setMinimumHeight(110)
        self.ev_auto = PCheckBox("run automatically when the data has arrived")
        rows = [("J column", self.ev["j_col"]), ("J numerator column", self.ev["j_num_col"]), ("J denominator column", self.ev["j_den_col"]), ("J expression", self.ev["j_expr"]),
                ("Function", self.ev_fn), ("Prediction", self.ev["prediction"]), ("Methodology", self.ev["methodology"]), ("Max rows", self.ev_rows), ("Modules (JSON)", self.ev_modules), ("", self.ev_auto)]
        self.ev_form = form(*rows)
        self.tabs.addTab(self.scroll(self.ev_form), "Evaluation")
        for w in list(self.ev.values()) + [self.ev_rows]:
            w.textChanged.connect(lambda _t: self.touch())
        self.ev_modules.textChanged.connect(self.touch)
        self.ev_fn.currentIndexChanged.connect(lambda _i: self.touch())
        self.ev_auto.toggled.connect(lambda _b: self.touch())

    def _security(self):
        self.hz = {}
        w = PWidget()
        l = PVBoxLayout(w)
        l.addWidget(PLabel("<b>Does this data or its output…</b> (none ticked: Level 0, TLP:CLEAR, no security block)"))
        for k, v in ptdoc.HAZARDS.items():
            cb = PCheckBox(v)
            cb.toggled.connect(lambda _b: self.touch())
            self.hz[k] = cb
            l.addWidget(cb)
        self.s_l3 = PCheckBox("a competent attacker could build a working exploit from it (Level 3, dual-use, embargo, ORCID acknowledgement)")
        self.s_offensive = PCheckBox("the poisonable set is an OFFENSIVE sample (unticked: defensive benchmark)")
        self.s_offensive.setChecked(True)
        self.s_embargo, self.s_orcid, self.s_cwe, self.s_cve, self.s_basis = PLineEdit(), PLineEdit(), PLineEdit(), PLineEdit(), PLineEdit()
        self.s_embargo.setPlaceholderText("YYYY-MM-DD (required for level 3)")
        self.s_cwe.setPlaceholderText("CWE-79, CWE-89")
        self.s_keep = PCheckBox("keep the security block this file already has (do not derive a new one)")
        self.s_country = PComboBox()
        self.s_country.addItem("— my country —", "")
        for c, n in country_list():
            self.s_country.addItem(f"{widgets.flag_of(c)}  {n}", c)
        l.addWidget(self.s_l3)
        l.addWidget(self.s_offensive)
        l.addWidget(form(("Embargo until", self.s_embargo), ("Contact ORCID", self.s_orcid), ("CWE", self.s_cwe), ("CVE id", self.s_cve), ("Lawful basis", self.s_basis)))
        l.addWidget(self.s_keep)
        self.s_note = PTextBrowser()
        self.s_note.setMaximumHeight(120)
        l.addWidget(self.s_note)
        l.addStretch(1)
        self.tabs.addTab(self.scroll(w), "Security")
        for x in (self.s_embargo, self.s_orcid, self.s_cwe, self.s_cve, self.s_basis):
            x.textChanged.connect(lambda _t: self.touch())
        for x in (self.s_l3, self.s_offensive, self.s_keep):
            x.toggled.connect(lambda _b: self.touch())

    def _sanitize(self):
        w = PWidget()
        l = PVBoxLayout(w)
        l.addWidget(PLabel("<b>Sanitize</b> · each expression you tick is written into the .ptorrent as name: regex. The engine does not apply them yet."))
        self.san_count = PLabel("")
        l.addWidget(self.san_count)
        self.san_boxes = {}
        for r in self.rules:
            cb = PCheckBox(f"{r['name']} · {r['kind']} — {r['description']}")
            cb.setToolTip("\n".join(r["regex"]) + "\n\n" + "\n".join(f"· {x}" for x in r["explain"]))
            cb.toggled.connect(lambda _b: (self.touch(), self.san_counted()))
            self.san_boxes[r["id"]] = cb
            l.addWidget(cb)
        self.san_extra = PLabel("")
        self.san_extra.setWordWrap(True)
        l.addWidget(self.san_extra)
        self.san_script = PPlainTextEdit()
        self.san_script.setPlaceholderText("your own sanitizing code (saved with the file; it is not run, and code from someone else's .ptorrent has to be shown and approved first)")
        self.san_script.setMinimumHeight(100)
        self.san_script.textChanged.connect(self.touch)
        l.addWidget(self.san_script)
        l.addStretch(1)
        self.tabs.addTab(self.scroll(w), "Sanitize")
        self.san_counted()

    def _distribution(self):
        self.f_listing = PComboBox()
        self.f_listing.addItems(["off", "opt-in"])
        self.f_trackers = PLineEdit()
        self.f_trackers.setPlaceholderText("tracker addresses, comma-separated")
        self.res = {k: PLineEdit() for k in ("storage_gb", "min_free_storage_gb", "min_ram_gb")}
        self.res_wifi, self.res_charge = PCheckBox("requires wifi"), PCheckBox("requires charging")
        rows = [("Seed listing", self.f_listing), ("Trackers", self.f_trackers)] + [(f"Resources: {k}", w) for k, w in self.res.items()] + [("", self.res_wifi), ("", self.res_charge)]
        self.tabs.addTab(self.scroll(form(*rows)), "Distribution")
        for w in [self.f_trackers] + list(self.res.values()):
            w.textChanged.connect(lambda _t: self.touch())
        self.f_listing.currentIndexChanged.connect(lambda _i: self.touch())
        self.res_wifi.toggled.connect(lambda _b: self.touch())
        self.res_charge.toggled.connect(lambda _b: self.touch())

    def _review(self):
        w = PWidget()
        l = PVBoxLayout(w)
        self.check_view = PTextBrowser()
        self.check_view.setMaximumHeight(130)
        l.addWidget(self.check_view)
        self.json = PPlainTextEdit()
        self.json.setLineWrapMode(PPlainTextEdit.LineWrapMode.NoWrap)
        l.addWidget(self.json, 1)
        r = PHBoxLayout()
        self.b_apply, self.b_check, self.b_save, self.b_saveas, self.b_job = (PButton(t) for t in ("Apply JSON to the form", "Check with the core", "Save .ptorrent", "Save as…", "Add as a job (not started)"))
        for b in (self.b_apply, self.b_check, self.b_save, self.b_saveas, self.b_job):
            r.addWidget(b)
        r.addStretch(1)
        l.addLayout(r)
        self.tabs.addTab(w, "Review")
        self.b_apply.clicked.connect(self.apply_json)
        self.b_check.clicked.connect(self.check)
        self.b_save.clicked.connect(lambda: self.save(False))
        self.b_saveas.clicked.connect(lambda: self.save(True))
        self.b_job.clicked.connect(self.add_job)

    # ── form <-> state ──
    def touch(self):
        pass

    def sync_visibility(self):
        t = self.f_type.currentData()
        self.tabs.setTabEnabled(2, t == "evaluation")

    def san_counted(self):
        n = sum(1 for cb in self.san_boxes.values() if cb.isChecked())
        self.san_count.setText(f"{n} of {len(self.san_boxes)} selected. They run in the order listed.")

    def collect(self):
        """The form as a state dict (``ptdoc`` answers)."""
        s = copy.deepcopy(self.state)
        s["type"] = self.f_type.currentData()
        s["name"] = self.f_name.text().strip()
        s["description"] = self.f_desc.toPlainText()
        s["color"] = self.f_color.currentText()
        s["primary_tags"] = [t.strip().upper() for t in self.f_tags.text().replace("\n", ",").split(",") if t.strip()]
        s["bin"], s["requires_bin"] = self.f_bin.text().strip(), self.f_reqbin.text().strip()
        s["seeds"] = ptdoc.parse_seeds(self.f_seeds.toPlainText())
        s["source"] = {"mode": self.f_mode.currentText(), "endpoint": self.f_endpoint.text().strip(), "format": self.f_format.text().strip(), "url": self.f_url.text().strip(),
                       "value_col": self.f_valcol.text().strip(), "query": self.f_query.toPlainText().strip()}
        for k in ("pagination", "total_known"):                               # source keys the form does not show survive from the loaded file
            if (self.state.get("source") or {}).get(k) is not None:
                s["source"][k] = self.state["source"][k]
        s["data_model"] = {k: w.text().strip() for k, w in self.dm.items()}
        s["phonebook"] = {k: (w.text().strip() if k not in ("size_records", "size_gb") else _num(w.text())) for k, w in self.pb.items()}
        crawl = copy.deepcopy({k: v for k, v in (self.state.get("crawl") or {}).items() if k != "seeds"})
        if self.f_res.text().strip():
            crawl["resolution"] = [x.strip() for x in self.f_res.text().split(",") if x.strip()]
        if self.f_maxpages.value() != 500 or "scope" in crawl:
            crawl.setdefault("scope", {})["max_pages"] = self.f_maxpages.value()
        if self.f_maxdepth.value() or "scope" in crawl:
            crawl.setdefault("scope", {})["max_depth"] = self.f_maxdepth.value()
        if self.f_delay.text().strip():
            crawl.setdefault("politeness", {})["default_delay_s"] = _num(self.f_delay.text())
        s["crawl"] = crawl
        ev = {k: w.text().strip() for k, w in self.ev.items()}
        ev["fn"] = self.ev_fn.currentText()
        ev["max_rows"] = int(self.ev_rows.text()) if self.ev_rows.text().strip().isdigit() else ""
        mods = self.ev_modules.toPlainText().strip()
        if mods:
            try:
                ev["modules"] = json.loads(mods)
            except ValueError:
                ev["modules"] = None
                self._bad_modules = True
        if self.ev_auto.isChecked():
            ev["auto"] = True
        s["evaluation"] = ev
        s["hazards"] = [k for k, cb in self.hz.items() if cb.isChecked()]
        s["level3_test"] = True if self.s_l3.isChecked() else None
        s["atlas_offensive"] = self.s_offensive.isChecked()
        s["embargo_until"], s["contact_orcid"], s["cve_id"], s["lawful_basis"] = (w.text().strip() for w in (self.s_embargo, self.s_orcid, self.s_cve, self.s_basis))
        s["cwe"] = [x.strip() for x in self.s_cwe.text().split(",") if x.strip()]
        s["keep_security"] = self.s_keep.isChecked()
        s["seed_listing"] = self.f_listing.currentText()
        s["trackers"] = [x.strip() for x in self.f_trackers.text().split(",") if x.strip()]
        res = {k: _num(w.text()) for k, w in self.res.items()}
        res["requires_wifi"] = True if self.res_wifi.isChecked() else None
        res["requires_charging"] = True if self.res_charge.isChecked() else None
        s["resources"] = res
        s["sanitize"] = {"rules": [r["id"] for r in self.rules if self.san_boxes[r["id"]].isChecked()], "extra": (self.state.get("sanitize") or {}).get("extra", {}), "script": self.san_script.toPlainText()}
        return s

    def fill(self, state):
        """Put a state into the form without raising change events."""
        self.loading = True
        try:
            self.state = state
            self.f_type.setCurrentIndex(max(0, self.f_type.findData(state["type"])))
            self.f_name.setText(state["name"])
            self.f_desc.setPlainText(state["description"])
            self.f_color.setCurrentIndex(max(0, self.f_color.findText(state["color"])))
            self.f_tags.setText(", ".join(state["primary_tags"]))
            self.f_bin.setText(state["bin"])
            self.f_reqbin.setText(state["requires_bin"])
            self.f_seeds.setPlainText(ptdoc.seeds_text(state["seeds"]))
            src = state.get("source") or {}
            self.f_mode.setCurrentIndex(max(0, self.f_mode.findText(src.get("mode", ""))))
            self.f_endpoint.setText(src.get("endpoint", ""))
            self.f_format.setText(src.get("format", ""))
            self.f_url.setText(src.get("url", ""))
            self.f_valcol.setText(src.get("value_col", ""))
            self.f_query.setPlainText(src.get("query", ""))
            for k, w in self.dm.items():
                w.setText(str((state.get("data_model") or {}).get(k, "") or ""))
            for k, w in self.pb.items():
                w.setText(str((state.get("phonebook") or {}).get(k, "") or ""))
            crawl = state.get("crawl") or {}
            self.f_res.setText(", ".join(crawl.get("resolution") or []))
            self.f_maxpages.setValue(int((crawl.get("scope") or {}).get("max_pages", 500)))
            self.f_maxdepth.setValue(int((crawl.get("scope") or {}).get("max_depth", 0)))
            self.f_delay.setText(str((crawl.get("politeness") or {}).get("default_delay_s", "") or ""))
            ev = state.get("evaluation") or {}
            for k, w in self.ev.items():
                w.setText(str(ev.get(k, "") or ""))
            self.ev_fn.setCurrentIndex(max(0, self.ev_fn.findText(ev.get("fn", ""))))
            self.ev_rows.setText(str(ev.get("max_rows", "") or ""))
            self.ev_modules.setPlainText(json.dumps(ev["modules"], indent=2) if ev.get("modules") else "")
            self.ev_auto.setChecked(ev.get("auto") is True)
            for k, cb in self.hz.items():
                cb.setChecked(k in state.get("hazards", []))
            self.s_l3.setChecked(state.get("level3_test") is True)
            self.s_offensive.setChecked(state.get("atlas_offensive", True))
            self.s_embargo.setText(state.get("embargo_until", ""))
            self.s_orcid.setText(state.get("contact_orcid", ""))
            self.s_cve.setText(state.get("cve_id", ""))
            self.s_basis.setText(state.get("lawful_basis", ""))
            self.s_cwe.setText(", ".join(state.get("cwe", [])))
            self.s_keep.setChecked(bool(state.get("keep_security")))
            self.f_listing.setCurrentIndex(max(0, self.f_listing.findText(state.get("seed_listing", "off"))))
            self.f_trackers.setText(", ".join(state.get("trackers", [])))
            res = state.get("resources") or {}
            for k, w in self.res.items():
                w.setText(str(res.get(k, "") or ""))
            self.res_wifi.setChecked(res.get("requires_wifi") is True)
            self.res_charge.setChecked(res.get("requires_charging") is True)
            san = state.get("sanitize") or {}
            for rid, cb in self.san_boxes.items():
                cb.setChecked(rid in (san.get("rules") or []))
            self.san_script.setPlainText(san.get("script", ""))
            extra = san.get("extra") or {}
            self.san_extra.setText(("Written in this file (not in the list), kept as they are: " + ", ".join(extra)) if extra else "")
            self.san_counted()
            self.sync_visibility()
        finally:
            self.loading = False

    # ── building the document ──
    def rebuild(self, then=None):
        """Collect the form, ask the core for the security block when hazards are ticked, build the document and show it."""
        self._bad_modules = False
        s = self.collect()
        self.state = s

        def finish(sec, warns):
            self.warnings = list(warns)
            if self._bad_modules:
                self.warnings.append("evaluation.modules is not valid JSON: it was left out")
            doc = ptdoc.build(s, self.rules, sec)
            if doc.get("type") == "evaluation" and not doc.get("evaluation"):
                self.warnings.append("an evaluation declares no J method")
            self.doc = doc
            self.json.setPlainText(ptdoc.dumps(doc))
            self.show_check()
            if then:
                then(doc)
        if s["keep_security"] and (s.get("raw") or {}).get("security"):
            finish(copy.deepcopy(s["raw"]["security"]), [])
        elif s["hazards"]:
            Call(lambda: self.daemon.rpc("ptorrent_build", answers=ptdoc.answers_for_core(s)), lambda r: finish((r["ptorrent"] or {}).get("security"), r.get("warnings") or []),
                 lambda m: (self.warnings.append(f"the core could not build the security block: {m}"), finish(None, [f"the core could not build the security block: {m}"])), group=self.face.calls)
        else:
            finish(None, [])

    def show_check(self, core_msg=""):
        errs = []
        if not (self.doc.get("name") or "").strip():
            errs.append("a name is required")
        out = "".join(f"<p>✗ {html.escape(e)}</p>" for e in errs) + "".join(f"<p>⚠ {html.escape(w)}</p>" for w in self.warnings)
        if not errs and not self.warnings:
            out = "<p>✓ nothing to flag</p>"
        self.check_view.setHtml(out + (f"<p><b>{html.escape(core_msg)}</b></p>" if core_msg else "") + "<p><i>The core is the authority: press Check with the core.</i></p>")

    def apply_json(self):
        try:
            doc = json.loads(self.json.toPlainText())
        except ValueError as ex:
            self.say(f"the JSON does not parse: {ex}", True)
            return
        self.fill(ptdoc.read(doc, self.rules))
        self.say("the form now shows this file")

    def check(self):
        def go(doc):
            self.call(lambda: self.daemon.rpc("preflight", ptorrent=doc), lambda p: self.show_check(
                "✓ the core parses it and the pre-flight check passes on this device" if p.get("passed") else "The core parses it. Pre-flight on THIS device: " + "; ".join(f"[{f.get('code', f.get('name', ''))}] {f.get('detail', f.get('message', ''))}" for f in p.get("failures", []))),
                err=lambda m: self.show_check(f"✗ the core refuses it: {m}"))
        self.rebuild(go)

    # ── library ──
    def refresh(self):
        self.call(lambda: self.daemon.get("/api/library_list"), self._library, "library")

    def _library(self, r):
        self.lib_dir.setText(r.get("directory", ""))
        self.lib.clear()
        for f in r.get("files", []):
            it = PListWidgetItem(("✓ " if f.get("valid") else "✗ ") + f["name"] + (f"  — {f['title']}" if f.get("title") else ""))
            it.setData(Qt.ItemDataRole.UserRole, ("name", f["name"]))
            self.lib.addItem(it)
        for j in r.get("jobs", []):
            it = PListWidgetItem(f"job · {j.get('name') or j.get('title') or j.get('id')}")
            it.setData(Qt.ItemDataRole.UserRole, ("job", j.get("id") or j.get("job")))
            self.lib.addItem(it)

    def new(self):
        s = ptdoc.fresh()
        s["sanitize"] = {"rules": [], "extra": {}, "script": ""}
        self.lib_name = ""
        self.fill(s)
        self.rebuild()

    def open_selected(self):
        it = self.lib.currentItem()
        if not it:
            return
        kind, ref = it.data(Qt.ItemDataRole.UserRole)
        q = f"name={ref}" if kind == "name" else f"job={ref}"

        def ok(r):
            doc = r.get("doc") or r.get("ptorrent") or r
            self.lib_name = ref if kind == "name" else ""
            self.fill(ptdoc.read(doc, self.rules))
            self.rebuild()
            self.say(f"opened {ref}" + ("" if kind == "name" else " (a job's file: saving writes a NEW file in the library)"))
        import urllib.parse
        self.call(lambda: self.daemon.get(f"/api/library_file?{kind}={urllib.parse.quote(ref)}"), ok, "open")

    def save(self, save_as):
        def go(doc):
            name = self.lib_name
            if save_as or not name:
                name = widgets.D.prompt(self, "Save .ptorrent", "File name (ends in .ptorrent):", name or f"{ptdoc.slug(doc.get('name'))}.ptorrent")
                if not name:
                    return
                if not name.endswith(".ptorrent"):
                    name += ".ptorrent"
            exists = any(self.lib.item(i).text().lstrip("✓✗ ").split("  —")[0] == name for i in range(self.lib.count()))
            if exists and name != self.lib_name or (exists and save_as):
                if not widgets.D.confirm(self, "Overwrite", f"{name} already exists. Overwrite it? (the previous version is kept in the history folder)"):
                    return
            over = exists

            def ok(_r):
                self.lib_name = name
                self.say(f"saved {name}")
                self.refresh()
            self.call(lambda: self.daemon.post("/api/library_file", {"name": name, "doc": doc, "overwrite": over}), ok, "save")
        self.rebuild(go)

    def add_job(self):
        def go(doc):
            self.act(lambda: self.daemon.rpc("add", ptorrent=doc, start=False), f"added {doc.get('name')} (not started)", "add")
        self.rebuild(go)


def _num(text):
    t = (text or "").strip()
    if not t:
        return ""
    try:
        f = float(t)
        return int(f) if f.is_integer() else f
    except ValueError:
        return t
