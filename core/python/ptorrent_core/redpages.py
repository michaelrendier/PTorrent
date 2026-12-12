"""RedPages from the scout (Cody 2026-12-06): one page per source site, created and UPDATED by the scout, plus a machine-readable ``catalog.json`` an app can pull at startup.

Sites and their use come from the engine's own jobs (addresses, tags, what was fetched).  Everything on a page is what the scout READ (with the site's own words), what this machine
OBSERVED, or says plainly that nothing was found.  "None found" is never "permitted".  Text a person writes below the marker line is kept on every update.
No User-Agent string, mail address or credential of the person running it goes into a page.

    python -m ptorrent_core.redpages --repo ~/Projects/ThePlace/RedPages [--refresh] [--only HOST ...]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import urllib.parse

from . import scout as sc
from ._util import now_iso

MARK = "<!-- Written by people: everything below this line is kept when the scout updates the page. -->"
ALIASES = {"hyperphysics.phy-astr.gsu.edu": "hyperphysics.gsu.edu"}       # the certificate names only the second (observed 2026-12-06)


def sources(engine_dir: str) -> dict:
    """{host: {"addresses", "uses": {(job, tag)}, "status": Counter}} from the engine's jobs."""
    c = sqlite3.connect("file:" + os.path.join(os.path.expanduser(engine_dir), "ptorrent.db") + "?mode=ro", uri=True)
    names = dict(c.execute("select id,name from jobs").fetchall())
    out: dict = {}
    for job, tag, url, status in c.execute("select job_id,tag,url,status from items"):
        host = urllib.parse.urlsplit(url).netloc.lower()
        if not host or job not in names or host.startswith(("127.", "localhost")):
            continue
        key = ALIASES.get(host, host)
        d = out.setdefault(key, {"addresses": set(), "uses": set(), "status": collections.Counter(), "old_names": set()})
        d["addresses"].add(url)
        d["uses"].add((names[job], tag or ""))
        d["status"][status] += 1
        if key != host:
            d["old_names"].add(host)
    return out


def obstacles(p: dict) -> list:
    f = p.get("flags", {})
    out = []
    if p.get("stopped"):
        out.append("the scout could not enter")
    if "copy_restriction" in f:
        out.append("copying restricted")
    if "paywall" in f:
        out.append("paywall wording")
    if "key_or_login" in f:
        out.append("login or key mentioned")
    return out


def advantages(p: dict) -> list:
    r = p.get("robots") or {}
    out = []
    if not ({"key_or_login", "paywall"} & set(p.get("flags", {}))) and not p.get("stopped"):
        out.append("no login wording found")
    if r.get("status") == 200:
        out.append("has robots.txt")
    if p.get("api"):
        out.append("API door found")
    if p.get("sitemaps"):
        out.append("sitemap listed")
    if "licence_stated" in p.get("flags", {}):
        out.append("licence stated")
    return out


def easier(host: str, src: dict, profiles: dict, limit: int = 5) -> list:
    """Sites used under the SAME corpus and tag with fewer obstacles.  A shared tag is not the same content: a person decides."""
    mine = len(obstacles(profiles[host]))
    rows = []
    for other, p in profiles.items():
        shared = src[host]["uses"] & src.get(other, {}).get("uses", set())
        if other != host and shared and len(obstacles(p)) < mine:
            rows.append((len(obstacles(p)), -len(advantages(p)), -len(shared), other, shared, p))
    return [(o, sorted(s)[:3], advantages(p)) for _, _, _, o, s, p in sorted(rows, key=lambda r: r[:4])[:limit]]


def _quote(flag: str) -> str:
    return "> " + flag.replace("\n", " ")


def page(host: str, p: dict, use: dict, alternatives: list) -> str:
    f, r, po = p.get("flags", {}), p.get("robots") or {}, p["politeness"]
    L = [f"# {host}", "", f"*Created and updated by the PTorrent site scout. Last read {p['scouted_at'][:10]}. Read the site's own pages before relying on this.*", ""]
    login = "mentioned (see below)" if {"key_or_login", "paywall"} & set(f) else "none found"
    api = ", ".join(a["kind"] for a in p.get("api", [])) or "none found"
    L += ["| credentials | API | robots.txt | copying |", "|---|---|---|---|",
          f"| {login} | {api} | {'present' if r.get('status') == 200 else 'none (HTTP %s)' % r.get('status') if r else 'not read'} | {'**RESTRICTED**' if 'copy_restriction' in f else 'no restriction wording found'} |", ""]
    if p.get("stopped"):
        L += [f"**The scout stopped:** {p['stopped']}", ""]
    L += ["## Licensing and use policy", ""]
    found = False
    for key, label in (("copy_restriction", "Restriction on copying"), ("licence_stated", "Licence wording"), ("rights_reserved", "Rights reserved (not by itself a ban on copying: read the terms)"), ("paywall", "Paywall wording"), ("key_or_login", "Login or key wording")):
        if key in f:
            L += [f"**{label}:**", "", _quote(f[key]), ""]
            found = True
    if not found:
        L += ["Nothing was found by the scout. That is not permission: check the site.", ""]
    if "copy_restriction" in f:
        L += ["Do not seed copies of this site without the owner's authorisation.", ""]
    L += ["## Polite crawling", "", f"- Delay between requests: **{po['delay_s']:g} s** ({po['delay_source']}: {po['delay_evidence'][:300]})", f"- Requests at once: {po['parallel']}"]
    if r.get("status") == 200:
        d = r.get("disallow", [])
        L.append(f"- robots.txt closes {len(d)} path(s)" + (f", for example `{'`, `'.join(d[:5])}`" if d else ""))
    if p.get("conflict"):
        L.append(f"- Open conflict: {p['conflict']}")
    if p.get("email_may_help"):
        L.append("- The site asks automated clients to give contact details in the User-Agent.")
    L += ["", "## API and bulk access", ""]
    doors = [f"- {a['kind']}: {a['url']}" for a in p.get("api", [])] + [f"- sitemap or feed: {u}" for u in (p.get("sitemaps", []) + p.get("feeds", []))[:8]]
    L += doors or ["No API, sitemap or feed was found at the usual places."]
    L += ["", "## Easier to use instead", ""]
    if alternatives:
        L += [f"- [[{o}]] (shares {', '.join(f'{j} / {t}' for j, t in s)}): {', '.join(a) or 'fewer obstacles'}" for o, s, a in alternatives]
        L += ["", "A shared tag is not the same content: check that it covers what you need."]
    else:
        L += ["No site under the same corpus tags has fewer obstacles."]
    st = use["status"]
    L += ["", "## Seen by PTorrent", "", f"- {len(use['addresses'])} addresses in current jobs; fetched {st['OK']}, skipped {st['SKIPPED']}, failed {st['ERROR']}, closed by robots {st['ROBOTS_DENIED']}",
          f"- Corpora: {', '.join(sorted({j for j, _ in use['uses']}))}"]
    if use["old_names"]:
        L.append(f"- Older address in use: {', '.join(sorted(use['old_names']))} (use `{host}`: the certificate is for this name)")
    return "\n".join(L) + "\n"


def write_page(path: str, body: str) -> None:
    kept = "\n"
    if os.path.exists(path):
        old = open(path, encoding="utf-8").read()
        if MARK not in old:
            raise ValueError(f"{path} was not made by the scout: left alone")
        kept = old.split(MARK, 1)[1]
    with open(path, "w", encoding="utf-8") as f:
        f.write(body + "\n" + MARK + kept)


def build(repo: str, engine_dir: str = "~/.ptorrent", refresh: bool = False, only: list | None = None, scout=None, log=print) -> dict:
    repo = os.path.expanduser(repo)
    wiki, cache = os.path.join(repo, "wiki"), os.path.join(os.path.expanduser(engine_dir), "scout")
    os.makedirs(wiki, exist_ok=True)
    src = sources(engine_dir)
    try:
        with open(os.path.join(repo, "scout_seeds.json"), encoding="utf-8") as f:
            extra = json.load(f)                     # {host: [policy addresses found by searching]}
    except (OSError, ValueError):
        extra = {}
    profiles = {}
    for n, host in enumerate(sorted(src), 1):
        cached = os.path.join(cache, re.sub(r"[^A-Za-z0-9.-]", "_", host) + ".json")
        want = not only or host in only
        if os.path.exists(cached) and not (refresh and want):
            profiles[host] = json.load(open(cached, encoding="utf-8"))
        elif want:
            log(f"[{n}/{len(src)}] scouting {host}")
            try:
                profiles[host] = (scout or sc.Scout()).scout(f"https://{host}/", extra=extra.get(host))
                sc.save(profiles[host], cache)
            except Exception as e:                   # one site's trouble is that site's: noted, the others go on
                log(f"    FAILED {host}: {type(e).__name__}: {e}")
    for host, p in profiles.items():
        try:
            write_page(os.path.join(wiki, host + ".md"), page(host, p, src[host], easier(host, src, profiles)))
        except ValueError as e:
            log(str(e))
    rows = {h: {"read": p["scouted_at"], "delay_s": p["politeness"]["delay_s"], "delay_source": p["politeness"]["delay_source"], "api": p.get("api", []),
                "robots_status": (p.get("robots") or {}).get("status"), "copy_restricted": "copy_restriction" in p.get("flags", {}), "obstacles": obstacles(p)} for h, p in sorted(profiles.items())}
    with open(os.path.join(repo, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "made": now_iso(), "sites": rows}, f, indent=1, ensure_ascii=False)
    index = ["# Sites", "", "*Made by the PTorrent site scout.*", "", "| site | delay | API | copying | obstacles |", "|---|---|---|---|---|"]
    index += [f"| [[{h}]] | {v['delay_s']:g} s {v['delay_source']} | {len(v['api']) or ''} | {'restricted' if v['copy_restricted'] else ''} | {', '.join(v['obstacles'])} |" for h, v in rows.items()]
    with open(os.path.join(wiki, "Sites.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(index) + "\n")
    return {"sites": len(src), "pages": len(profiles)}


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--repo", required=True)
    a.add_argument("--engine", default="~/.ptorrent")
    a.add_argument("--refresh", action="store_true")
    a.add_argument("--only", nargs="*")
    o = a.parse_args(argv)
    print(build(o.repo, o.engine, o.refresh, o.only))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
