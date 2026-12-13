"""Seeding: the artifacts this device holds, who may see them, and the responsible-disclosure hold.

The core has ``artifact(hash)`` but no list of artifacts, so (as the web page does, and as its API-GAP note says) this page finds only artifacts
that a job's progress names.
"""
from .qt import (PButton, PComboBox, PHBoxLayout, PLabel, PVBoxLayout, Qt)
from . import widgets
from .widgets import DataTable, Detail, Page, kv_html

COLS = ["File", "Kind", "Size", "TLP", "Retained", "Seeders", "Votes", "Held", "Hash"]
MODES = ["off", "anon", "identified"]


class SeedingPage(Page):
    title = "Seeding"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        self.arts = {}
        lay = PVBoxLayout(self)
        lay.addWidget(PLabel("<b>Seeding</b> · artifacts this device holds. Seeding always writes a SEED custody transaction; the phonebook beacon (listed) only for TLP:CLEAR and opt-in."))
        self.table = DataTable(COLS, stretch=(0,))
        lay.addWidget(self.table, 2)
        row = PHBoxLayout()
        self.mode = PComboBox()
        self.mode.addItems(MODES)
        self.b_seed, self.b_unseed, self.b_release = PButton("Seed as"), PButton("Unseed"), PButton("Release…")
        self.b_verify = PButton("Verify CVE record")
        for w in (self.b_seed, self.mode, self.b_unseed, self.b_release, self.b_verify):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        self.detail = Detail("Nothing to seed yet: an artifact appears when a job produces one.")
        lay.addWidget(self.detail, 1)
        self.table.itemSelectionChanged.connect(self._sel)
        self.table.opened.connect(lambda _k: self.open_card())
        self.b_seed.clicked.connect(self.seed)
        self.b_unseed.clicked.connect(self.unseed)
        self.b_release.clicked.connect(self.release)
        self.b_verify.clicked.connect(lambda: self.check_cve(self.current()))
        self._sel()

    def on_snapshot(self, snap):
        hashes = sorted({(j.get("progress") or {}).get("artifact") for j in snap.get("jobs", []) if (j.get("progress") or {}).get("artifact")})
        if set(hashes) == set(self.arts) and not getattr(self, "_dirty", False):
            return
        self._dirty = False
        self.refresh(hashes)

    def refresh(self, hashes=None):
        if hashes is None:
            hashes = sorted(self.arts)
        d = self.daemon

        def fetch():
            out = []
            for h in hashes:
                try:
                    out.append(d.rpc("artifact", file_hash=h))
                except Exception:        # an artifact the engine no longer holds is left out, as the web page does
                    pass
            return out
        self.call(fetch, self._show, "seeding")

    def _show(self, arts):
        self.arts = {a["file_hash"]: a for a in arts}
        rows = []
        for a in arts:
            ds = a.get("disclosure") or {}
            held = f"HELD · {ds.get('cve_id') or 'no CVE id yet'}" if ds.get("held") else (f"released · {ds.get('match', '')}" if ds.get("status") == "in_progress" else "")
            rows.append([a["file_name"], a.get("kind"), f"{a['size'] / 1e6:.2f} MB", a.get("tlp"), "yes" if a.get("retained") else "no", a.get("seeders", 0),
                         str(a.get("votes") or {}), held, a["file_hash"][:16]])
        self.table.set_rows(rows, [a["file_hash"] for a in arts])
        self._sel()

    def current(self):
        return self.arts.get(self.table.current_key())

    def _sel(self):
        a = self.current()
        held = bool(a and (a.get("disclosure") or {}).get("held"))
        for b in (self.b_seed, self.b_unseed):
            b.setEnabled(bool(a) and not held)
        self.b_release.setEnabled(held)
        self.b_verify.setEnabled(bool(a and (a.get("disclosure") or {}).get("status") == "in_progress"))
        if a:
            self.detail.show_kv([(k, v) for k, v in a.items() if k != "labels"], a["file_name"])

    def seed(self):
        a = self.current()
        if a:
            self.act(lambda: self.daemon.rpc("seed", file_hash=a["file_hash"], list_mode=self.mode.currentText()), f"seeding ({self.mode.currentText()})", "seed", then=lambda _r: self._mark())

    def unseed(self):
        a = self.current()
        if a:
            self.act(lambda: self.daemon.rpc("unseed", file_hash=a["file_hash"]), "unseeded", "unseed", then=lambda _r: self._mark())

    def _mark(self):
        self._dirty = True

    # ── a seed HELD for responsible disclosure is released three ways (see the web page) ──
    def release(self):
        a = self.current()
        if not a:
            return
        cve = (a.get("disclosure") or {}).get("cve_id")
        i = widgets.D.choose(self, "Release this seed",
                             f"Held: a responsible disclosure is in progress{' (' + cve + ')' if cve else ''}. The request you are following is to wait until a CVE is assigned. There is no date.",
                             ["A CVE ID was assigned…", "The request was rejected or refused…", "Check the public CVE record"])
        if i == 0:
            self.attest(a)
        elif i == 1:
            self.rejected(a)
        elif i == 2:
            self.check_cve(a)

    def attest(self, a):
        cid = widgets.D.prompt(self, "CVE ID", "Enter the CVE ID the CVE Numbering Authority assigned to this report (for example CVE-2026-12345).\n\nThis releases the seed on your word: the engine cannot verify an assignment until the record is published.",
                               (a.get("disclosure") or {}).get("cve_id") or "")
        cid = (cid or "").strip().upper()
        if cid:
            self.act(lambda: self.daemon.rpc("disclosure_attest", file_hash=a["file_hash"], cve_id=cid), f"released on your attestation of {cid}", "attest", then=lambda _r: self._mark())

    def rejected(self, a):
        if not widgets.D.confirm(self, "Rejected or refused", "Release this seed because the CVE request was REJECTED or REFUSED?\n\nThere is then nothing left to wait for. This is recorded on your word (not verified)."):
            return
        note = (widgets.D.prompt(self, "Note", "Optional: a request or reference number, or a note (kept with the record).", "") or "").strip()
        self.act(lambda: self.daemon.rpc("disclosure_attest", file_hash=a["file_hash"], outcome="rejected", note=note), "released: the request was rejected or refused", "release", then=lambda _r: self._mark())

    def check_cve(self, a):
        if not a:
            return
        name = (self.face.profile_name or "")

        def ok(r):
            why = (r.get("reason") or "")
            word = "Verified and released" if r.get("released") else "Still held" if r.get("held") else "Not verified (the release by attestation stands)"
            self.say(f"{word}: {why}{' (' + r['note'] + ')' if r.get('note') else ''}", not r.get("released"))
            self._mark()
            self.face.refresh_now()
        self.call(lambda: self.daemon.rpc("disclosure_check", file_hash=a["file_hash"], name=name), ok, "CVE check")

    def open_card(self):
        a = self.current()
        if not a:
            return None
        from .detail_cards import InfoCard
        ds = a.get("disclosure") or {}
        acts = [("Seed", self.seed), ("Unseed", self.unseed)] if not ds.get("held") else [("Release…", self.release)]
        return self.face.push_card(InfoCard(a["file_name"], kv_html([(k, v) for k, v in a.items() if k != "labels"]), acts, f"{a.get('tlp')} · {a['file_hash'][:12]}"))
