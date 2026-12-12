"""The site scout (2026-12-05): read how a site asks to be treated and turn the words into a politeness profile.

For one site it reads, in this order, and only what robots.txt leaves open:
  robots.txt (Crawl-delay, Request-rate, Disallow, Sitemap)  ->  the home page (links, feeds)  ->  the few linked pages whose address or text says
  api / developer / terms / policy / usage / data / download / licence / dump / rate  ->  a short list of well-known API doors.
Every field of the profile is either READ (it carries the sentence or line it came from) or BASE (the default, nothing was found).
Nothing is fitted: BASE is the Prime Directive standard of one request at a time, 5 s apart (ASSIGNED).

Rules (Cody, 2026-12-05):
  * A faster rate than BASE is used only when the site's own text states it, and, for a rate stated in prose (a policy page), only while our User-Agent is compliant
    with that site's policy (useragent.compliant, or: the site's text asks only for contact details and our string carries one).  A robots.txt Crawl-delay / Request-rate is the site's direct request and is honoured whichever way it points.
  * Several stated rates (often one per class of client) -> the SLOWEST wins.  Ambiguous -> slower.
  * A door robots.txt closes, or a login / key / paywall, is recorded and never opened.  robots.txt that answers 5xx or cannot be reached stops the scout (RFC 9309).
  * Response headers (Retry-After, X-RateLimit-*, RateLimit-*) are recorded as evidence for back-off; they never speed anything up.
  * The scout is itself a crawler: one request at a time, BASE delay between its own requests, the same User-Agent rules as everything else.
Run:  python -m ptorrent_core.scout https://example.org/ [more sites] [--also POLICY_URL ...]      writes ~/.ptorrent/scout/<host>.json and .md
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.robotparser

from . import useragent
from ._util import now_iso

PRODUCT = "PTorrent"
BASE = {"delay_s": 5.0, "parallel": 1}                 # ASSIGNED: the Prime Directive per-host standard
MAX_PAGES = 6                                          # linked policy pages read per site
MAX_BODY = 400_000
MAX_EXTERNAL = 4                                       # policy pages read on OTHER hosts (a site's terms often live with its operator)
_LINK_WORDS = re.compile(r"\b(?:apis?|developers?|terms|policy|policies|usage|robots?|bulk|dumps?|downloads?|licen[cs]e|licensing|rate[- ]limits?|datasets?|open[- ]data|user[- ]agent|copyright|permissions?|mirrors?|legal|conditions)\b", re.I)
PROBES = (("openapi", "/openapi.json"), ("openapi", "/swagger.json"), ("openapi", "/api/openapi.json"), ("wordpress", "/wp-json/"),
          ("mediawiki", "/w/api.php"), ("oai-pmh", "/oai?verb=Identify"), ("vo-tap", "/tap/capabilities"), ("sitemap", "/sitemap.xml"))
RATE_HEADERS = ("retry-after", "ratelimit", "ratelimit-policy", "ratelimit-limit", "ratelimit-remaining", "ratelimit-reset",
                "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset", "x-rate-limit-limit")
PERIOD = {"second": 1.0, "sec": 1.0, "minute": 60.0, "min": 60.0, "hour": 3600.0, "day": 86400.0}
NUMWORD = {"one": 1, "a single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}

_RATE = re.compile(r"(\d[\d,]*|one|a single|two|three|four|five|ten)\s+(?:http\s+)?(?:requests?|calls?|queries|hits)\s*(?:per|/|each|every|a)\s*(?:(\d+)\s*)?(seconds?|secs?|minutes?|mins?|hours?|days?)\b", re.I)
_EVERY = re.compile(r"(?:one|1|a)\s+(?:request|call|query)\s+(?:every|per)\s+(\d+(?:\.\d+)?)\s*(seconds?|secs?|minutes?|mins?)\b", re.I)
_CONTACT = re.compile(r"(?:contact|e-?mail)[^.\n]{0,100}user[- ]?agent|user[- ]?agent[^.\n]{0,140}(?:contact|e-?mail)", re.I)
_KEYWALL = re.compile(r"api[- ]?key|(?:must|need to|have to|please)\s+(?:register|sign up|log ?in)|authentication (?:is )?required|access token", re.I)
_PAYWALL = re.compile(r"subscription required|paywall|subscribe to (?:read|access|download)", re.I)
_HREF = re.compile(r"""<a\b[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_FEED = re.compile(r"""<link\b[^>]*?type\s*=\s*["']application/(?:rss|atom)\+xml["'][^>]*?href\s*=\s*["']([^"']+)["']""", re.I)
# a page held in another: <frame>/<iframe src>, or a redirect written in the page (<meta http-equiv=refresh content="0; url=...">: HyperPhysics' whole home page, 64 bytes)
_FRAME = re.compile(r"""(?:<i?frame\b[^>]*?src\s*=|<meta\b(?=[^>]*http-equiv\s*=\s*["']?refresh)[^>]*?url\s*=)\s*["']?([^"' >]+)""", re.I)
# Words that say the CONTENT may not be taken or passed on (a different question from how fast).  FAILED 2026-12-06: the scout reported HyperPhysics as "nothing stated" while its
# own pages say "It must not be copied or mirrored without authorization": the home page is a frameset (no text, no links) and nothing looked for such words.
# FAILED 2026-12-07: a bare "without permission" or "all rights reserved" was taken as a ban, which marked Wikipedia and Wiktionary (their CC BY-SA licence text says "without permission
# under this licence") and docs.python.org ("All rights reserved" followed by a permission to copy) as copy-restricted.  A restriction now has to forbid an ACT; the weaker words are
# reported separately and gate nothing.
_NOCOPY = re.compile(r"(?:must|may|shall|can)(?: ?not|not) be (?:copied|mirrored|reproduced|redistributed)[^.]{0,80}|mirror(?:ing| sites?)[^.]{0,60}(?:is |are )?(?:prohibited|not (?:permitted|allowed))"
                     r"|no part of (?:the|this) [^.]{0,60}may be reproduced[^.]{0,60}|(?:copying|reproduction|reprinting|redistribution)[^.]{0,80}without (?:prior )?(?:written )?(?:permission|authori[sz]ation)[^.]{0,30}(?:prohibited|forbidden|not (?:permitted|allowed))"
                     r"|無断[^。*]{0,30}(?:できません|禁じ|禁止)", re.I)
_RIGHTS = re.compile(r"all rights (?:to the material )?(?:are )?reserved", re.I)
_LICENCE = re.compile(r"creative commons[^.]{0,80}|\bCC[ -](?:BY(?:-[A-Z]{2})*|0)\b[^.]{0,60}|public domain[^.]{0,60}|GNU Free Documentation License|(?:licensed|released|available) under (?:the )?[^.]{3,80}", re.I)
_TAG = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.I | re.S)


def _h(headers: dict, name: str):
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def plain(body: bytes, ctype: str = "") -> str:
    t = body.decode("utf-8", "replace")
    if "html" in ctype.lower() or t.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        t = _html.unescape(_TAG.sub(" ", t))
    return re.sub(r"[ \t\r\f\v]+", " ", t)


def _snip(text: str, m) -> str:
    a, b = max(0, m.start() - 70), min(len(text), m.end() + 70)
    return re.sub(r"\s+", " ", text[a:b]).strip()


# ── robots.txt ─────────────────────────────────────────────────────────────

def parse_robots(text: str, product: str = PRODUCT) -> dict:
    """The group that names us, else '*': its Disallow/Allow lines, Crawl-delay, Request-rate, and every Sitemap (a Sitemap line is global).  Each value keeps its line."""
    groups, cur, last_ua, sitemaps = [], None, False, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            if not last_ua:
                cur = {"agents": [], "rules": []}
                groups.append(cur)
            cur["agents"].append(v.lower())
            last_ua = True
            continue
        last_ua = False
        if k == "sitemap":
            sitemaps.append(v)
        elif cur is not None and k in ("disallow", "allow", "crawl-delay", "request-rate"):
            cur["rules"].append((k, v, n, raw.strip()))
    pick = next((g for g in groups if any(a != "*" and a in product.lower() for a in g["agents"])), None) or next((g for g in groups if "*" in g["agents"]), None)
    out = {"group": (pick["agents"] if pick else None), "disallow": [], "allow": [], "crawl_delay": None, "request_rate": None, "sitemaps": sitemaps, "closed_all": False}
    for k, v, n, raw in (pick["rules"] if pick else []):
        if k == "disallow" and v:
            out["disallow"].append(v)
        elif k == "allow" and v:
            out["allow"].append(v)
        elif k == "crawl-delay":
            try:
                out["crawl_delay"] = {"delay_s": float(v), "evidence": f"robots.txt line {n}: {raw}"}
            except ValueError:
                pass
        elif k == "request-rate":
            m = re.match(r"(\d+)\s*/\s*(\d+)", v)
            if m and int(m.group(1)):
                out["request_rate"] = {"delay_s": int(m.group(2)) / int(m.group(1)), "evidence": f"robots.txt line {n}: {raw}"}
    out["closed_all"] = "/" in out["disallow"] and "/" not in out["allow"]
    return out


# ── words -> limits ────────────────────────────────────────────────────────

def find_limits(text: str) -> list:
    """Every 'N requests per period' / 'one request every N seconds' in the text, as the gap in seconds between requests, with the sentence."""
    out = []
    for m in _RATE.finditer(text):
        n = m.group(1).lower().replace(",", "")
        n = NUMWORD.get(n) or (int(n) if n.isdigit() else 0)
        unit = m.group(3).lower().rstrip("s") if not m.group(3).lower().startswith("sec") else "second"
        unit = {"min": "minute", "sec": "second"}.get(unit, unit)
        per = PERIOD.get(unit)
        if n and per:
            out.append({"delay_s": per * float(m.group(2) or 1) / n, "evidence": _snip(text, m)})
    for m in _EVERY.finditer(text):
        u = m.group(2).lower()
        out.append({"delay_s": float(m.group(1)) * (60.0 if u.startswith("min") else 1.0), "evidence": _snip(text, m)})
    return out


_TABLE = re.compile(r"<table\b.*?</table>", re.I | re.S)
_ROW = re.compile(r"<tr\b.*?</tr>", re.I | re.S)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.I | re.S)
_UNIT = re.compile(r"\(?\b(?:req(?:uests?)?|calls?|queries)\s*(?:/|per)\s*(sec(?:ond)?s?|min(?:ute)?s?|hours?|days?)\b\)?", re.I)
_UNIDENT = re.compile(r"unidentified|no identifying|anonymous", re.I)
_IDENT = re.compile(r"user[- ]agent|compliant|identified|contact", re.I)


def find_table_limits(raw_html: str) -> list:
    """Rate tables: a header cell that names a unit ('Limit (req/min)'), then one row per class of client whose last cell is a bare number.  Each candidate carries the row's words and a class:
    'unidentified' (no identifying header), 'identified' (a compliant User-Agent / contact), or None (logged-in, bot-flagged, browser: classes we are not)."""
    out = []
    for tb in _TABLE.findall(raw_html):
        rows = [[_html.unescape(_TAG.sub(" ", c)).strip() for c in _CELL.findall(r)] for r in _ROW.findall(tb)]
        unit = next((m for row in rows for cell in row for m in [_UNIT.search(cell)] if m), None)
        if not unit:
            continue
        u = unit.group(1).lower()
        per = 1.0 if u.startswith("sec") else 60.0 if u.startswith("min") else 3600.0 if u.startswith("hour") else 86400.0
        for row in rows:
            if len(row) < 2 or not re.fullmatch(r"\d[\d,]*", row[-1].replace(" ", "")):
                continue
            n = int(row[-1].replace(",", "").replace(" ", ""))
            label = re.sub(r"\s+", " ", " ".join(row[:-1]))
            klass = "unidentified" if _UNIDENT.search(label) else "identified" if _IDENT.search(label) and not re.search(r"authenticated requests", label, re.I) else None
            if n:
                out.append({"delay_s": per / n, "evidence": f"table row: {label} = {n} per {u.rstrip('s')}", "klass": klass})
    return out


def find_flags(text: str) -> dict:
    out = {}
    for name, rx in (("contact_in_user_agent", _CONTACT), ("key_or_login", _KEYWALL), ("paywall", _PAYWALL), ("copy_restriction", _NOCOPY), ("licence_stated", _LICENCE), ("rights_reserved", _RIGHTS)):
        m = rx.search(text)
        if m:
            out[name] = _snip(text, m)
    return out


def decide(candidates_robots: list, candidates_prose: list, compliant: bool) -> dict:
    """The politeness values.  See the module rules.  Returns {delay_s, source, evidence}."""
    d_r = max((c["delay_s"] for c in candidates_robots), default=None)
    pro = list(candidates_prose)
    mine = [c for c in pro if c.get("klass") == ("identified" if compliant else "unidentified")]
    if any(c.get("klass") for c in pro) and mine:                      # a table of classes: only the row for the class we are in
        pro = [c for c in pro if not c.get("klass")] + mine
        pro = [c for c in pro if c.get("klass") or "table row" not in c["evidence"]]
    d_p = max((c["delay_s"] for c in pro), default=None)
    note = []
    if d_p is not None and d_p < BASE["delay_s"] and not compliant:
        note.append(f"prose allows {d_p:g} s but our User-Agent is not compliant with this site's policy: BASE kept")
        d_p = BASE["delay_s"]
    vals = [v for v in (d_r, d_p) if v is not None]
    if not vals:
        return {"delay_s": BASE["delay_s"], "source": "BASE", "evidence": "nothing stated; Prime Directive standard", "notes": note}
    d = max(vals)
    ev = [c["evidence"] for c in candidates_robots + pro if abs(c["delay_s"] - d) < 1e-9]
    return {"delay_s": d, "source": "READ", "evidence": " | ".join(ev[:3]) or "; ".join(note), "notes": note}


# ── driver ─────────────────────────────────────────────────────────────────

class Scout:
    def __init__(self, fetch=None, pause: float = BASE["delay_s"], sleep=time.sleep, product: str = PRODUCT):
        if fetch is None:
            from .net import HttpClient
            client = HttpClient(useragent.general(), timeout=20.0, max_bytes=MAX_BODY)
            fetch = client.get
        self._fetch, self.pause, self._sleep, self.product = fetch, pause, sleep, product
        self._last = 0.0

    def get(self, url: str):
        gap = self.pause - (time.time() - self._last)
        if gap > 0:
            self._sleep(gap)
        try:
            return self._fetch(url)
        finally:
            self._last = time.time()

    def scout(self, site: str, extra: list | None = None) -> dict:
        """``extra``: policy addresses found by a search (search_queries) or given by hand; each is read under its own host's robots.txt."""
        u = urllib.parse.urlsplit(site if "//" in site else "https://" + site)
        base = f"{u.scheme}://{u.netloc}"
        host = u.hostname or ""
        netloc = u.netloc
        ua_sent = useragent.for_url(base + "/", None)
        prof = {"conflict": None, "host": host, "site": base + "/", "scouted_at": now_iso(), "user_agent": ua_sent, "ua_compliant": useragent.compliant(ua_sent), "base": dict(BASE),
                "robots": None, "pages_read": [], "api": [], "closed": [], "flags": {}, "observed_headers": [], "stopped": None, "feeds": [], "sitemaps": []}
        rules_r, rules_p = [], []
        parser = urllib.robotparser.RobotFileParser()

        def note_headers(r, url):
            got = {k: v for k, v in (r.headers or {}).items() if k.lower() in RATE_HEADERS}
            if got:
                prof["observed_headers"].append({"url": url, "headers": got})

        others = {}

        def allowed(url):
            h = urllib.parse.urlsplit(url).netloc
            if h == netloc:
                return parser.can_fetch(self.product, url)
            if h not in others:                                   # another host: its own robots.txt first, read the same way
                pr = urllib.robotparser.RobotFileParser()
                try:
                    rr = self.get(f"{urllib.parse.urlsplit(url).scheme}://{urllib.parse.urlsplit(url).netloc}/robots.txt")
                    pr.parse(rr.body.decode("utf-8", "replace").splitlines() if rr.status == 200 else [])
                    others[h] = pr if rr.status < 500 else None
                except Exception:
                    others[h] = None
            pr = others[h]
            return bool(pr and pr.can_fetch(self.product, url))

        # 1 robots.txt
        try:
            r = self.get(base + "/robots.txt")
        except Exception as e:
            prof["stopped"] = f"robots.txt unreachable ({e}); RFC 9309: treated as closed"
            return self._finish(prof, rules_r, rules_p)
        note_headers(r, base + "/robots.txt")
        if r.status >= 500:
            prof["stopped"] = f"robots.txt answered {r.status}; RFC 9309: treated as closed"
            return self._finish(prof, rules_r, rules_p)
        text = r.body.decode("utf-8", "replace") if r.status == 200 else ""
        parser.parse(text.splitlines())
        rb = parse_robots(text, self.product)
        prof["robots"] = {"status": r.status, **{k: rb[k] for k in ("group", "disallow", "allow", "crawl_delay", "request_rate", "closed_all")}}
        prof["sitemaps"] = rb["sitemaps"]
        for c in (rb["crawl_delay"], rb["request_rate"]):
            if c:
                rules_r.append(c)
        if rb["closed_all"]:
            prof["stopped"] = "robots.txt closes the whole site to us"
            return self._finish(prof, rules_r, rules_p)

        def read(url, kind):
            if not allowed(url):
                prof["closed"].append({"url": url, "why": "robots.txt"})
                return None
            try:
                resp = self.get(url)
            except Exception as e:
                prof["pages_read"].append({"url": url, "kind": kind, "error": str(e)})
                return None
            note_headers(resp, url)
            prof["pages_read"].append({"url": url, "kind": kind, "status": resp.status})
            if resp.status in (401, 402, 403):
                prof["closed"].append({"url": url, "why": f"HTTP {resp.status}: login, key or paywall"})
                return None
            return resp if resp.status == 200 else None

        framed = []

        def scan(resp, url):
            if _FRAME.search(resp.body.decode("utf-8", "replace")):
                framed.append((url, resp.body.decode("utf-8", "replace")))
            ctype = _h(resp.headers, "content-type") or ""
            t = plain(resp.body, ctype)
            for c in find_limits(t):
                c["evidence"] = f"{url}: {c['evidence']}"
                c["scope"] = "this host" if urllib.parse.urlsplit(url).netloc == netloc else "other host (stated by the operator or a documentation site)"
                rules_p.append(c)
            for c in find_table_limits(resp.body.decode("utf-8", "replace")):
                c["evidence"] = f"{url}: {c['evidence']}"
                c["scope"] = "this host" if urllib.parse.urlsplit(url).netloc == netloc else "other host (stated by the operator or a documentation site)"
                rules_p.append(c)
            for k, v in find_flags(t).items():
                prof["flags"].setdefault(k, f"{url}: {v}")
            return t

        # 2 home page, then the policy pages it links to
        home = read(base + "/", "home")
        links = []
        if home is not None:
            raw = home.body.decode("utf-8", "replace")
            scan(home, base + "/")
            prof["feeds"] = [urllib.parse.urljoin(base + "/", _html.unescape(f)) for f in _FEED.findall(raw)][:5]
            for href, label in _HREF.findall(raw):
                target = urllib.parse.urljoin(base + "/", _html.unescape(href)).split("#")[0]
                tu = urllib.parse.urlsplit(target)
                if tu.scheme not in ("http", "https") or target == base + "/":
                    continue
                words = urllib.parse.unquote(tu.path).replace("_", " ").replace("/", " ") + " " + _TAG.sub(" ", label)      # whole words, in the address path or the link text
                if _LINK_WORDS.search(words) and target not in links:
                    links.append(target)
        same = [u for u in links if urllib.parse.urlsplit(u).netloc == netloc][:MAX_PAGES]
        other = [u for u in links if urllib.parse.urlsplit(u).netloc != netloc][:MAX_EXTERNAL]
        links = same + other + [u for u in (extra or []) if u not in links]
        for url in links:
            resp = read(url, "policy")
            if resp is not None:
                scan(resp, url)

        # frames ARE the page that holds them: follow them (same host, two levels, at most MAX_PAGES)
        done = {x["url"] for x in prof["pages_read"]}
        todo = [(u, r, 0) for u, r in framed]
        taken = 0
        while todo and taken < MAX_PAGES:
            page_url, raw_html, depth = todo.pop(0)
            for src in _FRAME.findall(raw_html):
                target = urllib.parse.urljoin(page_url, _html.unescape(src)).split("#")[0]
                if urllib.parse.urlsplit(target).netloc != netloc or target in done or taken >= MAX_PAGES:
                    continue
                done.add(target)
                taken += 1
                resp = read(target, "frame")
                if resp is not None:
                    scan(resp, target)
                    if depth < 2:
                        todo.append((target, resp.body.decode("utf-8", "replace"), depth + 1))

        # 3 well-known API doors (each only if robots leaves it open)
        for kind, path in PROBES:
            url = base + path
            resp = read(url, "probe:" + kind)
            if resp is None:
                continue
            body = resp.body[:4000].decode("utf-8", "replace")
            hit = ((kind == "openapi" and re.search(r'"(openapi|swagger)"\s*:', body)) or (kind == "wordpress" and '"namespaces"' in body) or (kind == "mediawiki" and "api" in body.lower()) or
                   (kind == "oai-pmh" and "<OAI-PMH" in body) or (kind == "vo-tap" and "capabilities" in body.lower()) or (kind == "sitemap" and ("<urlset" in body or "<sitemapindex" in body)))
            if hit:
                prof["api"].append({"kind": kind, "url": url})
        return self._finish(prof, rules_r, rules_p)

    def _finish(self, prof: dict, rules_r: list, rules_p: list) -> dict:
        prof["rates_found"] = {"robots": rules_r, "prose": rules_p}
        # compliant = the string has the Wikimedia shape, OR this site's own text asks only for contact details and our string carries one (the project URL)
        asks_contact = "contact_in_user_agent" in prof["flags"] and useragent.contact(prof["site"]) in prof["user_agent"]
        prof["ua_ok_for_site"] = bool(prof["ua_compliant"] or asks_contact)
        d = decide(rules_r, rules_p, prof["ua_ok_for_site"])
        prof["politeness"] = {"delay_s": d["delay_s"], "delay_source": d["source"], "delay_evidence": d["evidence"], "delay_notes": d["notes"],
                              "parallel": BASE["parallel"], "parallel_source": "BASE", "parallel_evidence": "nothing in any policy raises it"}
        prof["email_may_help"] = "contact_in_user_agent" in prof["flags"]
        closed_api = [c["url"] for c in prof["closed"] if re.search(r"api|openapi|rest", c["url"], re.I)]
        if closed_api and (prof["feeds"] or prof["flags"] or rules_p):
            prof["conflict"] = ("robots.txt closes API paths to crawlers (" + ", ".join(closed_api[:3]) + ") while the site's own pages point to an API: whether API clients may use them is the site's "
                                "API policy, not robots.txt.  Recorded, NOT decided; ask the owner before calling them.")
        return prof


def search_queries(host: str) -> list:
    """What to search for, anywhere on the internet, to find a site's download policy.  The scout does not scrape a search engine (that breaks their terms); the person, or Claude with its
    web-search tool, runs these and passes the policy addresses back with ``extra`` / ``--also``."""
    h = host.lower().removeprefix("www.")
    return [f'"{h}" API usage policy rate limit', f'"{h}" robots.txt crawling policy bots', f'"{h}" terms of use automated access scraping', f'"{h}" bulk data download dump',
            f'"{h}" user-agent policy contact', f'"{h}" developer documentation API']


def politeness_for(profile: dict) -> dict:
    """The keys a .ptorrent's crawl.politeness takes (ptfile._DEFAULT_CRAWL_POLITENESS), from a profile."""
    p = profile["politeness"]
    return {"default_delay_s": p["delay_s"], "max_concurrent_per_host": p["parallel"], "respect_robots": True}


def to_markdown(p: dict) -> str:
    po = p["politeness"]
    L = [f"# {p['host']}", "", f"Scouted {p['scouted_at']} with `{p['user_agent']}` (Wikimedia-style string: {p['ua_compliant']}; acceptable to this site: {p.get('ua_ok_for_site')}).", ""]
    if p["stopped"]:
        L += [f"**Stopped:** {p['stopped']}", ""]
    L += ["## Politeness", "", "| field | value | source | evidence |", "|---|---|---|---|",
          f"| delay between requests | {po['delay_s']:g} s | {po['delay_source']} | {po['delay_evidence']} |",
          f"| requests at once | {po['parallel']} | {po['parallel_source']} | {po['parallel_evidence']} |", ""]
    for n in po["delay_notes"]:
        L.append(f"- {n}")
    if p["email_may_help"]:
        L += ["", f"The site's text mentions contact details in the User-Agent: {p['flags']['contact_in_user_agent']}", "A contact address is sent only if the user has ticked this site (useragent.json)."]
    if "copy_restriction" in p["flags"]:
        L += ["", f"**COPYING IS RESTRICTED (read this before downloading or seeding):** {p['flags']['copy_restriction']}"]
    for k in ("key_or_login", "paywall"):
        if k in p["flags"]:
            L += ["", f"**{k}:** {p['flags'][k]}"]
    r = p["robots"]
    if r:
        d = r["disallow"]
        L += ["", "## robots.txt", "", f"- status {r['status']}; group {r['group']}", f"- disallow ({len(d)}): {', '.join(d[:12]) or 'none'}{' ...' if len(d) > 12 else ''}  (all of them are in the .json)",
              f"- allow: {', '.join(r['allow']) or 'none'}"]
    if p["api"]:
        L += ["", "## API doors found", ""] + [f"- {a['kind']}: {a['url']}" for a in p["api"]]
    if p["sitemaps"] or p["feeds"]:
        L += ["", "## Sitemaps and feeds", ""] + [f"- {u}" for u in p["sitemaps"] + p["feeds"]]
    if p.get("conflict"):
        L += ["", f"**Conflict, not decided:** {p['conflict']}"]
    if p["closed"]:
        L += ["", "## Closed doors (recorded, never opened)", ""] + [f"- {c['url']}: {c['why']}" for c in p["closed"]]
    if p["observed_headers"]:
        L += ["", "## Rate headers seen (for back-off only)", ""] + [f"- {o['url']}: {o['headers']}" for o in p["observed_headers"]]
    L += ["", "## Pages read", ""] + [f"- {x['url']} ({x['kind']}, {x.get('status', x.get('error'))})" for x in p["pages_read"]]
    return "\n".join(L) + "\n"


def save(profile: dict, out_dir: str | None = None) -> tuple:
    out_dir = out_dir or os.path.join(os.path.expanduser("~"), ".ptorrent", "scout")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, re.sub(r"[^A-Za-z0-9.-]", "_", profile["host"]))
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=1, ensure_ascii=False)
    with open(stem + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(profile))
    return stem + ".json", stem + ".md"


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    extra = [args[i + 1] for i, a in enumerate(args) if a == "--also" and i + 1 < len(args)]
    sites = [a for i, a in enumerate(args) if not a.startswith("--") and not (i and args[i - 1] == "--also")]
    if not sites:
        print(__doc__)
        return 2
    for s in sites:
        p = Scout().scout(s, extra=extra)
        j, m = save(p)
        po = p["politeness"]
        if "copy_restriction" in p["flags"]:
            print(f"  COPYING IS RESTRICTED: {p['flags']['copy_restriction'][:200]}")
        print(f"{p['host']}: delay {po['delay_s']:g} s ({po['delay_source']}), api {[a['kind'] for a in p['api']] or 'none found'}, closed {len(p['closed'])}"
              f"{', STOPPED: ' + p['stopped'] if p['stopped'] else ''}\n  {m}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
