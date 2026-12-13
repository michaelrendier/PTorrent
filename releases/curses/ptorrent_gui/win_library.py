"""Library windows: Seeding, Create / edit, Phonebook, Custody chain. The MAP is the web page (``releases/web/site/js/app.js``: PAGES.seeding, .edit, .phonebook, .custody)
and the daemon's API behind it; the columns, filters and actions are the web page's.
"""
from __future__ import annotations

import json
import os
import time

from .common import theme
from .ui import LoadedList, TextScreen

LIST_MODES = ["off", "anon", "identified"]


def fmt_ts(t) -> str:
    if isinstance(t, (int, float)):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    return str(t or "").replace("T", " ").replace("Z", "")[:19]


def kv_lines(d: dict, skip=()) -> list[str]:
    out = []
    for k, v in d.items():
        if k in skip:
            continue
        out.append(f"{k:<18} {json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v}")
    return out


def seeder_count(a: dict) -> str:
    """``seeders`` is a list of who seeds it on the real daemon (a count in an empty engine): show how many; the card lists them."""
    s = a.get("seeders", 0)
    return str(len(s)) if isinstance(s, (list, tuple, dict)) else str(s)


def human(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "–"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


# ── Seeding ──
class SeedingWindow(LoadedList):
    title = "Seeding"
    columns = [("File", 0), ("Kind", 10), ("Size", 9), ("TLP", 6), ("Kept", 5), ("Seeders", 8), ("Hash", 16)]
    empty_text = "Nothing to seed yet: an artifact appears when a job produces one."
    help_text = ["Artifacts this device holds (the files your finished jobs produced). s seeds the one under the cursor (off = held but unlisted, anon, identified), u stops seeding.",
                 "A seed marked HELD is under a responsible-disclosure hold: R releases it (a CVE id was assigned, the request was rejected, or check the public record).",
                 "Seeding always writes a SEED custody transaction; the phonebook beacon (listed) only for TLP:CLEAR and opt-in."]

    def fetch(self, d):
        hashes = []
        for j in self.app.store.jobs:
            h = (j.get("progress") or {}).get("artifact")
            if h and h not in hashes:
                hashes.append(h)
        out = []
        for h in hashes:
            try:
                out.append(d.rpc("artifact", file_hash=h))
            except Exception as ex:  # noqa: BLE001
                self.app.store.say(f"artifact {h[:12]}: {ex}", bad=True)
        return out

    def key_of(self, a):
        return a.get("file_hash")

    def cells(self, a) -> list[str]:
        dis = a.get("disclosure") or {}
        name = a.get("file_name", "?") + (f"  HELD · {dis.get('cve_id') or 'no CVE id yet'}" if dis.get("held") else "")
        return [name, a.get("kind", ""), human(a.get("size")), a.get("tlp") or "CLEAR", "yes" if a.get("retained") else "no", seeder_count(a), (a.get("file_hash") or "")[:16]]

    def row_attr(self, a) -> int:
        return theme.attr(theme.WARN) if (a.get("disclosure") or {}).get("held") else theme.attr(theme.BASE)

    def open_row(self, a) -> None:
        self.app.push(TextScreen(self.app, a.get("file_name", "artifact")[:40], kv_lines(a)))

    def commands(self) -> dict:
        c = dict(super().commands())
        c.update({"s": ("seed", self.seed), "u": ("unseed", self.unseed), "R": ("release", self.release)})
        return c

    def _held(self, a) -> bool:
        return bool((a.get("disclosure") or {}).get("held"))

    def seed(self) -> None:
        a = self.row
        if not a:
            return
        if self._held(a):
            self.app.flash("held until a CVE is assigned, or the request is rejected or refused (R releases it)", bad=True)
            return
        i = self.app.choose("Seed as…", ["off: held, not listed", "anon: listed without your identity", "identified: listed with your verified ORCID"], start=0, filterable=False)
        if i is not None:
            self.app.store.act("seed", lambda d: d.rpc("seed", file_hash=a["file_hash"], list_mode=LIST_MODES[i]), f"seeding ({LIST_MODES[i]}): {a['file_name']}", then=lambda _r: self._later())

    def unseed(self) -> None:
        a = self.row
        if a:
            self.app.store.act("unseed", lambda d: d.rpc("unseed", file_hash=a["file_hash"]), f"unseeded: {a['file_name']}", then=lambda _r: self._later())

    def _later(self) -> None:
        self.stale = True

    def release(self) -> None:
        a = self.row
        if not a:
            return
        if not self._held(a):
            self.app.flash("this seed is not held", bad=False)
            return
        i = self.app.choose("Release this seed", ["A CVE ID was assigned… (released on your word)", "The request was rejected or refused… (released on your word)", "Check the public CVE record (verifies at cve.org)"], filterable=False)
        h = a["file_hash"]
        if i == 0:
            cve = self.app.prompt("CVE ID (e.g. CVE-2026-12345): ")
            if cve:
                self.app.store.act("attest", lambda d: d.rpc("disclosure_attest", file_hash=h, cve_id=cve.strip()), f"released on your attestation of {cve.strip()}", then=lambda _r: self._later())
        elif i == 1:
            if self.app.ask("Release because the CVE request was REJECTED or REFUSED? Recorded on your word (not verified).", default=False):
                note = self.app.prompt("Optional note or reference number: ") or ""
                self.app.store.act("attest", lambda d: d.rpc("disclosure_attest", file_hash=h, outcome="rejected", note=note), "released: the request was rejected or refused", then=lambda _r: self._later())
        elif i == 2:
            def check(d):
                r = d.rpc("disclosure_check", file_hash=h, name=a.get("file_name", ""))
                self.app.store.say(("Verified and released: " if r.get("released") else "Still held: " if r.get("held") else "Not verified: ") + str(r.get("reason", "")), bad=not r.get("released"))
                return r
            self.app.store.act("check", check, then=lambda _r: self._later())


# ── Create / edit ──
class EditWindow(LoadedList):
    title = "Create / edit"
    columns = [("File", 0), ("Type", 11), ("Ver", 5), ("Ok", 4), ("Title", 44)]
    empty_text = "No .ptorrent files in the library folder. c creates one with the form."
    help_text = ["The .ptorrent files in the daemon's library folder. Enter shows one; e edits it in your own editor (the daemon checks it with the engine's rules before saving, and keeps the previous version);",
                 "a adds it as a job (not started); c builds a new one with the four-tab form (File ▸ New); then it can be added as a job."]

    def fetch(self, d):
        r = d.get("/api/library_list")
        self.folder = r.get("directory", "")
        return r.get("files", [])

    folder = ""

    def key_of(self, f):
        return f.get("name")

    def cells(self, f) -> list[str]:
        return [f.get("name", "?") + ("  (held)" if f.get("held") else ""), f.get("type", ""), f.get("version", ""), "✓" if f.get("valid") else "✗", f.get("title") or f.get("error", "")]

    def row_attr(self, f) -> int:
        return theme.attr(theme.BASE if f.get("valid") else theme.WARN)

    def hint(self) -> str:
        return self.folder

    def open_row(self, f) -> None:
        self.app.push(LibraryCard(self.app, f["name"], self))

    def commands(self) -> dict:
        c = dict(super().commands())
        c.update({"c": ("create", self.create), "a": ("add as job", self.add_job), "e": ("edit", self.edit)})
        return c

    def create(self) -> None:
        new_ptorrent(self.app, self)

    def add_job(self) -> None:
        f = self.row
        if f:
            add_named(self.app, f["name"])

    def edit(self) -> None:
        f = self.row
        if f:
            edit_named(self.app, f["name"], self)


def read_doc(app, name: str):
    return app.store.call(lambda d: d.get(f"/api/library_file?name={_q(name)}"))


def _q(s: str) -> str:
    from urllib.parse import quote
    return quote(s, safe="")


def add_named(app, name: str) -> None:
    def go(d):
        r = d.get(f"/api/library_file?name={_q(name)}")
        doc = r.get("doc", r)
        out = d.rpc("add", ptorrent=doc)
        return out
    app.store.act("add", go, f"added as a job (not started): {name}")


def edit_named(app, name: str, owner=None) -> None:
    r = read_doc(app, name)
    if r is None:
        return
    doc = r.get("doc", r)
    text = json.dumps(doc, indent=2, ensure_ascii=False)
    out = app.editor(text, ".json")
    if out is None or out == text:
        return
    try:
        new = json.loads(out)
    except ValueError as ex:
        app.popup("Not saved: that is not JSON", [str(ex), "", "Nothing was changed on disk. e opens it again."])
        return

    def save(d):
        return d.post("/api/library_file", {"name": name, "doc": new, "overwrite": True})

    def done(_r):
        if owner is not None:
            owner.stale = True
    app.store.act("save", save, f"saved {name} (the previous version is kept)", then=done)


def new_ptorrent(app, owner=None) -> None:
    """File ▸ New: the four-tab wizard on this terminal; the file it writes can be added as a job straight away."""
    from .wizard.wizard import WizardScreen
    out = os.path.expanduser(app.out_dir or ".")
    res = app.run_modal(lambda scr: WizardScreen(scr, None, out).run())
    if not res or not str(res).startswith("built:"):
        return
    path = os.path.expanduser(str(res)[6:])
    app.flash(f"wrote {path}")
    if app.ask("Add this to the queue as a job now? (it is not started)", default=True):
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as ex:
            app.flash(f"could not read {path}: {ex}", bad=True)
            return
        app.store.act("add", lambda d: d.rpc("add", ptorrent=doc), f"added as a job: {doc.get('name', path)}")
    if owner is not None:
        owner.stale = True


class LibraryCard(TextScreen):
    def __init__(self, app, name: str, owner):
        self.name, self.owner = name, owner
        doc = read_doc(app, name)
        lines = json.dumps((doc or {}).get("doc", doc), indent=2, ensure_ascii=False).splitlines() if doc else ["could not read it (see the status row)"]
        super().__init__(app, name[:40], lines, commands={"e": ("edit", self._edit), "a": ("add as job", lambda: add_named(app, name))})

    def _edit(self) -> None:
        edit_named(self.app, self.name, self.owner)
        self.app.back()


# ── Phonebook ──
class PhonebookWindow(LoadedList):
    title = "Phonebook"
    columns = [("Name", 0), ("Domain", 22), ("API", 4), ("Dump", 5), ("GB", 7), ("Verified", 11), ("Status", 9), ("TLP", 6), ("Seen", 5)]
    empty_text = "No entries match."
    help_text = ["A directory of datasets: the web address, API, licence and the date someone last checked it. s searches the daemon (the query goes to phonebook_search), a / d toggle 'has API' / 'has dump'.",
                 "v verifies the entry under the cursor now, V verifies all; u / D votes it up / down (a down vote needs a reason; votes need a verified identity)."]

    def __init__(self, app):
        super().__init__(app)
        self.q, self.api_only, self.dump_only = "", False, False
        self.sched = ""

    def fetch(self, d):
        p = {"q": self.q}
        if self.api_only:
            p["api"] = True
        if self.dump_only:
            p["dump"] = True
        try:
            s = d.get("/api/phonebook_schedule")
            self.sched = (f"auto-verify every {round(s['interval_seconds'] / 60)} min · {s['due']} due · last pass {fmt_ts(s.get('last_run')) if s.get('last_run') else 'not yet'}"
                          if s.get("enabled") else "auto-verify is off")
        except Exception:  # noqa: BLE001
            pass
        return d.rpc("phonebook_search", **p)

    def key_of(self, e):
        return e.get("key") or e.get("name")

    def cells(self, e) -> list[str]:
        return [e.get("name", "?"), " ".join(e.get("domain_tags") or []), "yes" if e.get("api") else "–", "yes" if e.get("dumps") else "–", str(e.get("size_gb") if e.get("size_gb") is not None else "–"),
                (e.get("last_verified") or "never")[:10], e.get("verify_status") or "–", e.get("tlp") or "CLEAR", str(e.get("seen_count", ""))]

    def hint(self) -> str:
        f = (f"“{self.q}” " if self.q else "") + ("API " if self.api_only else "") + ("dump " if self.dump_only else "")
        return f"{f}{len(self._rows)} entr{'y' if len(self._rows) == 1 else 'ies'}  ·  {self.sched}"

    def open_row(self, e) -> None:
        self.app.push(TextScreen(self.app, e.get("name", "entry")[:40], kv_lines(e)))

    def commands(self) -> dict:
        c = dict(super().commands())
        c.update({"s": ("search", self.search), "a": ("API only", self.tog_api), "d": ("dump only", self.tog_dump), "v": ("verify", self.verify), "V": ("verify all", self.verify_all),
                  "u": ("vote up", self.up), "D": ("vote down", self.down)})
        return c

    def _redo(self) -> None:
        self.stale = True
        self.nav.cur = 0
        self.reload()

    def search(self) -> None:
        q = self.app.prompt("Search the phonebook: ", self.q)
        if q is not None:
            self.q = q.strip()
            self._redo()

    def tog_api(self) -> None:
        self.api_only = not self.api_only
        self._redo()

    def tog_dump(self) -> None:
        self.dump_only = not self.dump_only
        self._redo()

    def verify(self) -> None:
        e = self.row
        if e:
            self.app.store.act("verify", lambda d: d.rpc("phonebook_verify", key=e["key"]), f"verify requested: {e.get('name')}")

    def verify_all(self) -> None:
        if self.app.ask("Verify every entry? The daemon checks each one over the network.", default=False):
            self.app.store.act("verify", lambda d: d.rpc("phonebook_verify", key="all"), "verifying all")

    def up(self) -> None:
        e = self.row
        if e:
            self.app.store.act("vote", lambda d: d.rpc("vote", target=e["key"], value="up"), f"voted up: {e.get('name')}")

    def down(self) -> None:
        e = self.row
        if not e:
            return
        why = self.app.prompt("Reason for a down vote (required): ")
        if why:
            self.app.store.act("vote", lambda d: d.rpc("vote", target=e["key"], value="down", reason=why), f"voted down: {e.get('name')}")


# ── Custody chain ──
class CustodyWindow(LoadedList):
    title = "Custody chain"
    columns = [("Block", 6), ("Type", 18), ("Time", 19), ("Actor", 16), ("Object", 16), ("Note", 0)]
    empty_text = "Empty chain."
    help_text = ["Every action (fetching a file, granting access, encrypting a seed) is a numbered entry linked to the one before it, with the ORCID of whoever did it. If any old entry is changed the chain shows INVALID.",
                 "x exports the chain (native, case, stix or aff4) to a file. The newest entry is at the bottom; End goes there."]
    verify = {}

    def fetch(self, d):
        self.verify = d.rpc("chain_verify")
        ce = d.rpc("chain_export", fmt="native")
        return [dict(t, block=b.get("index"), bhash=b.get("hash")) for b in ce.get("blocks", []) for t in b.get("transactions", [])]

    def _got(self, r) -> None:
        super()._got(r)
        self.nav.resize(n=len(r or []), vh=self.nav.vh)
        self.nav.end()                                          # open on the newest entry

    def cells(self, t) -> list[str]:
        return [str(t.get("block", "")), t.get("type", ""), fmt_ts(t.get("timestamp")), str(t.get("actor", ""))[:16], (t.get("object_hash") or "")[:16], str(t.get("note") or "")]

    def key_of(self, t):
        return (t.get("block"), t.get("timestamp"), t.get("type"))

    def hint(self) -> str:
        v = self.verify or {}
        return f"height {v.get('height', '?')} · {'✓ valid' if v.get('valid') else '✗ INVALID' if v else '…'} · tip {str(v.get('tip_hash', ''))[:16]} · {len(self._rows)} transactions"

    def open_row(self, t) -> None:
        self.app.push(TextScreen(self.app, f"block {t.get('block')} {t.get('type', '')}", kv_lines(t)))

    def commands(self) -> dict:
        c = dict(super().commands())
        c["x"] = ("export", self.export)
        return c

    def export(self) -> None:
        fmts = ["native", "case", "stix", "aff4"]
        i = self.app.choose("Export the chain as…", fmts, filterable=False)
        if i is None:
            return
        fmt = fmts[i]
        path = self.app.prompt("Write to: ", os.path.join(os.path.expanduser(self.app.out_dir or "."), f"ptorrent_chain_{fmt}.json"))
        if not path:
            return
        path = os.path.expanduser(path)

        def go(d):
            data = d.rpc("chain_export", fmt=fmt)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
        self.app.store.act("export", go, f"exported the chain ({fmt}) to {path}")
