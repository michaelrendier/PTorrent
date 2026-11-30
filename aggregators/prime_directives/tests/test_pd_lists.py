"""The Prime Directive list builders, offline: a fake Wikipedia API stands in for the network (nothing here touches the internet)."""
import json
import os
import sys
import time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
from aggregators.prime_directives import categories, harvest, pd_lists, sources, wp  # noqa: E402

TABLE = '<table class="wikitable"><tr><th>Name</th></tr><tr><td><a href="/wiki/Battle_of_Marathon">x</a></td></tr><tr><td><a href="/wiki/1999">y</a><a href="/wiki/Siege_of_Troy">z</a></td></tr></table>'
BULLETS = '<ul><li><a href="/wiki/Siege_of_Leningrad">a</a></li><li><a href="/wiki/Category:Sieges">c</a></li><li><a href="/wiki/Siege_of_Vienna">b</a></li></ul>'


class Fake:
    """api(**params) -> canned answers keyed on action; records every call."""
    def __init__(self, pages=None, members=None, cats=None):
        self.pages, self.members, self.cats, self.calls = pages or {}, members or {}, cats or {}, []
    def __call__(self, **p):
        self.calls.append(p)
        if p["action"] == "parse":
            if p["page"] not in self.pages:
                raise wp.WpError("missingtitle: no such page")
            if p.get("prop") == "links":
                return {"parse": {"links": self.pages[p["page"]]}}
            return {"parse": {"text": self.pages[p["page"]]}}
        if p.get("list") == "categorymembers":
            pages = self.members.get(p["cmtitle"], [[]])
            i = int(p.get("cmcontinue", 0))
            out = {"query": {"categorymembers": pages[i]}}
            if i + 1 < len(pages):
                out["continue"] = {"cmcontinue": str(i + 1)}
            return out
        if p.get("prop") == "categories":
            i = int(p.get("clcontinue", 0)); titles = p["titles"].split("|")
            rows = self.cats.get("pages", [[]])
            out = {"query": {"pages": [{"title": t, "categories": [{"title": c} for c in self.cats.get(t.replace(" ", "_"), [])[i * 2:(i + 1) * 2]]} for t in titles]}}
            if any(len(self.cats.get(t.replace(" ", "_"), [])) > (i + 1) * 2 for t in titles):
                out["continue"] = {"clcontinue": str(i + 1)}
            return out
        raise AssertionError(p)


@pytest.fixture
def store(tmp_path):
    return pd_lists.Store(str(tmp_path / "data"))


def use(monkeypatch, fake):
    monkeypatch.setattr(wp, "api", fake)
    return fake


def test_tables_then_bullets_and_empty_is_a_failure(monkeypatch):
    use(monkeypatch, Fake(pages={"T": TABLE, "B": BULLETS, "E": "<p>nothing</p>"}))
    assert harvest.titles("T") == {"status": "ok", "method": "tables", "titles": ["Battle_of_Marathon", "Siege_of_Troy"]}          # a year is skipped, the next link in the cell is taken
    r = harvest.titles("B")
    assert r["status"] == "ok" and r["method"] == "bullets" and r["titles"] == ["Siege_of_Leningrad", "Siege_of_Vienna"]            # Category: links are skipped
    assert harvest.titles("E")["status"] == "empty"
    assert harvest.titles("T", "union")["titles"] == ["Battle_of_Marathon", "Siege_of_Troy"]


def test_failed_and_empty_pages_are_retried_ok_pages_are_not(monkeypatch, store):
    fake = use(monkeypatch, Fake(pages={"A": TABLE, "E": "<p>nothing</p>"}))
    monkeypatch.setattr(sources, "PD3_LISTS", {"A": "X", "E": "X", "Missing": "X"})
    monkeypatch.setattr(pd_lists.wp, "api", fake)
    store.save("harvest.json", {"pages": {}, "massacre_pages": []})
    pd_lists.step_lists(store, None, lambda m: None)
    h = store.load("harvest.json", {})["pages"]
    assert h["A"]["status"] == "ok" and h["E"]["status"] == "empty" and h["Missing"]["status"] == "error" and "missingtitle" in h["Missing"]["error"]
    n0 = len(fake.calls)
    fake.pages["E"] = BULLETS                                                                  # the page now has content; A must not be fetched again
    pd_lists.step_lists(store, None, lambda m: None)
    refetched = [c["page"] for c in fake.calls[n0:] if c.get("prop") == "text"]
    assert sorted(refetched) == ["E", "Missing"] and store.load("harvest.json", {})["pages"]["E"]["status"] == "ok"


def test_update_refetches_only_stale_ok_pages(monkeypatch, store):
    fake = use(monkeypatch, Fake(pages={"A": TABLE, "B": TABLE}))
    monkeypatch.setattr(sources, "PD3_LISTS", {"A": "X", "B": "X"})
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 40 * 86400))
    store.save("harvest.json", {"massacre_pages": [], "massacre_index_fetched": pd_lists.now_iso(), "pages": {
        "A": {"label": "X", "titles": ["t"], "status": "ok", "fetched": old}, "B": {"label": "X", "titles": ["t"], "status": "ok", "fetched": pd_lists.now_iso()}}})
    pd_lists.step_lists(store, 30.0, lambda m: None)
    assert [c["page"] for c in fake.calls if c.get("prop") == "text"] == ["A"]


def test_imported_entries_without_status_are_trusted_unless_empty(monkeypatch, store, tmp_path):
    src = tmp_path / "old"; src.mkdir()
    (src / "harvest.json").write_text(json.dumps({"pages": {"Full": {"label": "X", "titles": ["a"]}, "Empty": {"label": "X", "titles": []}}, "massacre_pages": []}))
    (src / "enum2.json").write_text(json.dumps({"ushmm": {"s": ["https://encyclopedia.ushmm.org/a"]}, "docsouth_zips": []}))
    pd_lists.import_old(store, str(src), lambda m: None)
    h = store.load("harvest.json", {})["pages"]
    assert not pd_lists.due(h["Full"], None) and pd_lists.due(h["Empty"], None)               # the old silent failure is now due for retry
    assert store.load("enumerated.json", {})["ushmm"]["s"] == ["https://encyclopedia.ushmm.org/a"]
    assert (src / "harvest.json").exists()                                                      # the source is untouched


def test_category_walk_follows_continue_respects_depth_cap_and_name_filters(monkeypatch):
    m = {"Category:Wars": [[{"ns": 0, "title": "W1"}, {"ns": 14, "title": "Category:Wars by period"}], [{"ns": 0, "title": "W2"}, {"ns": 14, "title": "Category:War films"}]],
         "Category:Wars by period": [[{"ns": 0, "title": "W3"}, {"ns": 14, "title": "Category:Battles of antiquity"}]],
         "Category:Battles of antiquity": [[{"ns": 0, "title": "W4"}]]}
    use(monkeypatch, Fake(members=m)); cache = {}
    categories.walk(cache, lambda: None, ["Category:Wars"], depth=1, cap=10, fresh=lambda e: True, log=lambda x: None)
    assert set(cache) == {"Category:Wars", "Category:Wars by period"}                           # depth 1 stops before antiquity; "War films" is fiction/media: never followed
    assert cache["Category:Wars"]["pages"] == ["W1", "W2"]                                     # BOTH result pages were read (continue followed)
    cache2 = {}
    categories.walk(cache2, lambda: None, ["Category:Wars"], depth=3, cap=2, fresh=lambda e: True, log=lambda x: None)
    assert len(cache2) == 2                                                                    # the cap holds
    cache3 = {}
    categories.walk(cache3, lambda: None, ["Category:Wars"], depth=3, cap=10, fresh=lambda e: True, log=lambda x: None)
    assert "Category:Battles of antiquity" in cache3


def test_catfilter_follows_continue(monkeypatch, store):
    store.save("harvest.json", {"pages": {"P": {"label": "X", "titles": ["Many_cats", "Person"], "status": "ok"}}})
    use(monkeypatch, Fake(cats={"Many_cats": ["Category:Photos", "Category:Stubs", "Category:Massacres in Asia"], "Person": ["Category:1900 births", "Category:War poets"]}))
    pd_lists.step_catfilter(store, lambda m: None)
    f = store.load("filtered.json", {})
    assert f["keep"] == ["Many_cats"] and f["drop"] == ["Person"]                               # the war category was on the SECOND result page; "births" drops a person


def test_only_one_run_at_a_time(store):
    with pd_lists.Lock(store):
        with pytest.raises(SystemExit, match="another prime_directives run"):
            with pd_lists.Lock(store):
                pass
    with pd_lists.Lock(store):                                                                  # released: a new run may start
        pass


def test_verify_keeps_failures_and_retries_them(monkeypatch, store):
    monkeypatch.setattr(wp, "DELAY", 0)
    monkeypatch.setattr(pd_lists, "candidates", lambda: [("TESTIMONY", "A", "https://a.example/x"), ("COST", "B", "https://b.example/y")])
    pd_lists.step_verify(store, None, lambda m: None, fetch=lambda u: (200, "ok") if "a.example" in u else (503, ""))
    v = store.load("verified.json", {})
    assert v["https://a.example/x"]["code"] == 200 and v["https://b.example/y"]["code"] == 503
    calls = []
    pd_lists.step_verify(store, None, lambda m: None, fetch=lambda u: (calls.append(u), (200, ""))[1])
    assert calls == ["https://b.example/y"]                                                     # the 200 is kept; the failure is retried


def test_assemble_writes_valid_split_capped_denied_ptorrents(store, tmp_path):
    wiki = lambda *t: {"titles": list(t), "status": "ok", "label": "X"}
    store.save("expand.json", {"PD1|a": {**wiki(*[f"M{i}" for i in range(10)]), "label": "FOUNDATIONS"}, "PD2|b": {**wiki("P1", "P2"), "label": "MEANING"}})
    store.save("harvest.json", {"pages": {"c": {**wiki("Battle_one", "Battle_two", "Dup"), "label": "BATTLES"}, "d": {**wiki("Cost_of_war", "Dup"), "label": "COST"}}})
    store.save("filtered.json", {"keep": ["Battle_one", "Battle_two", "Dup", "How_to_make_a_bomb"]})
    store.save("categories.json", {"Category:Wars": {"pages": ["Dup", "From_category"], "subcats": []}})
    store.save("verified.json", {"https://v.example/ok": {"tag": "TESTIMONY", "code": 200}, "https://v.example/bad": {"tag": "TESTIMONY", "code": 503}})
    store.save("enumerated.json", {"ushmm": {"s": ["https://encyclopedia.ushmm.org/content/en/article/x"]}})
    out = str(tmp_path / "out")
    summary = pd_lists.assemble(store, out, part_size=4, pd1_cap=3, pd2_cap=3, log=lambda m: None)
    assert summary["pd1_foundations"] == 3 and summary["pd2_meaning"] == 2                      # PD I / II are capped and kept apart
    parts = sorted(n for n in summary if n.startswith("pd3_war_"))
    assert len(parts) >= 2 and all(summary[n] <= 4 for n in parts)                              # PD III is split into parts
    urls = [s["url"] for n in parts for s in json.load(open(f"{out}/{n}.ptorrent"))["crawl"]["seeds"]]
    assert len(urls) == len(set(urls))                                                          # no duplicates across parts
    assert "https://v.example/ok" in urls and "https://v.example/bad" not in urls              # only verified URLs
    assert not any("bomb" in u.lower() for u in urls)                                           # the denylist: Ptolemy is a librarian, not an armourer
    assert urls.index("https://v.example/ok") < urls.index("https://en.wikipedia.org/wiki/Battle_one")    # voices and the cost come before the history
    d = json.load(open(f"{out}/{parts[0]}.ptorrent"))
    assert d["crawl"]["politeness"]["default_delay_s"] == 5.0 and "COST" in d["primary_tags"] and "analytical" in json.load(open(f"{out}/pd1_foundations.ptorrent"))["name"]
    assert "thinking" in json.load(open(f"{out}/pd2_meaning.ptorrent"))["name"]
    pd1 = {s["url"] for s in json.load(open(f"{out}/pd1_foundations.ptorrent"))["crawl"]["seeds"]}
    pd2 = {s["url"] for s in json.load(open(f"{out}/pd2_meaning.ptorrent"))["crawl"]["seeds"]}
    assert not (pd1 & pd2)


def test_submit_adds_new_jobs_only_and_never_prints_the_token(store, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"; out.mkdir()
    for n in ("pd1_foundations", "pd2_meaning", "pd3_war_001"):
        (out / f"{n}.ptorrent").write_text(json.dumps({"name": f"Job {n}", "crawl": {"seeds": [{"tag": "T", "url": "https://x.example/"}]}}))
    tok = tmp_path / "tok"; tok.write_text("SECRET-TOKEN\n")
    calls = []
    class R:
        def __init__(self, body): self.body = body
        def read(self): return json.dumps({"result": self.body}).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, timeout=0):
        b = json.loads(req.data); calls.append((b["method"], b["params"], req.headers["X-pTorrent-token"] if "X-pTorrent-token" in req.headers else req.get_header("X-ptorrent-token")))
        return R({"jobs": [{"name": "Job pd2_meaning"}]} if b["method"] == "snapshot" else {"job_id": "j" + str(len(calls))})
    monkeypatch.setattr(pd_lists.urllib.request, "urlopen", fake_urlopen)
    lines = []
    added = pd_lists.submit(store, str(out), "http://127.0.0.1:8801", str(tok), True, log=lines.append)
    assert added == ["pd1_foundations.ptorrent", "pd3_war_001.ptorrent"]                       # pd2 was already a job: not duplicated
    adds = [c for c in calls if c[0] == "add"]
    assert len(adds) == 2 and all(c[1]["start"] is True and c[2] == "SECRET-TOKEN" for c in adds)
    assert "SECRET-TOKEN" not in " ".join(lines)                                               # the token is used, never logged
    calls.clear()
    assert pd_lists.submit(store, str(out), "http://127.0.0.1:8801", str(tok), False, only={"pd3_war_001"}, log=lambda m: None) == ["pd3_war_001.ptorrent"]
