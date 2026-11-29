"""Responsible-disclosure support for cybersecurity seeds (design: wiki/Cybersecurity-Seeds.md, 2026-11-29).

A file with ``security.disclosure.status == "in_progress"`` is HELD: pre-flight refuses it (so ``add`` quarantines it) and ``seed`` refuses it.
The hold ends when the CVE record is PUBLISHED and the researcher on the record matches the researcher using PTorrent. This module does the
check; it does not change any file or job.

The public lookup (tested 2026-11-29): ``GET https://cveawg.mitre.org/api/cve/<CVE-ID>``: 200 with ``cveMetadata.state`` PUBLISHED, or 404
``CVE_RECORD_DNE``. A reserved-but-unpublished ID cannot be told from an unknown one (both read as "not published yet"): the hold stays.

Matching the researcher: the CVE record format has NO ORCID field (``credits[].value`` is free text; ``user`` is a CVE User Registry UUID), so
  * ``orcid``: a DOI or URL in the record's ``references`` also appears in the public ORCID works list of the researcher's iD. Two independent
    public statements agree. This is the only match that uses ORCID.
  * ``name``:  the researcher's family name and given name (or initial) appear together in one ``credits[].value``. Weak: free text.
  * ``none``:  neither. The hold stays, and the reason says so.

Safety of the network use: only two fixed hosts are ever contacted, and the CVE id and ORCID iD are validated against strict patterns BEFORE they
are placed in a URL, so a value cannot steer the request elsewhere. Every request carries a Mozilla user agent, a 15 s timeout and a 2 MB cap.
"""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from ._util import now_iso, orcid_checksum_ok
from .errors import PtErr, PtError

CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")
CVE_API = "https://cveawg.mitre.org/api/cve/"
CVE_PAGE = "https://www.cve.org/CVERecord?id="
ORCID_API = "https://pub.orcid.org/v3.0/"
DISCLOSURE_STATUSES = ("not_applicable", "in_progress")      # a FILE only labels; "released" is the seeding engine's decision and is never written in a file
MATCHES = ("orcid", "name", "rejected", "attested", "none")
VERIFIED_MATCHES = ("orcid", "name", "rejected")             # releases the engine itself verified against the public record
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 CVE-check"      # every outbound request carries a Mozilla UA
MAX_BYTES = 2_000_000
TIMEOUT_S = 15.0


def fetch_json(url: str, timeout: float = TIMEOUT_S) -> tuple[int, object]:
    """GET ``url`` and return ``(status, decoded JSON or None)``. 404 is an answer, not an error. Tests replace this function."""
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(MAX_BYTES + 1)
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(MAX_BYTES + 1), e.code
    except (urllib.error.URLError, OSError) as e:
        raise PtError(PtErr.E_IO, f"could not reach {urllib.parse.urlsplit(url).netloc}: {type(e).__name__}") from None
    if len(raw) > MAX_BYTES:
        raise PtError(PtErr.E_IO, "answer too large")
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


# ── normalising identifiers ─────────────────────────────────────────────────────────────────────────────────────────────────
def norm_doi(s: str) -> str:
    s = (s or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if s.startswith(p):
            s = s[len(p):]
    s = urllib.parse.unquote(s).strip().rstrip(".")
    return s if s.startswith("10.") and "/" in s else ""


def doi_of_url(u: str) -> str:
    p = urllib.parse.urlsplit((u or "").strip())
    return norm_doi(p.path.lstrip("/")) if p.netloc.lower() in ("doi.org", "dx.doi.org", "www.doi.org") else ""


def norm_url(u: str) -> str:
    p = urllib.parse.urlsplit((u or "").strip())
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    host = p.netloc.lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}" + (f"?{p.query}" if p.query else "")          # scheme, "www.", fragment and a trailing slash do not matter


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c)).casefold()).strip()


# ── the lookups ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def lookup(cve_id: str, fetch=None) -> dict:
    """Public lookup of one CVE record. ``state`` is PUBLISHED, REJECTED, or NOT_PUBLISHED (404: reserved, or never assigned)."""
    if not isinstance(cve_id, str) or not CVE_RE.match(cve_id):
        raise PtError(PtErr.E_INVAL, f"{cve_id!r} is not a CVE id (CVE-YYYY-NNNN+)")
    status, body = (fetch or fetch_json)(CVE_API + cve_id)
    out = {"cve_id": cve_id, "state": "NOT_PUBLISHED", "published": "", "assigner": "", "credits": [], "references": [], "url": CVE_PAGE + cve_id}
    if status == 404:
        return out
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("cveMetadata"), dict):
        raise PtError(PtErr.E_IO, f"unexpected answer from the CVE service (HTTP {status})")
    meta = body["cveMetadata"]
    if meta.get("cveId") != cve_id:
        raise PtError(PtErr.E_IO, "the CVE service answered for a different id")
    out.update(state=str(meta.get("state") or ""), published=str(meta.get("datePublished") or ""), assigner=str(meta.get("assignerShortName") or ""))
    conts = body.get("containers") if isinstance(body.get("containers"), dict) else {}
    boxes = [conts.get("cna")] + list(conts.get("adp") or [])
    for box in boxes:
        if not isinstance(box, dict):
            continue
        out["credits"] += [c["value"] for c in box.get("credits", []) if isinstance(c, dict) and isinstance(c.get("value"), str)]
        out["references"] += [r["url"] for r in box.get("references", []) if isinstance(r, dict) and isinstance(r.get("url"), str)]
    out["credits"], out["references"] = out["credits"][:100], out["references"][:500]
    return out


def orcid_works(orcid: str, fetch=None) -> dict:
    """The public works of an ORCID iD as ``{"dois": {...}, "urls": {...}}`` (normalised)."""
    if not isinstance(orcid, str) or not orcid_checksum_ok(orcid):
        raise PtError(PtErr.E_INVAL, f"{orcid!r} is not a valid ORCID iD (ISO 7064 check failed)")
    status, body = (fetch or fetch_json)(f"{ORCID_API}{orcid}/works")
    if status != 200 or not isinstance(body, dict):
        raise PtError(PtErr.E_IO, f"ORCID did not return the works list (HTTP {status})")
    dois, urls = set(), set()

    def take(ext_ids):
        for e in ((ext_ids or {}).get("external-id") or []):
            if not isinstance(e, dict):
                continue
            t, v = str(e.get("external-id-type") or "").lower(), str(e.get("external-id-value") or "")
            if t == "doi" and norm_doi(v):
                dois.add(norm_doi(v))
            elif t in ("uri", "url") and norm_url(v):
                urls.add(norm_url(v))
            u = (e.get("external-id-url") or {}).get("value") if isinstance(e.get("external-id-url"), dict) else None
            if u and norm_url(u):
                urls.add(norm_url(u))
    for g in body.get("group") or []:
        if not isinstance(g, dict):
            continue
        take(g.get("external-ids"))
        for ws in g.get("work-summary") or []:
            if isinstance(ws, dict):
                take(ws.get("external-ids"))
                u = (ws.get("url") or {}).get("value") if isinstance(ws.get("url"), dict) else None
                if u and norm_url(u):
                    urls.add(norm_url(u))
                    if doi_of_url(u):
                        dois.add(doi_of_url(u))
    return {"dois": dois, "urls": urls}


def name_matches(name: str, credit: str) -> bool:
    """Family name (the last word of ``name``) as a whole word AND the given name or its initial as a whole word, in one credit string."""
    parts = _fold(name).split()
    if len(parts) < 2:
        return False
    given, family = parts[0], parts[-1]
    words = _fold(credit).split()
    return family in words and (given in words or given[0] in words)


def match(record: dict, name: str = "", orcid: str = "", fetch=None) -> dict:
    """How well the researcher matches the record: ``{"match": "orcid"|"name"|"none", "evidence": [...]}``."""
    note = ""
    if orcid:
        try:
            w = orcid_works(orcid, fetch)
        except PtError as e:                                  # ORCID unreachable or the iD invalid: say so, and still try the name
            w, note = None, f"ORCID works could not be read ({e.detail}); matched by name only"
        if w is not None:
            ref_dois = {d for d in (doi_of_url(u) for u in record["references"]) if d}
            ref_urls = {n for n in (norm_url(u) for u in record["references"]) if n}
            hits = sorted((w["dois"] & ref_dois) | (w["urls"] & ref_urls))
            if hits:
                return {"match": "orcid", "evidence": hits[:5], "note": ""}
    hit = [c[:200] for c in record["credits"] if name and name_matches(name, c)]
    if hit:
        return {"match": "name", "evidence": hit[:3], "note": note}
    return {"match": "none", "evidence": [], "note": note}


def _clean_note(note) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(note or "")).strip()[:200]


def attest(cve_id: str = "", label_cve: str = "", outcome: str = "assigned", note: str = "") -> dict:
    """Release on the researcher's ATTESTATION. No network: an assigned-but-unpublished ID has no public record, and the portal that shows an assignment or a
    refusal needs the researcher's own login, so the engine cannot verify either. The request the researcher follows is to wait for assignment, not publication
    (Cody, 2026-11-29); and a REJECTION or REFUSAL also releases, because then there is nothing left to wait for (Cody, same day).

    ``outcome``: "assigned" (needs the CVE id) or "rejected" (the request was rejected or refused; the id is optional, ``note`` may hold a request or reference number).
    Recorded as ``match: attested``, distinct from a verified release."""
    if outcome not in ("assigned", "rejected"):
        raise PtError(PtErr.E_INVAL, "outcome must be 'assigned' or 'rejected' (rejected includes refused)")
    if outcome == "assigned" or cve_id:
        if not isinstance(cve_id, str) or not CVE_RE.match(cve_id):
            raise PtError(PtErr.E_INVAL, f"{cve_id!r} is not a CVE id (CVE-YYYY-NNNN+)")
        if label_cve and label_cve != cve_id:
            raise PtError(PtErr.E_INVAL, f"the file records {label_cve}, not {cve_id}: correct the file or the id")
    assigned = outcome == "assigned"
    return {"cve_id": cve_id or "", "state": "ASSIGNED_ATTESTED" if assigned else "REJECTED_ATTESTED", "outcome": outcome, "published": "", "assigner": "",
            "url": (CVE_PAGE + cve_id) if cve_id else "", "checked_at": now_iso(), "match": "attested", "evidence": [], "note": "", "reference": _clean_note(note),
            "released": True, "country": "", "official": "",
            "reason": ("Released on your attestation that the CVE Numbering Authority assigned this ID. Not verified: an assigned ID has no public record until it is published. Run Check CVE later to verify."
                       if assigned else "Released on your attestation that the request was rejected or refused: nothing is pending, so there is nothing to wait for.")}


def official_note(country: str) -> str:
    """What this check can and cannot say about 'officially confirmed' for the researcher's country. Deliberately NOT a table of national bodies yet:
    only what the sources read on 2026-11-29 support (wiki/Cybersecurity-Seeds.md section 5); which authority counts as official per country is Cody's decision."""
    if not country:
        return "No researcher country on the file: the check is the CVE Program's public record only."
    return (f"Country {country}: this check confirms against the CVE Program's public record (any CNA, including national ones, publishes there; MITRE is the CNA of last resort "
            "for every country). Whether another national body must also confirm is not decided yet and is not checked here.")


def check(cve_id: str, name: str = "", orcid: str = "", fetch=None, country: str = "") -> dict:
    """The whole check. ``released`` is True only for a PUBLISHED record whose researcher matches by ORCID or by name; ``reason`` always says why not."""
    rec = lookup(cve_id, fetch)
    res = {"cve_id": rec["cve_id"], "state": rec["state"], "published": rec["published"], "assigner": rec["assigner"], "url": rec["url"],
           "checked_at": now_iso(), "match": "none", "evidence": [], "note": "", "released": False, "reason": "",
           "country": country, "official": official_note(country)}
    if rec["state"] == "NOT_PUBLISHED":
        res["reason"] = "No published record yet (reserved and awaiting disclosure, or not assigned). The hold stays."
    elif rec["state"] == "REJECTED":
        res.update(match="rejected", released=True, outcome="rejected",
                   reason="The CVE record is REJECTED: nothing is pending, so there is nothing to wait for. The hold lifts.")
    elif rec["state"] != "PUBLISHED":
        res["reason"] = f"The record is {rec['state'] or 'in an unknown state'}, not PUBLISHED. The hold stays."
    else:
        m = match(rec, name, orcid, fetch)
        res.update(match=m["match"], evidence=m["evidence"], note=m["note"])
        if m["match"] == "none":
            res["reason"] = ("The record is PUBLISHED but nothing links it to you: no reference matches your ORCID works and no credit names you. "
                             "The hold stays. Add your paper's DOI to your ORCID record, or ask for a credit.")
        else:
            res["released"] = True
            res["outcome"] = "assigned"
            res["reason"] = f"PUBLISHED, and matched to you by {'your ORCID works' if m['match'] == 'orcid' else 'name only (weak)'}."
    return res
