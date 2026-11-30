"""Where a seed is, where it is going, and the road between (Cody 2026-11-30; the researchers are international, the data lives in one jurisdiction and is going to another).

A transfer is judged on BOTH ends and the path between them:
- the end it LEAVES (``from``: the country where this node holds the seed: export, release, holding rules there);
- the end it ARRIVES at (``to``: the country of the recipient's machine: import, possession, holding rules there);
- the PAIR (``pair`` rules: a corridor such as EU -> US that has its own regime).
Something legal to hold in the EU may be refused in the US: the strictest effect over everything that applies is the result.

The rules are DATA, not code: a *rules pack* (JSON) that a legal expert maintains and the owner imports (``JurisdictionRules``). Packs are versioned, validated fail-closed, and never overwritten
(an old pack stays in the history). The engine ships a baseline pack that is UNREVIEWED and conservative.

Principles (every one is tested):
1. **Strictest wins.** refuse > hold > conditional > allow, over every matching rule on both ends and the corridor.
2. **No rule, no door.** Restricted data (any hazard class) to or from a country with NO rule on file is HOLD (a human decides), never allowed. An unknown location is HOLD.
3. **An unreviewed rule can only close doors.** A rule is ``unverified`` until a named reviewer signs it (``reviewed_by`` and ``reviewed_on``). An unverified ``allow`` or ``conditional`` counts as HOLD:
   only reviewed rules can open anything. Unverified ``hold`` and ``refuse`` stand.
4. **REFUSE cannot be overridden.** HOLD and CONDITIONAL need an explicit, recorded human acknowledgement before a grant (a chain entry), naming the pack version.
5. Ordinary data (no hazard class, not the cybersecurity track) is not touched.
This is a mechanism, not legal advice: what the rules SAY is for the lawyers to write.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass

from . import countries as _countries
from . import labels as _labels
from ._util import now_iso
from .errors import PtErr, PtError

CLASSES = tuple(_labels.HAZARD_CLASSES) + ("cybersecurity",)
EFFECTS = ("allow", "conditional", "hold", "refuse")
RANK = {e: i for i, e in enumerate(EFFECTS)}
SIDES = ("from", "to", "pair")
STATUSES = ("unverified", "reviewed")
EU27 = ("AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE")
_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,60}$")
_VERSION = re.compile(r"^[0-9A-Za-z._\-]{1,40}$")
_GROUP = re.compile(r"^[A-Z][A-Z0-9_]{1,15}$")
MAX_RULES = 2000
DEFAULT_PACK = os.path.join(os.path.dirname(__file__), "schema", "jurisdiction_default.json")


def restricted_classes(security: dict | None) -> list[str]:
    """The data classes of a seed that bring jurisdiction rules into play: its hazard classes (and ``cybersecurity`` on the cybersecurity track with none)."""
    s = security or {}
    cl = [c for c in ((s.get("labels") or {}).get("hazard_class") or []) if c in CLASSES]
    if not cl and s.get("track") == "cybersecurity":
        cl = ["cybersecurity"]
    return sorted(set(cl))


def _bad(msg):
    raise PtError(PtErr.E_PARSE, f"jurisdiction pack: {msg}")


def validate_pack(doc) -> dict:
    """Fail-closed validation. Returns the pack unchanged if it is acceptable."""
    if not isinstance(doc, dict):
        _bad("an object is required")
    if doc.get("format") != 1:
        _bad("`format` must be 1")
    if not isinstance(doc.get("version"), str) or not _VERSION.match(doc["version"]):
        _bad("`version` is 1 to 40 characters: letters, digits . _ -")
    groups = doc.get("groups", {})
    if not isinstance(groups, dict):
        _bad("`groups` is an object of name -> list of country codes")
    for g, members in groups.items():
        if not _GROUP.match(g) or _countries.valid(g):
            _bad(f"group name {g!r} is not allowed (capital letters, not a country code)")
        if not isinstance(members, list) or not members or not all(isinstance(m, str) and _countries.valid(m) for m in members):
            _bad(f"group {g!r} must list ISO 3166-1 alpha-2 country codes")
    d = doc.get("defaults", {})
    if not isinstance(d, dict) or any(k not in ("unknown_location", "unlisted") or v not in ("hold", "refuse") for k, v in d.items()):
        _bad("`defaults` may only set unknown_location and unlisted, each to hold or refuse (a default can never allow)")
    rules = doc.get("rules")
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        _bad(f"`rules` is a list of up to {MAX_RULES}")
    seen = set()

    def tokens(v, what):
        if not isinstance(v, list) or not v or not all(isinstance(t, str) and (t == "*" or _countries.valid(t) or t in groups) for t in v):
            _bad(f"{what} must list country codes, group names or *")
    for r in rules:
        if not isinstance(r, dict):
            _bad("each rule is an object")
        rid = r.get("id")
        if not isinstance(rid, str) or not _ID.match(rid) or rid in seen:
            _bad(f"rule id {rid!r} is missing, malformed or repeated")
        seen.add(rid)
        side = r.get("side")
        if side not in SIDES:
            _bad(f"rule {rid}: `side` is one of {SIDES}")
        if side == "pair":
            tokens(r.get("from"), f"rule {rid}: `from`"); tokens(r.get("to"), f"rule {rid}: `to`")
        else:
            tokens(r.get("where"), f"rule {rid}: `where`")
        cl = r.get("classes")
        if not isinstance(cl, list) or not cl or not all(c == "*" or c in CLASSES for c in cl):
            _bad(f"rule {rid}: `classes` lists hazard classes (or *)")
        if r.get("effect") not in EFFECTS:
            _bad(f"rule {rid}: `effect` is one of {EFFECTS}")
        st = r.get("status", "unverified")
        if st not in STATUSES:
            _bad(f"rule {rid}: `status` is one of {STATUSES}")
        if st == "reviewed" and not (isinstance(r.get("reviewed_by"), str) and r["reviewed_by"].strip() and isinstance(r.get("reviewed_on"), str) and re.match(r"^\d{4}-\d{2}-\d{2}$", r["reviewed_on"])):
            _bad(f"rule {rid}: a reviewed rule names its reviewer (`reviewed_by`) and the date (`reviewed_on`, YYYY-MM-DD)")
        for k, n in (("citation", 500), ("note", 1000)):
            if r.get(k) is not None and (not isinstance(r[k], str) or len(r[k]) > n):
                _bad(f"rule {rid}: `{k}` is text up to {n} characters")
        cond = r.get("conditions", [])
        if not isinstance(cond, list) or not all(isinstance(c, str) and 0 < len(c) <= 300 for c in cond) or len(cond) > 20:
            _bad(f"rule {rid}: `conditions` is a list of short sentences")
        if r["effect"] == "conditional" and not cond:
            _bad(f"rule {rid}: a conditional rule states its conditions")
    return doc


class Pack:
    def __init__(self, doc: dict):
        self.doc = validate_pack(doc)
        self.version = doc["version"]
        self.groups = {g: set(m) for g, m in (doc.get("groups") or {}).items()}
        self.rules = doc["rules"]
        self.defaults = {"unknown_location": "hold", "unlisted": "hold", **(doc.get("defaults") or {})}

    @classmethod
    def baseline(cls) -> "Pack":
        with open(DEFAULT_PACK, encoding="utf-8") as f:
            return cls(json.load(f))

    def expand(self, tokens) -> set:
        out = set()
        for t in tokens:
            if t == "*":
                return {"*"}
            out |= self.groups.get(t, {t})
        return out

    @staticmethod
    def _covers(exp: set, code: str) -> bool:
        return "*" in exp or code in exp

    def summary(self) -> dict:
        rev = sum(1 for r in self.rules if r.get("status") == "reviewed")
        return {"version": self.version, "updated": self.doc.get("updated", ""), "maintainer": self.doc.get("maintainer", ""), "rules": len(self.rules), "reviewed_rules": rev,
                "unreviewed_rules": len(self.rules) - rev, "groups": sorted(self.groups), "note": self.doc.get("note", "")}


def _norm(code) -> str:
    c = (code or "").strip().upper() if isinstance(code, str) else ""
    return c if _countries.valid(c) else ""


def evaluate(pack: Pack, classes: list, from_country: str, to_country: str) -> dict:
    """Judge a transfer of data with these hazard classes from ``from_country`` (where it is held) to ``to_country`` (where it is going)."""
    classes = sorted(set(c for c in classes if c in CLASSES))
    base = {"classes": classes, "from": _norm(from_country), "to": _norm(to_country), "pack_version": pack.version, "reasons": [], "conditions": [], "unreviewed": False}
    if not classes:
        return {**base, "decision": "allow", "reasons": [], "note": "ordinary data: no jurisdiction rules apply", "needs_ack": False, "can_grant": True}
    reasons, worst, conds = [], "allow", []

    def add(side, rid, effect, text, citation, status, listed=True):
        nonlocal worst
        reasons.append({"side": side, "rule": rid, "effect": effect, "text": text, "citation": citation, "status": status, "listed": listed})
        if RANK[effect] > RANK[worst]:
            worst = effect

    def effective(r):
        e, st = r["effect"], r.get("status", "unverified")
        if st != "reviewed" and e in ("allow", "conditional"):
            return "hold", f"{r.get('note', '')} [this {e} rule is unreviewed: it cannot open the door, so it holds]".strip()
        return e, r.get("note", "")

    for side, code in (("from", base["from"]), ("to", base["to"])):
        if not code:
            add(side, "-", pack.defaults["unknown_location"], f"the {'sending' if side == 'from' else 'receiving'} location is unknown: a human must decide", "", "default", listed=False)
            continue
        matched = [r for r in pack.rules if r["side"] == side and pack._covers(pack.expand(r["where"]), code) and ("*" in r["classes"] or set(r["classes"]) & set(classes))]
        covered = set()
        for r in matched:
            covered |= set(classes) if "*" in r["classes"] else set(r["classes"]) & set(classes)
        uncovered = [c for c in classes if c not in covered]                  # EVERY class must be covered on this end, or a human decides
        if uncovered:
            add(side, "-", pack.defaults["unlisted"], f"no rule on file for {code} covers {', '.join(uncovered)}: nothing says this may be {'sent from' if side == 'from' else 'held in'} {code}, so a human must decide", "", "default", listed=False)
        for r in matched:
            e, t = effective(r)
            add(side, r["id"], e, t, r.get("citation", ""), r.get("status", "unverified"))
            if r["effect"] == "conditional" and r.get("status") == "reviewed":
                conds += [c for c in r.get("conditions", []) if c not in conds]
    if base["from"] and base["to"]:
        for r in pack.rules:
            if r["side"] == "pair" and pack._covers(pack.expand(r["from"]), base["from"]) and pack._covers(pack.expand(r["to"]), base["to"]) and ("*" in r["classes"] or set(r["classes"]) & set(classes)):
                e, t = effective(r)
                add("pair", r["id"], e, t, r.get("citation", ""), r.get("status", "unverified"))
                if r["effect"] == "conditional" and r.get("status") == "reviewed":
                    conds += [c for c in r.get("conditions", []) if c not in conds]
    unreviewed = any(x["status"] != "reviewed" for x in reasons)
    return {**base, "decision": worst, "reasons": reasons, "conditions": conds, "unreviewed": unreviewed,
            "needs_ack": worst in ("hold", "conditional"), "can_grant": worst != "refuse"}


class JurisdictionRules:
    """The rules packs of one Engine: ``<engine>/jurisdiction/packs/<version>.json`` and ``active.txt``. Nothing is overwritten or deleted."""

    def __init__(self, engine_dir: str):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "jurisdiction")
        self.packs_dir = os.path.join(self.dir, "packs")
        self.active_path = os.path.join(self.dir, "active.txt")

    def _path(self, version): return os.path.join(self.packs_dir, f"{version}.json")

    def versions(self) -> list[str]:
        try:
            return sorted(f[:-5] for f in os.listdir(self.packs_dir) if f.endswith(".json"))
        except OSError:
            return []

    def active_version(self) -> str:
        try:
            with open(self.active_path, encoding="utf-8") as f:
                v = f.read().strip()
            return v if v and os.path.isfile(self._path(v)) else ""
        except OSError:
            return ""

    def active(self) -> Pack:
        v = self.active_version()
        if v:
            try:
                with open(self._path(v), encoding="utf-8") as f:
                    return Pack(json.load(f))
            except (OSError, ValueError, PtError):
                pass                                            # a damaged active pack falls back to the baseline, which is the strict one
        return Pack.baseline()

    def import_pack(self, doc: dict, activate: bool = True) -> dict:
        pack = Pack(doc)
        os.makedirs(self.packs_dir, mode=0o700, exist_ok=True)
        p = self._path(pack.version)
        text = json.dumps(doc, indent=2, ensure_ascii=False, sort_keys=True)
        if os.path.exists(p):
            if open(p, encoding="utf-8").read() != text:
                raise PtError(PtErr.E_PARSE, f"version {pack.version} is already on file with different content: a pack is never overwritten, give the new one a new version")
        else:
            fd, tmp = tempfile.mkstemp(dir=self.packs_dir, prefix=".tmp-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(tmp, 0o600)
            os.replace(tmp, p)
        if activate:
            self.activate(pack.version)
        return {**pack.summary(), "active": activate}

    def activate(self, version: str) -> dict:
        if not isinstance(version, str) or not _VERSION.match(version) or not os.path.isfile(self._path(version)):
            raise PtError(PtErr.E_NOTFOUND, "no such pack version on file")
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        with open(self.active_path, "w", encoding="utf-8") as f:
            f.write(version + "\n")
        os.chmod(self.active_path, 0o600)
        return self.active().summary()

    def summary(self) -> dict:
        a = self.active()
        return {"active": a.summary(), "baseline": a.version == Pack.baseline().version and not self.active_version(), "history": self.versions()}
