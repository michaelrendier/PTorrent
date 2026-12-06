"""`.ptorrent` parse + validate. Pure Python.

Fail-closed, matching libptorrent's documented choices:
  - corpus job with neither `txt` nor `urls`   -> rejected at parse
  - corpus job with no `bin`                    -> rejected at parse
  - evaluation with no J method                 -> rejected at parse
  - unmodelled JSON fields                      -> retained (self.raw), never discarded

Spec v1.2 additions modelled: `crawl` block, `distribution` block, `security.labels`.
"""
from __future__ import annotations

import re

import json
from dataclasses import dataclass, field
from enum import Enum

from . import countries as _countries
from . import disclosure as _disclosure
from . import labels as _labels
from ._util import is_iso_date
from .errors import PtErr, PtError


class JobType(str, Enum):
    CORPUS = "corpus"
    DATASET = "dataset"
    TRANSFER = "transfer"
    PHONEBOOK = "phonebook"
    EVALUATION = "evaluation"


class JMethod(str, Enum):
    NONE = "none"
    COL = "j_col"
    NUM_DEN = "j_num_den"
    EXPR = "j_expr"
    FN = "fn"


_DEFAULT_CRAWL_POLITENESS = {
    "ua": "Mozilla/5.0 (compatible; PtorrentBot/1.0; +https://github.com/michaelrendier/PTorrent)",
    "robots_ua": None,
    "respect_robots": True,
    "on_robots_unreachable": "allow",   # allow | deny
    "default_delay_s": 1.0,
    "max_delay_s": 30.0,
    "max_concurrent_per_host": 1,
    "global_concurrency": 8,
    "jitter": True,
    "obey_retry_after": True,
    "accept_language": "en",
    "send_from_header": True,
    "host_ua": {},
    "backoff": {"on": [429, 503], "base_s": 2, "max_s": 300, "give_up_after": 5},
}
_DEFAULT_CRAWL_HTTP = {
    "timeout_s": 15,
    "max_bytes_per_page": 64_000_000,        # ASSIGNED (was 2,000,000, which cut Livy); a larger page is an ERROR, never a part
    "accept": ["text/html", "application/json", "text/plain"],
    "range_resume": True,
    "conditional": True,
    "cache": "etag",
}
_DEFAULT_CRAWL_SCOPE = {
    "allow_hosts": [], "allow_paths": [], "deny_paths": [],
    "max_depth": 0, "max_pages": 500, "same_host_only": True, "follow": "none",
}
_DEFAULT_EXTRACT = {
    "html": {"strip": ["script", "style", "nav", "header", "footer", "aside",
                        "noscript", "form", "button"],
             "main_selector": None, "min_chars": 40},
    "json": {"pointer": None, "fields": []},
}


def _merge(default: dict, override) -> dict:
    out = json.loads(json.dumps(default))
    if isinstance(override, dict):
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = _merge(out[k], v)
            else:
                out[k] = v
    return out


@dataclass
class PtFile:
    raw: dict
    version: str
    type: JobType
    name: str
    color: str
    description: str
    bin: str = ""
    txt: str = ""
    requires_bin: str = ""
    primary_tags: list = field(default_factory=list)
    primary_weight: float = 1.0
    context_weight: float = 1.0
    urls: list = field(default_factory=list)          # [{tag,url}]
    source: dict = field(default_factory=dict)
    phonebook: dict = field(default_factory=dict)
    security: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    distribution: dict = field(default_factory=dict)
    evaluation: dict = field(default_factory=dict)
    crawl: dict = field(default_factory=dict)
    data_model: dict = field(default_factory=dict)

    # ── derived ──
    @property
    def j_method(self) -> JMethod:
        ev = self.evaluation
        if ev.get("j_col"):
            return JMethod.COL
        if ev.get("j_num_col") and ev.get("j_den_col"):
            return JMethod.NUM_DEN
        if ev.get("j_expr"):
            return JMethod.EXPR
        if ev.get("fn"):
            return JMethod.FN
        return JMethod.NONE

    @property
    def security_level(self) -> int:
        return int(self.security.get("level", 0)) if self.security else 0

    @property
    def tlp(self) -> str:
        return _labels.tlp_of(self.security)

    @property
    def seed_listing(self) -> str:
        return (self.distribution or {}).get("seed_listing", "off")

    def crawl_seeds(self) -> list[dict]:
        """Effective seed list: crawl.seeds, else embedded urls[], else []."""
        if self.crawl.get("seeds"):
            return list(self.crawl["seeds"])
        return [dict(u) for u in self.urls]

    def embargoed(self, today_iso: str) -> bool:
        e = (self.security or {}).get("embargo_until", "")
        return bool(e) and today_iso < e

    def to_snapshot_security(self) -> dict:
        s = self.security or {}
        return {
            "level": self.security_level,
            "classification": s.get("classification", "public"),
            "embargo_until": s.get("embargo_until", ""),
            "contact_orcid": s.get("contact_orcid", ""),
            "tlp": self.tlp,
            "acknowledge_required": bool(s.get("acknowledge_required", False)),
        }


def _check_sanitize(san) -> None:
    """``sanitize``: {dialect, regex: {name: regex}, action: {name: what happens to a match}, script}.  Every expression must be one this engine can compile."""
    from .sanitizers import ACTIONS
    if not isinstance(san, dict) or not isinstance(san.get("regex", {}), dict) or not isinstance(san.get("action", {}), dict):
        raise PtError(PtErr.E_PARSE, "sanitize: {regex: {name: regex}, action: {name: action}}")
    for name, rx in san.get("regex", {}).items():
        if not isinstance(rx, str) or len(rx) > 2000:
            raise PtError(PtErr.E_PARSE, f"sanitize.regex[{name!r}]: a regular expression of at most 2000 characters")
        try:
            re.compile(rx)
        except re.error as e:
            raise PtError(PtErr.E_PARSE, f"sanitize.regex[{name!r}] does not compile: {e}") from None
        if san.get("action", {}).get(name) not in ACTIONS:
            raise PtError(PtErr.E_PARSE, f"sanitize.action[{name!r}] must be one of {', '.join(ACTIONS)}")


def _need(obj: dict, key: str, kind=str):
    if key not in obj:
        raise PtError(PtErr.E_PARSE, f"missing required field {key!r}")
    v = obj[key]
    if not isinstance(v, kind):
        raise PtError(PtErr.E_TYPE, f"field {key!r} must be {kind.__name__}")
    return v


def normalise_crawl(craw: dict | None) -> dict:
    """A crawl block with every default filled in. A file with no ``crawl`` section (an evaluation job that names a ``source``) still gets one when the crawler is built:
    politeness is the set of rules that keeps a crawler from hammering a site (delay between requests, how many at once, robots.txt, back-off), and having none is not a reason to fail."""
    craw = craw or {}
    return {
        "seeds": list(craw.get("seeds", [])),
        "resolution": craw.get("resolution", ["declared_api", "known_api", "sitemap", "feed", "html"]),
        "scope": _merge(_DEFAULT_CRAWL_SCOPE, craw.get("scope")),
        "politeness": _merge(_DEFAULT_CRAWL_POLITENESS, craw.get("politeness")),
        "http": _merge(_DEFAULT_CRAWL_HTTP, craw.get("http")),
        "extract": _merge(_DEFAULT_EXTRACT, craw.get("extract")),
    }


def parse(text: str) -> PtFile:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        raise PtError(PtErr.E_PARSE, f"line {e.lineno} col {e.colno}: {e.msg}") from None
    if not isinstance(obj, dict):
        raise PtError(PtErr.E_TYPE, "top-level value must be an object")

    ver = str(obj.get("ptorrent_version", "1.0"))
    tname = _need(obj, "type")
    try:
        jtype = JobType(tname)
    except ValueError:
        raise PtError(PtErr.E_PARSE, f"unknown type {tname!r}") from None

    pf = PtFile(
        raw=obj,
        version=ver,
        type=jtype,
        name=_need(obj, "name"),
        color=obj.get("color", "gold"),
        description=obj.get("description", ""),
        bin=obj.get("bin", ""),
        txt=obj.get("txt", ""),
        requires_bin=obj.get("requires_bin", ""),
        primary_tags=list(obj.get("primary_tags", [])),
        primary_weight=float(obj.get("primary_weight", 1.0)),
        context_weight=float(obj.get("context_weight", 1.0)),
        urls=[{"tag": u.get("tag", ""), "url": u["url"]}
              for u in obj.get("urls", []) if isinstance(u, dict) and u.get("url")],
        source=dict(obj.get("source", {})),
        phonebook=dict(obj.get("phonebook", {})),
        security=dict(obj.get("security", {})),
        resources=dict(obj.get("resources", {})),
        distribution=dict(obj.get("distribution", {})),
        evaluation=dict(obj.get("evaluation", {})),
        data_model=dict(obj.get("data_model", {})),
    )

    # normalise the crawl block against defaults
    craw = obj.get("crawl", {})
    if craw or jtype in (JobType.CORPUS, JobType.DATASET, JobType.TRANSFER):
        pf.crawl = normalise_crawl(craw)

    _validate(pf)
    return pf


def _validate(pf: PtFile) -> None:
    if pf.type in (JobType.CORPUS, JobType.TRANSFER):
        if not pf.bin and not pf.requires_bin:
            raise PtError(PtErr.E_PARSE, "corpus/transfer job needs `bin` (or `requires_bin`)")
    if pf.type == JobType.CORPUS:
        if not pf.txt and not pf.urls and not pf.crawl.get("seeds"):
            raise PtError(PtErr.E_PARSE, "corpus job has neither `txt`, `urls`, nor `crawl.seeds`")
    if "auto" in pf.evaluation and not isinstance(pf.evaluation["auto"], bool):
        raise PtError(PtErr.E_PARSE, "evaluation.auto must be true or false (run the evaluation automatically when the data has arrived)")
    if pf.type == JobType.EVALUATION and pf.evaluation.get("modules") is not None:
        from . import modules as _modules
        _modules.parse_modules(pf.evaluation)                         # fail-closed: every module is validated at parse time
    if pf.type == JobType.EVALUATION:
        if pf.j_method is JMethod.NONE and not pf.evaluation.get("modules"):
            raise PtError(PtErr.E_PARSE,
                          "evaluation job declares no J method (j_col / j_num_col+j_den_col / j_expr / fn)")
    san = pf.raw.get("sanitize")
    if san is not None:
        _check_sanitize(san)
    if pf.type == JobType.PHONEBOOK and not pf.phonebook.get("dataset_url"):
        raise PtError(PtErr.E_PARSE, "phonebook entry needs phonebook.dataset_url")

    # security block
    s = pf.security
    if s:
        lvl = int(s.get("level", 0))
        if lvl not in (0, 1, 2, 3):
            raise PtError(PtErr.E_PARSE, f"security.level {lvl} not in 0..3")
        if lvl >= 1 and not s.get("labels"):
            raise PtError(PtErr.E_PARSE, "security.level >= 1 requires a `security.labels` block")
        if s.get("classification", "public") != "public" and not (s.get("labels") or {}).get("tlp"):
            raise PtError(PtErr.E_PARSE, "non-public classification requires security.labels.tlp")
        e = s.get("embargo_until", "")
        if e and not is_iso_date(e):
            raise PtError(PtErr.E_PARSE, f"security.embargo_until {e!r} is not YYYY-MM-DD")
        if s.get("labels"):
            _labels.require_valid(s["labels"])
        if lvl >= 2 and not s.get("contact_orcid"):
            raise PtError(PtErr.E_PARSE, "security.level >= 2 requires security.contact_orcid")
        _validate_cyber_labels(s)

    # distribution block
    d = pf.distribution
    if d and d.get("seed_listing", "off") not in ("off", "opt-in"):
        raise PtError(PtErr.E_PARSE, "distribution.seed_listing must be 'off' or 'opt-in'")

    # crawl politeness sanity
    pol = pf.crawl.get("politeness", {})
    if pol and pol.get("on_robots_unreachable") not in ("allow", "deny"):
        raise PtError(PtErr.E_PARSE, "crawl.politeness.on_robots_unreachable must be 'allow' or 'deny'")


def _validate_cyber_labels(s: dict) -> None:
    """The cybersecurity-track labels (wiki/Cybersecurity-Seeds.md). A file only LABELS: it can say a responsible disclosure is in progress, never
    that it has been released; the seeding engine holds and releases (Engine.seed / Engine.disclosure_check)."""
    track = s.get("track", "general")
    if track not in ("general", "cybersecurity"):
        raise PtError(PtErr.E_PARSE, f"security.track {track!r} must be 'general' or 'cybersecurity'")
    disc, jur = s.get("disclosure"), s.get("jurisdiction")
    if disc is not None:
        if not isinstance(disc, dict):
            raise PtError(PtErr.E_PARSE, "security.disclosure must be an object")
        if disc.get("status") not in _disclosure.DISCLOSURE_STATUSES:
            raise PtError(PtErr.E_PARSE, "security.disclosure.status must be 'not_applicable' or 'in_progress' (release is decided by the seeding engine, not written in a file)")
        cve = disc.get("cve_id", "")
        if cve and not _disclosure.CVE_RE.match(str(cve)):
            raise PtError(PtErr.E_PARSE, f"security.disclosure.cve_id {cve!r} is not CVE-YYYY-NNNN+")
        ro = disc.get("reported_on", "")
        if ro and not is_iso_date(ro):
            raise PtError(PtErr.E_PARSE, f"security.disclosure.reported_on {ro!r} is not YYYY-MM-DD")
    if jur is not None:
        if not isinstance(jur, dict):
            raise PtError(PtErr.E_PARSE, "security.jurisdiction must be an object")
        c = jur.get("researcher_country", "")
        if c and not _countries.valid(c):
            raise PtError(PtErr.E_PARSE, f"security.jurisdiction.researcher_country {c!r} is not an ISO 3166-1 alpha-2 code (capital letters, e.g. US)")
        if "acknowledged" in jur and not isinstance(jur["acknowledged"], bool):
            raise PtError(PtErr.E_PARSE, "security.jurisdiction.acknowledged must be true or false")
    if track == "cybersecurity":
        if not (s.get("labels") or {}).get("tlp"):
            raise PtError(PtErr.E_PARSE, "cybersecurity track requires an explicit security.labels.tlp")
        if not (isinstance(disc, dict) and disc.get("status")):
            raise PtError(PtErr.E_PARSE, "cybersecurity track requires security.disclosure.status")
        if not (isinstance(jur, dict) and _countries.valid(jur.get("researcher_country")) and jur.get("acknowledged") is True):
            raise PtError(PtErr.E_PARSE, "cybersecurity track requires security.jurisdiction with researcher_country and acknowledged: true")


def load(path: str) -> PtFile:
    with open(path, encoding="utf-8") as f:
        return parse(f.read())
