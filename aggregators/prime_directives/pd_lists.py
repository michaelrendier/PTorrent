"""Prime Directive list builder: creates and updates the lists behind the three Prime Directive corpora, and writes the .ptorrent files.

    python -m aggregators.prime_directives.pd_lists build              # first full run: every step, resumable
    python -m aggregators.prime_directives.pd_lists update             # re-fetch what failed, what is older than --max-age-days, and anything new; then re-assemble
    python -m aggregators.prime_directives.pd_lists status             # what is done, what failed and why
    python -m aggregators.prime_directives.pd_lists assemble           # (re)write the .ptorrent files from what is already fetched (no network)
    python -m aggregators.prime_directives.pd_lists import OLD_DIR     # bring in an older harvest.json / expand.json / cats.json (empties are marked for retry)

Steps of ``build`` and ``update`` (each resumable; each result is saved at once): lists (PD III Wikipedia list pages, the "Lists of massacres" sub-lists, the COST pages) ->
expand (PD I and PD II pages) -> categories (the category trees) -> catfilter (keep war/cost articles from the list pages) -> verify (candidate testimony and cost URLs) -> assemble.

One run at a time (an ``flock`` on ``pd.lock``; the old chained shell watchers used ``pgrep -f`` on their own command line and never fired). Every failure is recorded with its reason and shown by
``status``; an ``empty`` page is a failure, not a success. Everything is written under ``--data`` (default ``~/.local/share/ptorrent/prime_directives``), never into ``ptorrents/``.
"""
import argparse
import fcntl
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from . import categories, harvest, sources, wp

DATA = os.path.expanduser(os.environ.get("PD_DATA", "~/.local/share/ptorrent/prime_directives"))
WIKI = "https://en.wikipedia.org/wiki/"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def age_days(iso):
    try:
        return (time.time() - time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))) / 86400
    except (TypeError, ValueError):
        return 1e9


class Store:
    def __init__(self, data):
        self.dir = data
        os.makedirs(data, exist_ok=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def load(self, name, default):
        try:
            with open(self.path(name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def save(self, name, obj):
        tmp = self.path(name) + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path(name))


class Lock:
    """One run at a time. flock, not a process search."""
    def __init__(self, store):
        self.f = open(store.path("pd.lock"), "a+")

    def __enter__(self):
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.seek(0)
            raise SystemExit(f"another prime_directives run is in progress (pid {self.f.read().strip() or '?'}); not starting a second one")
        self.f.seek(0); self.f.truncate(); self.f.write(str(os.getpid())); self.f.flush()
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN); self.f.close()


def due(entry, max_age):
    """Fetch when: never fetched, not ok (failed or empty: retried every run), or older than max_age (update only)."""
    if not entry:
        return True
    status = entry.get("status") or ("ok" if entry.get("titles") else "empty")       # entries imported from an older run carry no status
    if status != "ok":
        return True
    if "fetched" not in entry:                                    # imported from an older run: trusted if it has titles
        return not entry.get("titles")
    return max_age is not None and age_days(entry["fetched"]) > max_age


def fetch_pages(store, fname, pages, key, mode, max_age, log):
    """pages: {page: label}. Entries are stored under key(page). Returns the number fetched."""
    state = store.load(fname, {})
    book = state.setdefault("pages", {}) if fname == "harvest.json" else state
    n = 0
    for page, label in pages.items():
        k = key(page)
        if not due(book.get(k), max_age):
            continue
        try:
            r = harvest.titles(page, mode)
            book[k] = {"label": label, **r, "fetched": now_iso()}
        except (wp.WpError, KeyError) as ex:
            book[k] = {"label": label, "titles": [], "status": "error", "error": str(ex)[:120], "fetched": now_iso()}
        store.save(fname, state); n += 1
        e = book[k]
        log(f"  {page}: {e['status']} {len(e['titles'])} {e.get('method', '')} {e.get('error', '')}")
    return n


def step_lists(store, max_age, log):
    h = store.load("harvest.json", {"pages": {}, "massacre_pages": None})
    if h.get("massacre_pages") is None or (max_age is not None and age_days(h.get("massacre_index_fetched")) > max_age):
        try:
            x = wp.api(action="parse", page=sources.MASSACRE_INDEX, prop="links", redirects=1)
            h["massacre_pages"] = sorted({l["title"] for l in x["parse"]["links"] if l.get("exists", True) and l["ns"] == 0 and l["title"].startswith("List of massacres")})
            h["massacre_index_fetched"] = now_iso(); store.save("harvest.json", h)
            log(f"  massacre sub-lists: {len(h['massacre_pages'])}")
        except (wp.WpError, KeyError) as ex:
            log(f"  massacre index FAILED: {ex}")
    pages = dict(sources.PD3_LISTS)
    for p in h.get("massacre_pages") or []:
        pages.setdefault(p, "MASSACRE")
    return fetch_pages(store, "harvest.json", pages, lambda p: p, "tables_then_bullets", max_age, log)


def step_expand(store, max_age, log):
    pages = {f"PD1|{p}": "FOUNDATIONS" for p in sources.PD1_PAGES}
    pages.update({f"PD2|{p}": "MEANING" for p in sources.PD2_PAGES})
    n = 0
    state = store.load("expand.json", {})
    for key, label in pages.items():
        page = key.split("|", 1)[1]
        if not due(state.get(key), max_age):
            continue
        try:
            state[key] = {"label": label, **harvest.titles(page, "union"), "fetched": now_iso()}
        except (wp.WpError, KeyError) as ex:
            state[key] = {"label": label, "titles": [], "status": "error", "error": str(ex)[:120], "fetched": now_iso()}
        store.save("expand.json", state); n += 1
        log(f"  {key}: {state[key]['status']} {len(state[key]['titles'])} {state[key].get('error', '')}")
    return n


def step_categories(store, max_age, depth, cap, log):
    cache = store.load("categories.json", {})
    fresh = lambda e: not e.get("error") and (max_age is None or age_days(e.get("fetched")) <= max_age)
    categories.walk(cache, lambda: store.save("categories.json", cache), sources.CATEGORY_ROOTS, depth, cap, fresh, log)
    return len(cache)


def step_catfilter(store, log):
    """Keep the list-page titles whose Wikipedia categories mention war, atrocity, cost ...; ``continue`` is followed so a title with many categories is not truncated."""
    h = store.load("harvest.json", {"pages": {}})
    titles = sorted({t for v in h["pages"].values() for t in v.get("titles", [])})
    cache = store.load("cats.json", {})
    todo = [t for t in titles if t not in cache]
    log(f"  {len(titles)} titles; {len(todo)} to classify")
    for i in range(0, len(todo), 50):
        batch, got, cont, norm = todo[i:i + 50], {}, {}, {}
        while True:
            r = wp.api(action="query", prop="categories", cllimit="max", titles="|".join(t.replace("_", " ") for t in batch), redirects=1, clshow="!hidden", **cont)
            for p in r["query"]["pages"]:
                got.setdefault(p["title"].replace(" ", "_"), []).extend(c["title"] for c in p.get("categories", []))
            norm.update({x.get("from", "").replace(" ", "_"): x["to"].replace(" ", "_") for x in r["query"].get("redirects", [])})
            if "continue" in r:
                cont = r["continue"]
            else:
                break
        for t in batch:
            cache[t] = got.get(norm.get(t, t), got.get(t, []))
        store.save("cats.json", cache)
        if (i // 50) % 10 == 0:
            log(f"  {i}/{len(todo)}")
    keep, drop = [], []
    for t in titles:
        c = cache.get(t, [])
        (keep if any(sources.TITLE_KEEP_CATS.search(x) for x in c) and not any(sources.TITLE_DROP_CATS.search(x) for x in c) else drop).append(t)
    store.save("filtered.json", {"keep": keep, "drop": drop, "generated": now_iso()})
    log(f"  keep {len(keep)} drop {len(drop)}")


def candidates(here=os.path.dirname(os.path.abspath(__file__))):
    out = []
    for fn in ("testimony_seeds.txt", "cost_of_war_seeds.txt"):
        with open(os.path.join(here, fn), encoding="utf-8") as f:
            for line in f:
                if line.strip() and not line.startswith("#") and line.count("|") >= 2:
                    tag, label, url = line.strip().split("|", 2)
                    out.append((tag, label, url))
    return out


def step_verify(store, max_age, log, fetch=None):
    """GET each candidate URL (5 s per host); only a 2xx goes into the .ptorrent. Failures are kept with the reason and retried on every run."""
    ver, last = store.load("verified.json", {}), {}
    def default_fetch(url):
        req = urllib.request.Request(url, headers={"User-Agent": wp.useragent.for_url(url), "Accept": "text/html,text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=30) as f:
                return f.status, f.read(2000).decode("utf-8", "replace")[:80]
        except urllib.error.HTTPError as e:
            return e.code, ""
        except Exception as e:
            return type(e).__name__, ""
    fetch = fetch or default_fetch
    for tag, label, url in candidates():
        e = ver.get(url)
        if e and isinstance(e.get("code"), int) and 200 <= e["code"] < 300 and (max_age is None or age_days(e.get("checked")) <= max_age):
            continue
        host = re.match(r"https?://([^/]+)", url).group(1)
        gap = wp.DELAY - (time.time() - last.get(host, 0))
        if gap > 0:
            time.sleep(gap)
        code, note = fetch(url); last[host] = time.time()
        ver[url] = {"tag": tag, "label": label, "code": code, "note": re.sub(r"\s+", " ", note).strip(), "checked": now_iso()}
        store.save("verified.json", ver); log(f"  {code} {url}")


# ── assemble ──
def _doc(name, bin_, color, desc, tags, seeds):
    return {"ptorrent_version": "1.2", "type": "corpus", "name": name, "bin": bin_, "color": color, "description": desc, "primary_tags": tags,
            "crawl": {"seeds": seeds, "scope": {"max_pages": len(seeds), "max_depth": 0, "follow": "none", "same_host_only": False},
                      "politeness": {"default_delay_s": 5.0, "global_concurrency": 1}}}


def _seeds(items, cap=None):
    seen, out = set(), []
    for tag, url in items:
        if url in seen or sources.DENY.search(url):
            continue
        seen.add(url); out.append({"tag": tag, "url": url})
        if cap and len(out) >= cap:
            break
    return out


def _wiki(title):
    return WIKI + title.replace(" ", "_")


def assemble(store, out_dir, part_size=None, pd1_cap=None, pd2_cap=None, validate=True, log=print):
    part_size, pd1_cap, pd2_cap = part_size or sources.PART_SIZE, pd1_cap or sources.PD1_CAP, pd2_cap or sources.PD2_CAP
    os.makedirs(out_dir, exist_ok=True)
    expand, harv, filt = store.load("expand.json", {}), store.load("harvest.json", {"pages": {}}), store.load("filtered.json", {"keep": []})
    cats, ver, enum = store.load("categories.json", {}), store.load("verified.json", {}), store.load("enumerated.json", {})
    docs = []
    pd = lambda p: [(v.get("label", p.split("|")[0]), _wiki(t)) for k, v in expand.items() if k.startswith(p + "|") for t in v.get("titles", [])]
    docs.append(("pd1_foundations", _doc("Prime Directive I: Foundations (the analytical mind)", "monad_foundations.bin", "gold",
        "The analytical mind: the mathematical and scientific lineage as text. The mathematics has to be correct. Kept apart from Prime Directive II; never merged.", ["FOUNDATIONS"], _seeds(pd("PD1"), pd1_cap))))
    docs.append(("pd2_meaning", _doc("Prime Directive II: Meaning (the thinking mind)", "monad_meaning.bin", "blue",
        "The thinking mind: philosophy and literature as lived narrative. The philosophy need not be correct. Kept apart from Prime Directive I; never merged.", ["MEANING"], _seeds(pd("PD2"), pd2_cap))))
    # PD III: primary voices and the cost first, then the history
    voices = [(e.get("tag", "TESTIMONY"), u) for u, e in ver.items() if isinstance(e.get("code"), int) and 200 <= e["code"] < 300]
    voices += [("TESTIMONY", u) for urls in (enum.get("ushmm") or {}).values() for u in urls]
    labels = {t: v.get("label", "HISTORY") for v in harv.get("pages", {}).values() for t in v.get("titles", [])}
    cost = [("COST", _wiki(t)) for v in harv.get("pages", {}).values() if v.get("label") == "COST" for t in v.get("titles", [])]
    keep = [(labels.get(t, "HISTORY"), _wiki(t)) for t in filt.get("keep", [])]
    bycat = [("HISTORY", _wiki(p)) for c in cats.values() for p in c.get("pages", [])]
    pd3 = _seeds(voices + cost + keep + bycat)
    parts = [pd3[i:i + part_size] for i in range(0, len(pd3), part_size)] or [[]]
    for n, chunk in enumerate(parts, 1):
        docs.append((f"pd3_war_{n:03d}", _doc(f"Prime Directive III: Ptolemy's War Corpus (part {n} of {len(parts)})", "monad_war.bin", "red",
            "The history of warfare and conquest, the cost of war (human and economic), and what victims and survivors said. Ptolemy is a librarian: no weapon-making manuals.", ["WAR", "TESTIMONY", "COST"], chunk)))
    if validate:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core", "python"))
        from ptorrent_core import ptfile
    summary = {}
    for name, doc in docs:
        text = json.dumps(doc, ensure_ascii=False, indent=1)
        if validate:
            ptfile.parse(text)                                     # the core's own parser must accept it: a bad file is an error here, not at crawl time
        tmp = os.path.join(out_dir, name + ".ptorrent.part")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, os.path.join(out_dir, name + ".ptorrent"))
        summary[name] = len(doc["crawl"]["seeds"])
        log(f"  {name}.ptorrent: {summary[name]:,} seeds")
    return summary


def submit(store, out_dir, web, token_file, start, only=None, log=print):
    """Add the assembled .ptorrent files to the web API (a running ptorrentd) as jobs, and start them if ``start``. A job with the same name is left alone (not duplicated, not replaced).
    ``web`` is the daemon's address, ``token_file`` the file holding its session token (read here, never printed or stored); ``only`` limits it to those file stems."""
    with open(os.path.expanduser(token_file), encoding="utf-8") as f:
        token = f.read().strip()
    def rpc(method, params):
        req = urllib.request.Request(web.rstrip("/") + "/api/rpc", method="POST", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                     headers={"Content-Type": "application/json", "X-PTorrent-Token": token, "Origin": web.rstrip("/")})
        with urllib.request.urlopen(req, timeout=120) as r:
            body = json.loads(r.read())
        if body.get("error"):
            raise RuntimeError(body["error"].get("message", "rpc error"))
        return body["result"]
    have = {j["name"] for j in rpc("snapshot", {})["jobs"]}
    added = []
    for fn in sorted(os.listdir(out_dir)):
        stem = fn[:-len(".ptorrent")] if fn.endswith(".ptorrent") else None
        if not stem or (only and stem not in only):
            continue
        with open(os.path.join(out_dir, fn), encoding="utf-8") as f:
            doc = json.load(f)
        if doc["name"] in have:
            log(f"  {fn}: already a job ({doc['name']}); left as it is"); continue
        r = rpc("add", {"ptorrent": doc, "start": bool(start)})
        added.append(fn); log(f"  {fn}: added as job {r.get('job_id')}{' and started' if start else ''} ({len(doc['crawl']['seeds']):,} seeds)")
    return added


def status(store, log=print):
    h, ex, cats, ver = store.load("harvest.json", {"pages": {}}), store.load("expand.json", {}), store.load("categories.json", {}), store.load("verified.json", {})
    filt = store.load("filtered.json", {})
    pages = h.get("pages", {})
    def tally(book):
        c = {"ok": 0, "empty": 0, "error": 0}
        for e in book.values():
            c[e.get("status") or ("ok" if e.get("titles") else "empty")] = c.get(e.get("status") or ("ok" if e.get("titles") else "empty"), 0) + 1
        return c
    log(f"PD III list pages:   {tally(pages)}   titles {len({t for v in pages.values() for t in v.get('titles', [])}):,}")
    log(f"PD I/II pages:       {tally(ex)}")
    n = sum(len(c.get('pages', [])) for c in cats.values())
    log(f"category trees:      {len(cats)} categories, {n:,} article entries, {sum(1 for c in cats.values() if c.get('error'))} failed")
    log(f"catfilter:           keep {len(filt.get('keep', [])):,} drop {len(filt.get('drop', [])):,}")
    log(f"candidate URLs:      {sum(1 for e in ver.values() if isinstance(e.get('code'), int) and 200 <= e['code'] < 300)} ok of {len(ver)} checked")
    for k, e in list(pages.items()) + list(ex.items()):
        if (e.get("status") or ("ok" if e.get("titles") else "empty")) != "ok":
            log(f"  NEEDS ATTENTION  {k}: {e.get('status', 'empty')} {e.get('error', '')}")
    for u, e in ver.items():
        if not (isinstance(e.get("code"), int) and 200 <= e["code"] < 300):
            log(f"  NOT INCLUDED     {u}: {e.get('code')}")
    out = os.path.join(store.dir, "out")
    if os.path.isdir(out):
        for fn in sorted(os.listdir(out)):
            log(f"  output {fn} ({os.path.getsize(os.path.join(out, fn)):,} bytes)")


def import_old(store, src, log=print):
    """Copy an older harvest.json / expand.json / cats.json / enum2.json in; pages that came back empty are marked for retry; nothing in ``src`` is changed."""
    import shutil
    got = []
    for fn in ("harvest.json", "expand.json", "cats.json"):
        p = os.path.join(src, fn)
        if os.path.isfile(p) and not os.path.exists(store.path(fn)):
            shutil.copy2(p, store.path(fn)); got.append(fn)
    p = os.path.join(src, "enum2.json")
    if os.path.isfile(p) and not os.path.exists(store.path("enumerated.json")):
        d = json.load(open(p, encoding="utf-8"))
        store.save("enumerated.json", {"ushmm": d.get("ushmm", {})}); got.append("enum2.json (USHMM sitemap lists)")
    log(f"  imported: {', '.join(got) or 'nothing new'}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pd_lists", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["build", "update", "status", "assemble", "import", "submit"])
    ap.add_argument("src", nargs="?", help="import: the directory holding the older files")
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--max-age-days", type=float, default=30.0, help="update: re-fetch pages and categories older than this (default 30)")
    ap.add_argument("--depth", type=int, default=3, help="category tree depth (default 3)")
    ap.add_argument("--cat-cap", type=int, default=3000, help="at most this many categories (default 3000; at 5 s each that is about 4 hours)")
    ap.add_argument("--part-size", type=int, default=sources.PART_SIZE)
    ap.add_argument("--submit", metavar="URL", default="", help="after assembling, add the .ptorrent files to this web API as jobs (for example http://127.0.0.1:8801); PD I and II right after `expand`, PD III at the end")
    ap.add_argument("--token-file", default="~/.config/ptorrent/ptorrentd.token", help="the daemon's session token file (default: the systemd service's)")
    ap.add_argument("--start", action="store_true", help="with --submit: start the jobs as well as adding them")
    ap.add_argument("--skip", default="", help="comma list of steps to skip: lists,expand,categories,catfilter,verify")
    a = ap.parse_args(argv)
    store, skip = Store(a.data), set(filter(None, a.skip.split(",")))
    log = lambda m: print(f"{now_iso()} {m}", flush=True)
    if a.cmd == "status":
        return status(store)
    if a.cmd == "import":
        return import_old(store, os.path.expanduser(a.src or "."))
    if a.cmd == "assemble":                                        # reads files that are written atomically and writes atomically: safe beside a running build
        return assemble(store, store.path("out"), a.part_size, log=log)
    if a.cmd == "submit":
        return submit(store, store.path("out"), a.submit or "http://127.0.0.1:8801", a.token_file, a.start, log=log)
    with Lock(store):
        age = None if a.cmd == "build" else a.max_age_days
        for name, fn in (("expand", lambda: step_expand(store, age, log)), ("lists", lambda: step_lists(store, age, log)),
                         ("categories", lambda: step_categories(store, age, a.depth, a.cat_cap, log)), ("catfilter", lambda: step_catfilter(store, log)),
                         ("verify", lambda: step_verify(store, age, log))):
            if name in skip:
                continue
            log(f"step {name}"); fn()
            if name == "expand" and a.submit:                    # PD I and PD II are small and complete after `expand`: they start running now, not hours from now
                assemble(store, store.path("out"), a.part_size, log=log)
                submit(store, store.path("out"), a.submit, a.token_file, a.start, only={"pd1_foundations", "pd2_meaning"}, log=log)
        log("step assemble"); assemble(store, store.path("out"), a.part_size, log=log)
        if a.submit:
            log("step submit"); submit(store, store.path("out"), a.submit, a.token_file, a.start, log=log)
        log("done")


if __name__ == "__main__":
    from ptorrent_core.wikimedia_login import WikimediaLogin          # wp.py has already put core/python on the path
    wp.LOGIN = WikimediaLogin("~/.ptorrent")                         # does nothing unless sign-in is switched on in Settings
    main()
