"""The Julius Caesar corpus builder, offline: a small fake repository listing stands in for GitHub."""
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
from aggregators.caesar_corpus import build, sources  # noqa: E402


def tree(*paths):
    return {"tree": [{"path": p, "type": "blob", "size": 100 + i} for i, p in enumerate(paths)]}


T = tree("data/phi0448/phi001/phi0448.phi001.perseus-lat2.xml", "data/phi0448/phi001/phi0448.phi001.perseus-eng2.xml",
         "data/phi0448/phi002/phi0448.phi002.perseus-lat3.xml", "data/phi0448/phi002/phi0448.phi002.perseus-lat2.xml", "data/phi0448/phi002/phi0448.phi002.perseus-eng3.xml", "data/phi0448/phi002/phi0448.phi002.perseus-eng2.xml",
         "data/phi0448/phi002/__cts__.xml", "data/phi0430/phi001/phi0430.phi001.perseus-lat1.xml", "data/phi0430/README.md")


def test_index_takes_only_text_files_and_sorts_editions():
    idx = build.index_tree(T)
    assert set(idx) == {("phi0448", "phi001"), ("phi0448", "phi002"), ("phi0430", "phi001")}          # __cts__ and README are not texts
    assert [e[0] for e in idx[("phi0448", "phi002")]["lat"]] == [2, 3] and [e[0] for e in idx[("phi0448", "phi002")]["eng"]] == [2, 3]


def test_one_edition_per_language_source_then_english_disputed_tagged_separately():
    spec = {"own": [("phi0448", None)], "disputed": [("phi0430", "phi001")]}
    seeds, rows = build.seeds_for(spec, build.index_tree(T), "A/b", "c0ffee", "CAESAR", "CAESAR_DISPUTED")
    urls = [s["url"] for s in seeds]
    assert urls == ["https://raw.githubusercontent.com/A/b/c0ffee/" + p for p in (
        "data/phi0448/phi001/phi0448.phi001.perseus-lat2.xml", "data/phi0448/phi001/phi0448.phi001.perseus-eng2.xml",      # Latin, then its English: side by side
        "data/phi0448/phi002/phi0448.phi002.perseus-lat2.xml", "data/phi0448/phi002/phi0448.phi002.perseus-eng2.xml",      # the LOWEST-numbered edition of each language
        "data/phi0430/phi001/phi0430.phi001.perseus-lat1.xml")]
    assert [s["tag"] for s in seeds] == ["CAESAR"] * 4 + ["CAESAR_DISPUTED"]
    assert rows[1]["other_editions"] == {"lat": ["data/phi0448/phi002/phi0448.phi002.perseus-lat3.xml"], "eng": ["data/phi0448/phi002/phi0448.phi002.perseus-eng3.xml"]}   # kept in the manifest, not linked
    assert rows[1]["english"] is True and rows[2]["english"] is False                                 # the Spanish war has no English in the repository
    assert all(u.count("/c0ffee/") == 1 for u in urls)                                                # every link pinned to the commit, never a branch


def test_doc_weights_and_primary_tags_follow_the_tiers():
    d = build.doc_for("caesar", sources.AUTHORS["caesar"], [{"tag": "CAESAR", "url": "https://x.example/a"}])
    assert d["primary_tags"] == ["CAESAR"] and d["primary_weight"] == sources.WEIGHT["caesar"] and d["context_weight"] == 1.0
    assert sources.WEIGHT["caesar"] > sources.WEIGHT["close"] > sources.WEIGHT["account"] == 1.0        # Cody's order: Caesar, then Cicero and Cato, then everyone else
    assert sources.AUTHORS["cicero"]["tier"] == "close" and sources.AUTHORS["sallust"]["tier"] == "account"
    assert d["crawl"]["politeness"]["default_delay_s"] == 5.0


def test_tei_facts_reads_licence_and_names_and_copes_with_none():
    hdr = ('<TEI><teiHeader><fileDesc><titleStmt><title>De bello Gallico</title><editor>T. Rice Holmes</editor></titleStmt><publicationStmt><availability>'
           '<licence target="https://creativecommons.org/licenses/by-sa/4.0/">Available under CC BY-SA</licence></availability></publicationStmt></fileDesc></teiHeader>')
    f = build.tei_facts(hdr)
    assert f["title"] == "De bello Gallico" and f["licence_url"].endswith("by-sa/4.0/") and "T. Rice Holmes" in f["responsible"]
    assert build.tei_facts("<TEI><teiHeader><title>X</title></teiHeader>")["licence_url"] == ""


def test_assemble_writes_valid_ptorrents_and_a_manifest_naming_gaps_and_licence_basis(tmp_path):
    spec = {"own": [("phi0448", None)], "disputed": [("phi0430", "phi001")]}
    idx = build.index_tree(T)
    seeds, rows = build.seeds_for(spec, idx, sources.LATIN["repo"], sources.LATIN["commit"], "CAESAR", "CAESAR_DISPUTED")
    plan = {"authors": {"caesar": {"spec": sources.AUTHORS["caesar"], "seeds": seeds, "rows": rows}}}
    facts = {rows[0]["linked"]["lat"]: {"licence_url": "https://creativecommons.org/licenses/by-sa/4.0/"}}
    out = str(tmp_path / "out")
    summary = build.assemble(plan, facts, out, log=lambda m: None)
    assert summary == {"caesar": 5}
    doc = json.load(open(f"{out}/caesar.ptorrent"))
    assert doc["crawl"]["seeds"] == seeds and doc["name"].startswith("Julius Caesar corpus")
    m = json.load(open(f"{out}/manifest.json"))
    w = m["authors"]["caesar"]
    assert w["works_without_english"] == ["phi0430.phi001"] and m["weights_ASSIGNED"]["caesar"] == 3.0
    assert w["works"][0]["facts"]["lat"]["licence_basis"] == "the file's own header"
    assert "repository" in w["works"][0]["facts"]["eng"]["licence_basis"]                                # no header statement: the repository licence is named, not assumed silently


def test_http_get_is_polite_per_host(monkeypatch):
    sleeps, now = [], [1000.0]
    monkeypatch.setattr(build, "_sleep", lambda s: sleeps.append(s)); monkeypatch.setattr(build, "_clock", lambda: now[0]); build._last.clear()
    class R:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"x"
    monkeypatch.setattr(build.urllib.request, "urlopen", lambda req, timeout=0: R())
    build.http_get("https://a.example/1"); build.http_get("https://a.example/2"); build.http_get("https://b.example/1")
    assert sleeps == [build.DELAY]                                                                    # the second request to the same host waited; another host did not


THAYER_HTML = '''<TABLE><TR><TD><A HREF="
L/Roman/Texts/Cato/De_Agricultura/A*.html
" TARGET="Cato">I-LII</A></TD><TD><A HREF="
E/Roman/Texts/Cato/De_Agricultura/A*.html
" TARGET="Cato_E">1-52</A></TD></TR>
<TR><TD><A HREF="
L/Roman/Texts/Cato/De_Agricultura/B*.html
">LIII</A></TD></TR>
<A HREF="E/Roman/Texts/Plutarch/Lives/Cato_Major*.html">x</A>
<A HREF="E/Roman/Texts/Cassius_Dio/35*.html">35</A><A HREF="E/Roman/Texts/Cassius_Dio/36*.html">36</A><A HREF="E/Roman/Texts/Cassius_Dio/47*.html">47</A><A HREF="E/Roman/Texts/Cassius_Dio/48*.html">48</A>
<P>The English translation is by Hooper and Ash. Both text and translation are in the public domain. As usual, I retyped it.</P>'''


def test_thayer_pairs_latin_then_english_and_ignores_other_texts():
    spec = {"kind": "pairs", "key": "Cato/De_Agricultura/"}
    seeds, rows, rights = build.thayer_seeds(spec, THAYER_HTML, "CATO")
    assert [s["url"] for s in seeds] == [sources.THAYER + "L/Roman/Texts/Cato/De_Agricultura/A*.html", sources.THAYER + "E/Roman/Texts/Cato/De_Agricultura/A*.html",
                                          sources.THAYER + "L/Roman/Texts/Cato/De_Agricultura/B*.html"]                  # side by side; the Plutarch page is not Cato's text
    assert rows[0]["english"] is True and rows[1]["english"] is False and "public domain" in rights


def test_thayer_books_keeps_only_the_wanted_range():
    seeds, rows, _ = build.thayer_seeds({"kind": "books", "key": "Cassius_Dio/", "books": (36, 47)}, THAYER_HTML, "DIO")
    assert [r["work_id"] for r in rows] == ["36", "47"] and all(r["linked"].keys() == {"eng"} for r in rows)


def test_first1k_and_perseus_edition_names_both_index():
    t = tree("data/tlg0657/tlg001/tlg0657.tlg001.1st1K-grc1.xml", "data/tlg0007/tlg048/tlg0007.tlg048.perseus-grc2.xml", "data/tlg0007/tlg048/tlg0007.tlg048.perseus-eng2.xml")
    idx = build.index_tree(t)
    assert set(idx) == {("tlg0657", "tlg001"), ("tlg0007", "tlg048")} and idx[("tlg0007", "tlg048")].keys() == {"grc", "eng"}
    seeds, rows = build.seeds_for({"own": [("tlg0007", "tlg048")]}, idx, "G/r", "abc", "PLUTARCH", "PLUTARCH_DISPUTED")
    assert [s["url"].split(".")[-2] for s in seeds] == ["perseus-grc2", "perseus-eng2"] and rows[0]["source_language"] == "grc"      # Greek, then English


def test_verify_marks_failures_and_only_submits_when_every_link_answers(tmp_path, monkeypatch):
    out = tmp_path / "d"; out.mkdir()
    plan = {"authors": {"x": {"spec": sources.AUTHORS["caesar"], "rows": [], "seeds": [{"tag": "T", "url": "https://ok.example/a"}, {"tag": "T", "url": "https://bad.example/b"}]}}}
    (out / "plan.json").write_text(json.dumps(plan))
    monkeypatch.setattr(build, "http_get", lambda u, rng=None, accept="*/*": (206, "x") if "ok." in u else (404, ""))
    submitted = []
    import aggregators.prime_directives.pd_lists as pdl
    monkeypatch.setattr(pdl, "submit", lambda *a, **k: submitted.append(a))
    build.main(["verify", "--data", str(out), "--then-submit"])
    v = json.load(open(out / "verified.json"))
    assert v["https://ok.example/a"]["ok"] is True and v["https://bad.example/b"]["status"] == 404
    assert submitted == []                                                                     # one bad link: nothing is submitted
    monkeypatch.setattr(build, "http_get", lambda u, rng=None, accept="*/*": (200, "x"))
    build.main(["verify", "--data", str(out), "--then-submit"])
    assert len(submitted) == 1                                                                 # all good now (the earlier ok link was kept, the bad one re-checked)
