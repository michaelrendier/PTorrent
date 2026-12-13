"""The .ptorrent editor's document logic, with no Qt: turn the form's answers into a document and back.

The CORE is the authority. The security block is derived by the daemon's ``ptorrent_build`` (``ptorrent_core.wizard.build``); a file is accepted only
if the core parses it (``preflight`` to check, ``library_file`` to save). What this module adds is the merge: any key in a loaded file that the form does
not model is KEPT as it was (spec §0: unknown fields are never discarded), as the web editor does.
"""
import copy
import json
import re

TYPES = {"corpus": "A list of web pages to read and study into a bin (a checkpoint file).", "dataset": "Structured data pulled from an API or archive.",
         "transfer": "Carry on learning from an earlier bin (transfer-learning chain).", "evaluation": "How to measure a dataset: your J-ratio and σ-face method, run where the data lives.",
         "phonebook": "A catalogue entry that points to a dataset."}
COLORS = ["gold", "blue", "red", "green", "purple", "cyan", "orange", "silver"]
SOURCE_MODES = ["rest", "tap_adql", "file_list", "zip", "stream", "s3_fits", "fits", "fits_table", "hdf5", "votable", "mrt", "github_repo"]
RESOLUTION = ["declared_api", "known_api", "sitemap", "feed", "html"]
TLPS = ["CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED"]
HAZARDS = {"crypto_exploitable": "reveals exploitable structure in a deployed crypto system", "exploit_code": "contains exploit code / malware / attack tooling",
           "credentials": "contains credentials, keys, or breach data", "poisonable": "poisonable training/eval set, or a known-poisoned / adversarial dataset",
           "side_channel": "side-channel / HSM / hardware-attack measurements", "prepub_vuln": "pre-publication vulnerability research"}
SIGMA_TABLE = {"½": "causality", "1": "Yang-Mills", "2": "gravity", "∞": "BH interior"}
TOP = ["ptorrent_version", "type", "name", "description", "color", "bin", "requires_bin", "primary_tags", "source", "crawl", "distribution", "security", "resources", "evaluation", "phonebook", "data_model", "sanitize"]
MODELLED = {"source": ["mode", "endpoint", "format", "query", "url", "value_col", "pagination", "total_known"], "data_model": ["type", "dimensions", "units", "native_format", "access"],
            "evaluation": ["methodology", "j_col", "j_num_col", "j_den_col", "j_expr", "j_expr_cols", "fn", "fn_params", "prediction", "J_ambient", "max_rows", "σ_table", "modules", "auto"],
            "phonebook": ["dataset_url", "license", "citation", "maintainer", "size_records", "size_gb"], "distribution": ["seed_listing", "trackers"]}
FILE_NAME = re.compile(r"[^a-z0-9]+")


def slug(text, n=48):
    return FILE_NAME.sub("-", str(text or "").lower()).strip("-")[:n] or "untitled"


def clean(v):
    """Drop empty text, None, NaN, empty lists and objects; keep False and 0 (the web editor's ``clean``)."""
    if isinstance(v, list):
        out = [clean(x) for x in v]
        return [x for x in out if x is not None]
    if isinstance(v, dict):
        out = {k: clean(x) for k, x in v.items()}
        out = {k: x for k, x in out.items() if x is not None}
        return out or None
    if v is None or v == "" or (isinstance(v, float) and v != v):
        return None
    return v


def fresh():
    return {"type": "corpus", "name": "", "description": "", "color": "gold", "primary_tags": [], "bin": "", "requires_bin": "", "seeds": [], "source": {}, "data_model": {}, "evaluation": {},
            "phonebook": {}, "hazards": [], "level3_test": None, "atlas_offensive": True, "embargo_until": "", "contact_orcid": "", "cwe": [], "cvss": {}, "cve_id": "", "lawful_basis": "",
            "seed_listing": "off", "trackers": [], "resources": {}, "crawl": {}, "sanitize": {"rules": [], "script": ""}, "raw": None, "keep_security": False}


def parse_seeds(text):
    """``TAG url`` per line (or just a url) -> [{tag, url}]."""
    out = []
    for line in (text or "").splitlines():
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        if len(parts) == 1 or parts[0].startswith(("http://", "https://")):
            out.append({"tag": "", "url": parts[0] if parts[0].startswith("http") else line.strip()})
        else:
            out.append({"tag": parts[0], "url": parts[1].strip()})
    return out


def seeds_text(seeds):
    return "\n".join(f"{s.get('tag', '')} {s.get('url', '')}".strip() for s in seeds or [])


def sanitize_block(state, rules):
    """The ``sanitize`` block: every chosen expression written out in full (the .ptorrent defines it, not the window); hand-written ones in a loaded file are kept."""
    chosen = set(state.get("rules") or [])
    regex, action = {}, {}
    for r in rules:
        if r["id"] in chosen:
            for i, rx in enumerate(r["regex"]):
                regex[r["names"][i]] = rx
                action[r["names"][i]] = r["actions"][i]
    for n, x in (state.get("extra") or {}).items():
        if n not in regex:
            regex[n] = x["regex"]
            if x.get("action"):
                action[n] = x["action"]
    script = str(state.get("script") or "")
    out = {}
    if regex:
        out.update({"dialect": "python-re", "regex": regex, "action": action})
    if script.strip():
        out["script"] = script
    return out or None


def read_sanitize(block, rules):
    """The form state a loaded ``sanitize`` block corresponds to: the ids whose every expression is present unchanged, the rest as ``extra``."""
    blk = block if isinstance(block, dict) else {}
    regex, action = blk.get("regex") or {}, blk.get("action") or {}
    ids, used = [], set()
    for r in rules:
        if r["names"] and all(regex.get(n) == r["regex"][i] for i, n in enumerate(r["names"])):
            ids.append(r["id"])
            used.update(r["names"])
    extra = {n: {"regex": x, "action": action.get(n, "")} for n, x in regex.items() if n not in used}
    return {"rules": ids, "extra": extra, "script": blk.get("script", "")}


def build(a, rules=(), security=None):
    """Document from the form state ``a``. ``security`` is the block the core derived (``ptorrent_build``), or None for none; unmodelled keys of ``a['raw']`` are retained."""
    t = a.get("type") or "corpus"
    name = str(a.get("name") or "").strip()
    doc = {"ptorrent_version": "1.2", "type": t, "name": name, "description": str(a.get("description") or "").strip(), "color": a.get("color") or "gold", "primary_tags": list(a.get("primary_tags") or [])}
    if t in ("corpus", "transfer"):
        doc["bin"] = (a.get("bin") or "").strip() or f"monad_{slug(name, 32)}.bin"
    if a.get("requires_bin"):
        doc["requires_bin"] = a["requires_bin"].strip()
    seeds = [{"tag": s.get("tag", ""), "url": s["url"].strip()} for s in a.get("seeds") or [] if s and s.get("url")]
    crawl = copy.deepcopy(a.get("crawl") or {})
    if seeds:
        crawl["seeds"] = seeds
    else:
        crawl.pop("seeds", None)
    if crawl:
        doc["crawl"] = crawl
    for key in ("source", "data_model"):
        v = clean(a.get(key))
        if v:
            doc[key] = v
    if t == "evaluation":
        ev = clean(a.get("evaluation")) or {}
        doc["evaluation"] = {**ev, "σ_table": SIGMA_TABLE}
    pb = clean(a.get("phonebook"))
    if t == "phonebook" and pb:
        doc["phonebook"] = pb
    if security:
        doc["security"] = security
    san = sanitize_block(a.get("sanitize") or {}, rules)
    if t in ("corpus", "dataset", "transfer") and san:
        doc["sanitize"] = san
    listing = a.get("seed_listing") or "off"
    if ((doc.get("security") or {}).get("labels") or {}).get("tlp", "CLEAR") != "CLEAR":
        listing = "off"
    doc["distribution"] = {"seed_listing": listing, "trackers": list(a.get("trackers") or [])}
    res = clean(a.get("resources"))
    if res:
        doc["resources"] = res
    return retain(a.get("raw"), doc)


def retain(raw, doc):
    if not isinstance(raw, dict):
        return doc
    for k, v in raw.items():
        if k not in TOP and k not in doc:
            doc[k] = copy.deepcopy(v)
    for blk, keys in MODELLED.items():
        if isinstance(raw.get(blk), dict) and isinstance(doc.get(blk), dict):
            for k, v in raw[blk].items():
                if k not in keys and k not in doc[blk]:
                    doc[blk][k] = copy.deepcopy(v)
    return doc


def read(doc, rules=()):
    """Form state from a document (the inverse of :func:`build` for the modelled fields); the document itself is kept as ``raw``."""
    a = fresh()
    d = copy.deepcopy(doc) if isinstance(doc, dict) else {}
    a.update(type=d.get("type", "corpus"), name=d.get("name", ""), description=d.get("description", ""), color=d.get("color", "gold"), primary_tags=list(d.get("primary_tags") or []),
             bin=d.get("bin", ""), requires_bin=d.get("requires_bin", ""), source=d.get("source") or {}, data_model=d.get("data_model") or {}, evaluation={k: v for k, v in (d.get("evaluation") or {}).items() if k != "σ_table"},
             phonebook=d.get("phonebook") or {}, resources=d.get("resources") or {}, crawl={k: v for k, v in (d.get("crawl") or {}).items() if k != "seeds"},
             seeds=[dict(s) for s in ((d.get("crawl") or {}).get("seeds") or [])], seed_listing=(d.get("distribution") or {}).get("seed_listing", "off"), trackers=list((d.get("distribution") or {}).get("trackers") or []),
             sanitize=read_sanitize(d.get("sanitize"), rules), raw=d, keep_security=bool(d.get("security")))
    return a


def answers_for_core(a):
    """What ``ptorrent_build`` (wizard.build) needs to derive the security block."""
    ans = {"type": a.get("type") or "corpus", "name": a.get("name") or "untitled", "color": a.get("color") or "gold", "description": a.get("description") or "",
           "primary_tags": list(a.get("primary_tags") or []), "bin": a.get("bin") or "", "seeds": [s for s in a.get("seeds") or [] if s.get("url")], "source": clean(a.get("source")) or {},
           "hazards": list(a.get("hazards") or []), "level3_test": a.get("level3_test"), "atlas_offensive": a.get("atlas_offensive", True),
           "embargo_until": a.get("embargo_until", ""), "contact_orcid": a.get("contact_orcid", ""), "lawful_basis": a.get("lawful_basis", "")}
    for k in ("cwe", "cvss", "cve_id"):
        if a.get(k):
            ans[k] = a[k]
    if a.get("evaluation") and ans["type"] == "evaluation":
        ans["evaluation"] = {k: v for k, v in a["evaluation"].items()}
    return ans


def dumps(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False)
