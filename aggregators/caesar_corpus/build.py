"""Build the Julius Caesar corpus: one .ptorrent per author, explicit links pinned to a commit, validated by the core's own parser.

    python -m aggregators.caesar_corpus.build plan                      # list the Perseus Latin repository at the pinned commit (one request) and choose the editions
    python -m aggregators.caesar_corpus.build facts --latin-tarball T   # title, translator and licence of every chosen file (Latin offline from the tarball; the rest by a small Range request)
    python -m aggregators.caesar_corpus.build assemble                  # write out/<author>.ptorrent, out/manifest.json, out/README.txt (no network)
    python -m aggregators.caesar_corpus.build status

What it never does: guess a link. A link exists because the pinned repository listing contains that file. Every .ptorrent is parsed by ``ptorrent_core.ptfile.parse`` before it is written.
One Latin (or Greek) edition and one English edition per work, the lowest-numbered of each (``perseus-lat2`` before ``perseus-lat3``); the others are listed in the manifest, not linked.
Order inside a file: each work's Latin (or Greek) text, then its English translation, so the two sit side by side in the artifact. Every request: a Mozilla User-Agent, 5 s per host.
"""
import argparse
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.request

from . import sources

DATA = os.path.expanduser(os.environ.get("CC_DATA", "~/.local/share/ptorrent/caesar_corpus"))
UA = "Mozilla/5.0 (X11; Linux x86_64) PTorrent-corpus-lister/1.1 (non-commercial research reading list; 5 s between requests)"
DELAY = float(os.environ.get("CC_DELAY", "5.0"))
_last: dict = {}
_sleep, _clock = time.sleep, time.time


def http_get(url, rng=None, accept="*/*"):
    host = url.split("/")[2]
    gap = DELAY - (_clock() - _last.get(host, 0.0))
    if gap > 0:
        _sleep(gap)
    h = {"User-Agent": UA, "Accept": accept}
    if rng:
        h["Range"] = rng
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as f:
            body = f.read()
            _last[host] = _clock()
            return f.status, body.decode("utf-8", "replace")
    except Exception as e:                                          # the caller records the reason; nothing is swallowed silently
        _last[host] = _clock()
        return getattr(e, "code", f"{type(e).__name__}: {e}"[:80]), ""


def raw_url(repo, commit, path):
    return f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"


def _num(name):
    m = re.search(r"-(?:lat|eng|grc)(\d+)\.xml$", name)
    return int(m.group(1)) if m else 99


def index_tree(tree):
    """{(author, work): {"lat"|"eng"|"grc": [(edition_number, path, size)]}} from a GitHub git-tree listing (data/<author>/<work>/<file>.xml)."""
    idx = {}
    for x in tree.get("tree", []):
        p = x["path"]
        if x["type"] != "blob" or not p.startswith("data/") or not p.endswith(".xml") or "__cts__" in p:
            continue
        parts = p.split("/")
        if len(parts) != 4:
            continue
        m = re.search(r"\.(?:perseus|1st1K)-(lat|eng|grc)(\d+)\.xml$", parts[3])
        if not m:
            continue
        idx.setdefault((parts[1], parts[2]), {}).setdefault(m.group(1), []).append((int(m.group(2)), p, x.get("size", 0)))
    for v in idx.values():
        for lang in v:
            v[lang].sort()
    return idx


def works_of(idx, author, work):
    return sorted(k for k in idx if k[0] == author and (work is None or k[1] == work))


def seeds_for(spec, idx, repo, commit, own_tag, disputed_tag):
    """-> (seeds, manifest rows). Per work: the source-language edition, then the English edition."""
    seeds, rows = [], []
    for group, tag in (("own", own_tag), ("disputed", disputed_tag)):
        for author, work in spec.get(group, []):
            for a, w in works_of(idx, author, work):
                ed = idx[(a, w)]
                chosen = {}
                for lang in ("lat", "grc", "eng"):
                    if ed.get(lang):
                        n, path, size = ed[lang][0]
                        chosen[lang] = (n, path, size)
                        seeds.append({"tag": tag, "url": raw_url(repo, commit, path)})
                src = next((l for l in ("lat", "grc") if l in chosen), None)
                rows.append({"author_id": a, "work_id": w, "tag": tag, "group": group, "source_language": src, "english": "eng" in chosen,
                             "linked": {l: c[1] for l, c in chosen.items()}, "bytes": {l: c[2] for l, c in chosen.items()},
                             "other_editions": {l: [e[1] for e in ed[l][1:]] for l in ed if len(ed[l]) > 1}})
    return seeds, rows


def tei_facts(text):
    """Title, translator or editor names and the licence a Perseus TEI header states. Reads only the header."""
    head = text[:20000]
    lic = re.findall(r"<licence[^>]*target=\"([^\"]+)\"", head) or re.findall(r"(https?://creativecommons\.org/licenses/[^\s\"<]+)", head)
    avail = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", (re.search(r"<availability[^>]*>(.*?)</availability>", head, re.S) or [None, ""])[1])).strip()
    title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", (re.search(r"<title[^>]*>(.*?)</title>", head, re.S) or [None, ""])[1])).strip()
    resp = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m)).strip() for m in re.findall(r"<(?:editor|translator|respStmt)[^>]*>(.*?)</(?:editor|translator|respStmt)>", head, re.S)]
    return {"title": title[:120], "responsible": [r for r in resp if r][:6], "licence_url": lic[0] if lic else "", "availability": avail[:300]}


def greek_tree(spec):
    """A synthetic git-tree listing for the Greek works: one GitHub contents request per work, at the pinned commit (one request each, 5 s apart)."""
    tree = {"tree": []}
    for author, work in spec["own"]:
        st, t = http_get(f"https://api.github.com/repos/{sources.GREEK['repo']}/contents/data/{author}/{work}?ref={sources.GREEK['commit']}", accept="application/json")
        if st != 200:
            raise SystemExit(f"could not list {author}/{work}: {st}")
        for d in json.loads(t):
            tree["tree"].append({"path": d["path"], "type": "blob" if d["type"] == "file" else "tree", "size": d.get("size", 0)})
    return tree


def thayer_seeds(spec, html, tag):
    """Explicit links from a LacusCurtius table of contents (the hrefs have line breaks inside the quotes). -> (seeds, rows, rights statement)."""
    hrefs = [re.sub(r"\s+", "", x) for x in re.findall(r'HREF\s*=\s*"\s*([^"]+?)\s*"', html, re.I)]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    rights = " ".join(m.strip() for m in re.findall(r"[^.]*public domain[^.]*\.", text)[:2])[:400]
    key, seeds, rows = spec["key"], [], []
    full = lambda h: sources.THAYER + h
    if spec["kind"] == "pairs":                                           # Latin page then English page for each section letter
        latin = {re.search(r"/([A-Z])\*\.html$", h).group(1): h for h in hrefs if h.startswith("L/") and key in h and re.search(r"/[A-Z]\*\.html$", h)}
        english = {re.search(r"/([A-Z])\*\.html$", h).group(1): h for h in hrefs if h.startswith("E/") and key in h and re.search(r"/[A-Z]\*\.html$", h)}
        for k in sorted(latin):
            linked = {"lat": full(latin[k])}
            seeds.append({"tag": tag, "url": full(latin[k])})
            if k in english:
                linked["eng"] = full(english[k]); seeds.append({"tag": tag, "url": full(english[k])})
            rows.append({"author_id": "thayer", "work_id": k, "tag": tag, "group": "own", "source_language": "lat", "english": "eng" in linked, "linked": linked, "bytes": {}, "other_editions": {}})
    else:                                                                 # English book pages in a numeric range
        lo, hi = spec["books"]
        for h in hrefs:
            m = re.search(re.escape(key) + r"(\d+)\*\.html$", h)
            if h.startswith("E/") and m and lo <= int(m.group(1)) <= hi:
                seeds.append({"tag": tag, "url": full(h)})
                rows.append({"author_id": "thayer", "work_id": m.group(1), "tag": tag, "group": "own", "source_language": None, "english": True, "linked": {"eng": full(h)}, "bytes": {}, "other_editions": {}})
    return seeds, rows, rights


def doc_for(stem, spec, seeds):
    own = spec["tag"]
    return {"ptorrent_version": "1.2", "type": "corpus", "name": f"Julius Caesar corpus: {spec['name']}", "bin": f"monad_caesar_{stem}.bin",
            "color": "red", "primary_tags": [own], "primary_weight": sources.WEIGHT[spec["tier"]], "context_weight": 1.0,
            "description": (f"{spec['note']}. Part of the Julius Caesar corpus: the initial vocabulary and usage style of a chat model that starts out as Julius Caesar. "
                            f"Weight tier '{spec['tier']}' (ASSIGNED: {sources.WEIGHT[spec['tier']]}; works tagged {own}_DISPUTED, if any, get the context weight). "
                            + (sources.PROVENANCE_THAYER if spec["repo"] == "thayer" else sources.PROVENANCE_PERSEUS)),
            "crawl": {"seeds": seeds, "scope": {"max_pages": len(seeds), "max_depth": 0, "follow": "none", "same_host_only": False},
                      "politeness": {"default_delay_s": 5.0, "global_concurrency": 1}}}


def assemble(plan, facts, out_dir, validate=True, log=print):
    os.makedirs(out_dir, exist_ok=True)
    if validate:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core", "python"))
        from ptorrent_core import ptfile
    manifest, summary = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "latin": sources.LATIN, "greek": sources.GREEK, "weights_ASSIGNED": sources.WEIGHT, "authors": {}}, {}
    for stem, entry in plan["authors"].items():
        spec = sources.AUTHORS.get(stem) or entry["spec"]
        doc = doc_for(stem, spec, entry["seeds"])
        text = json.dumps(doc, ensure_ascii=False, indent=1)
        if validate:
            ptfile.parse(text)
        tmp = os.path.join(out_dir, stem + ".ptorrent.part")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, os.path.join(out_dir, stem + ".ptorrent"))
        rows = entry["rows"]
        for r in rows:
            for lang, path in r["linked"].items():
                fct = dict(facts.get(path, {}))
                if path.startswith("http"):
                    fct = {"rights_statement": entry.get("rights_statement", ""), "licence_basis": "the site's own statement (LacusCurtius, Bill Thayer); not independently verified"}
                else:
                    fct["licence_basis"] = "the file's own header" if fct.get("licence_url") else sources.REPO_LICENCE_BASIS      # 68 of 172 Latin headers carry no statement of their own
                r.setdefault("facts", {})[lang] = fct
        manifest["authors"][stem] = {"name": spec["name"], "tier": spec["tier"], "weight": sources.WEIGHT[spec["tier"]], "seeds": len(entry["seeds"]), "works": rows,
                                     "works_without_english": [f"{r['author_id']}.{r['work_id']}" for r in rows if not r["english"]]}
        summary[stem] = len(entry["seeds"])
        log(f"  {stem}.ptorrent: {len(entry['seeds'])} links, {len(rows)} works, weight {sources.WEIGHT[spec['tier']]} ({spec['tier']}), {sum(1 for r in rows if not r['english'])} without English")
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(prog="caesar_corpus.build", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["plan", "facts", "assemble", "verify", "submit", "status"])
    ap.add_argument("--web", default="http://127.0.0.1:8801", help="submit: the web API address")
    ap.add_argument("--token-file", default="~/.config/ptorrent/ptorrentd.token", help="submit: the daemon's session token file")
    ap.add_argument("--start", action="store_true", help="submit: start the jobs as well as adding them")
    ap.add_argument("--then-submit", action="store_true", help="verify: if every link answers, add the files to the web API and start them (--web, --token-file)")
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--latin-tarball", default="", help="facts: the Perseus Latin repository tarball already downloaded (headers are read from it offline)")
    a = ap.parse_args(argv)
    os.makedirs(a.data, exist_ok=True)
    P = lambda n: os.path.join(a.data, n)
    log = lambda m: print(f"{time.strftime('%H:%M:%SZ', time.gmtime())} {m}", flush=True)
    if a.cmd == "plan":
        st, t = http_get(f"https://api.github.com/repos/{sources.LATIN['repo']}/git/trees/{sources.LATIN['commit']}?recursive=1", accept="application/json")
        if st != 200:
            raise SystemExit(f"could not list the Latin repository at the pinned commit: {st}")
        tree = json.loads(t)
        if tree.get("truncated"):
            raise SystemExit("the repository listing was truncated; the plan would be incomplete")
        idx = index_tree(tree)
        plan = {"authors": {}}
        for stem, spec in sources.AUTHORS.items():
            if spec["repo"] == "latin":
                seeds, rows = seeds_for(spec, idx, sources.LATIN["repo"], sources.LATIN["commit"], spec["tag"], spec["tag"] + "_DISPUTED")
                plan["authors"][stem] = {"spec": spec, "seeds": seeds, "rows": rows}
            elif spec["repo"] == "greek":
                seeds, rows = seeds_for(spec, index_tree(greek_tree(spec)), sources.GREEK["repo"], sources.GREEK["commit"], spec["tag"], spec["tag"] + "_DISPUTED")
                plan["authors"][stem] = {"spec": spec, "seeds": seeds, "rows": rows}
            else:
                st2, html = http_get(spec["index"])
                if st2 != 200:
                    raise SystemExit(f"could not read {spec['index']}: {st2}")
                seeds, rows, rights = thayer_seeds(spec, html, spec["tag"])
                plan["authors"][stem] = {"spec": spec, "seeds": seeds, "rows": rows, "rights_statement": rights, "index_page": spec["index"]}
            log(f"  {stem}: {len(plan['authors'][stem]['seeds'])} links, {len(plan['authors'][stem]['rows'])} works")
        json.dump(plan, open(P("plan.json"), "w"), ensure_ascii=False, indent=1)
    elif a.cmd == "facts":
        plan = json.load(open(P("plan.json")))
        facts = json.load(open(P("facts.json"))) if os.path.exists(P("facts.json")) else {}
        tar = tarfile.open(a.latin_tarball) if a.latin_tarball else None
        for stem, e in plan["authors"].items():
            for r in e["rows"]:
                for lang, path in r["linked"].items():
                    if path in facts:
                        continue
                    text = ""
                    if tar:
                        try:
                            member = tar.extractfile(f"canonical-latinLit-master/{path}")
                            text = member.read(20000).decode("utf-8", "replace") if member else ""
                        except KeyError:
                            text = ""
                    if not text and path.startswith("http"):
                        continue                                              # a Thayer page: its rights statement is in the plan, there is no TEI header
                    if not text:
                        repo = sources.GREEK if e["spec"]["repo"] == "greek" else sources.LATIN
                        st, text = http_get(raw_url(repo["repo"], repo["commit"], path), rng="bytes=0-20000")
                        if st not in (200, 206):
                            facts[path] = {"error": str(st)}; continue
                    facts[path] = tei_facts(text)
                    exp = e["spec"].get("expect", {}).get(f"{r['author_id']}.{r['work_id']}")
                    if exp and lang == "eng" and exp.lower() not in facts[path]["title"].lower():          # the id I chose must be the work I meant: say so loudly if the file disagrees
                        facts[path]["title_mismatch"] = exp
                        log(f"  WARNING {path}: expected a title containing {exp!r}, the file says {facts[path]['title']!r}")
            json.dump(facts, open(P("facts.json"), "w"), ensure_ascii=False, indent=1)
        log(f"  facts for {len(facts)} files")
    elif a.cmd == "verify":
        plan = json.load(open(P("plan.json")))
        ver = json.load(open(P("verified.json"))) if os.path.exists(P("verified.json")) else {}
        facts = json.load(open(P("facts.json"))) if os.path.exists(P("facts.json")) else {}
        for stem, e in plan["authors"].items():
            for sd in e["seeds"]:
                u = sd["url"]
                if u in ver and ver[u].get("ok"):
                    continue
                path = u.split(f"/{sources.LATIN['commit']}/")[-1].split(f"/{sources.GREEK['commit']}/")[-1]
                if path in facts and not facts[path].get("error") and "perseus-grc" in path:
                    ver[u] = {"ok": True, "via": "facts (the header was read from this very link)"}; continue
                st, _ = http_get(u, rng="bytes=0-300")
                ver[u] = {"ok": st in (200, 206), "status": st, "checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                json.dump(ver, open(P("verified.json"), "w"), indent=1)
                if not ver[u]["ok"]:
                    log(f"  FAILED {st} {u}")
        bad = {u: v for u, v in ver.items() if not v.get("ok")}
        log(f"  verified {len(ver) - len(bad)} of {len(ver)} links; {len(bad)} failed")
        if a.then_submit:
            if bad:
                log("  NOT submitting: some links failed (see above)")
            else:
                from aggregators.prime_directives.pd_lists import submit
                log("  every link answers: adding the files to the web API")
                submit(None, P("out"), a.web, a.token_file, a.start, log=log)
    elif a.cmd == "submit":
        from aggregators.prime_directives.pd_lists import submit
        submit(None, P("out"), a.web, a.token_file, a.start, log=log)
    elif a.cmd == "assemble":
        plan = json.load(open(P("plan.json")))
        facts = json.load(open(P("facts.json"))) if os.path.exists(P("facts.json")) else {}
        assemble(plan, facts, P("out"), log=log)
    else:
        plan = json.load(open(P("plan.json"))) if os.path.exists(P("plan.json")) else {"authors": {}}
        for stem, e in plan["authors"].items():
            print(f"{stem:18} {len(e['seeds']):4d} links  {len(e['rows']):3d} works  without English: {sum(1 for r in e['rows'] if not r['english'])}")


if __name__ == "__main__":
    main()
