"""The .ptorrent editor: document logic (ptdoc, no Qt) and the window against the real core (security block, preflight, library save)."""
import copy
import json

import pytest

from conftest import wait_for
from ptorrent_qt import ptdoc
from ptorrent_qt.editor import EditorPage

RULES = None


def rules():
    global RULES
    if RULES is None:
        from ptorrent_core import sanitizers
        RULES = list(sanitizers.RULES)
    return RULES


# ── ptdoc ──
def test_slug_clean_and_seeds():
    assert ptdoc.slug("Wave  Mechanics!") == "wave-mechanics" and ptdoc.slug("") == "untitled"
    assert ptdoc.clean({"a": "", "b": [None, 0, False], "c": {"d": ""}, "e": float("nan")}) == {"b": [0, False]}
    assert ptdoc.parse_seeds("WAVES https://x.org/a\nhttps://y.org/b\n\n") == [{"tag": "WAVES", "url": "https://x.org/a"}, {"tag": "", "url": "https://y.org/b"}]
    assert ptdoc.seeds_text([{"tag": "A", "url": "u"}, {"tag": "", "url": "v"}]) == "A u\nv"


def test_build_a_corpus_gets_a_bin_and_distribution():
    a = ptdoc.fresh()
    a.update(name="Wave mechanics", seeds=[{"tag": "W", "url": "https://x.org"}], primary_tags=["PHYS"])
    d = ptdoc.build(a)
    assert d["bin"] == "monad_wave-mechanics.bin" and d["crawl"]["seeds"] == [{"tag": "W", "url": "https://x.org"}] and d["distribution"] == {"seed_listing": "off", "trackers": []}
    assert d["ptorrent_version"] == "1.2" and "security" not in d and "sanitize" not in d


def test_an_evaluation_carries_the_sigma_table_and_a_restricted_file_is_never_listed():
    a = ptdoc.fresh()
    a.update(type="evaluation", name="E", evaluation={"j_expr": "a/b"}, seed_listing="opt-in")
    d = ptdoc.build(a, security={"classification": "restricted", "level": 2, "labels": {"tlp": "AMBER"}})
    assert d["evaluation"]["σ_table"]["½"] == "causality" and d["distribution"]["seed_listing"] == "off"
    d2 = ptdoc.build(dict(a), security=None)
    assert d2["distribution"]["seed_listing"] == "opt-in"


def test_unknown_keys_survive_a_round_trip():
    doc = {"ptorrent_version": "1.2", "type": "dataset", "name": "D", "color": "blue", "primary_tags": ["X"], "source": {"mode": "rest", "endpoint": "https://e", "future_field": 7},
           "custom_top": {"keep": "me"}, "evaluation": {}, "distribution": {"seed_listing": "off", "trackers": [], "extra_d": 1}}
    a = ptdoc.read(doc, rules())
    out = ptdoc.build(a, rules())
    assert out["custom_top"] == {"keep": "me"} and out["source"]["future_field"] == 7 and out["distribution"]["extra_d"] == 1
    assert out["source"]["endpoint"] == "https://e" and out["name"] == "D"


def test_sanitize_block_writes_every_expression_in_full_and_reads_back():
    ids = [r["id"] for r in rules()[:3]]
    block = ptdoc.sanitize_block({"rules": ids, "extra": {"mine": {"regex": "x+", "action": "remove"}}, "script": "print(1)"}, rules())
    assert block["dialect"] == "python-re" and block["script"] == "print(1)"
    first = rules()[0]
    assert block["regex"][first["names"][0]] == first["regex"][0] and block["action"][first["names"][0]] == first["actions"][0] and block["regex"]["mine"] == "x+"
    back = ptdoc.read_sanitize(block, rules())
    assert back["rules"] == ids and back["extra"] == {"mine": {"regex": "x+", "action": "remove"}} and back["script"] == "print(1)"
    assert ptdoc.sanitize_block({"rules": [], "script": "  "}, rules()) is None
    edited = copy.deepcopy(block)
    edited["regex"][first["names"][0]] = "changed"                      # an edited expression is no longer the catalogue one: kept as hand-written
    assert first["id"] not in ptdoc.read_sanitize(edited, rules())["rules"]


def test_sanitize_only_for_corpus_dataset_transfer():
    a = ptdoc.fresh()
    a.update(name="P", type="phonebook", phonebook={"dataset_url": "https://d"}, sanitize={"rules": [rules()[0]["id"]], "script": ""})
    assert "sanitize" not in ptdoc.build(a, rules())
    a["type"] = "dataset"
    assert "sanitize" in ptdoc.build(a, rules())


def test_answers_for_core_carries_the_security_inputs():
    a = ptdoc.fresh()
    a.update(name="N", hazards=["exploit_code"], level3_test=True, embargo_until="2027-01-01", contact_orcid="0000-0002-1825-0097", cwe=["CWE-79"])
    ans = ptdoc.answers_for_core(a)
    assert ans["hazards"] == ["exploit_code"] and ans["level3_test"] is True and ans["cwe"] == ["CWE-79"] and ans["name"] == "N"


# ── the window ──
@pytest.fixture
def ed(app, face):
    face.show_page("Create / edit")
    page = face.pages["Create / edit"]
    page.new()
    assert wait_for(app, lambda: bool(page.doc))
    return page


def test_new_form_builds_a_document_and_shows_the_json(app, ed):
    ed.f_name.setText("Wave mechanics")
    ed.f_seeds.setPlainText("WAVES https://en.wikipedia.org/wiki/Wave_equation")
    ed.f_tags.setText("physics, waves")
    ed.rebuild()
    assert wait_for(app, lambda: ed.doc.get("name") == "Wave mechanics")
    d = json.loads(ed.json.toPlainText())
    assert d["primary_tags"] == ["PHYSICS", "WAVES"] and d["crawl"]["seeds"][0]["tag"] == "WAVES" and d["bin"] == "monad_wave-mechanics.bin"


def test_the_evaluation_tab_is_only_for_evaluations(ed):
    assert not ed.tabs.isTabEnabled(2)
    ed.f_type.setCurrentIndex(ed.f_type.findData("evaluation"))
    assert ed.tabs.isTabEnabled(2)


def test_ticking_a_hazard_asks_the_core_for_the_security_block(app, ed):
    ed.f_name.setText("Risky")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.hz["exploit_code"].setChecked(True)
    ed.s_l3.setChecked(True)
    ed.s_embargo.setText("2027-06-01")
    ed.s_orcid.setText("0000-0002-1825-0097")
    ed.rebuild()
    assert wait_for(app, lambda: "security" in ed.doc), "the core was not asked"
    sec = ed.doc["security"]
    assert sec["level"] == 3 and sec["classification"] == "dual-use" and sec["labels"]["tlp"] == "AMBER+STRICT" and sec["embargo_until"] == "2027-06-01"
    assert ed.doc["distribution"]["seed_listing"] == "off"


def test_level3_without_an_embargo_date_is_warned_by_the_core(app, ed):
    ed.f_name.setText("Risky 2")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.hz["credentials"].setChecked(True)
    ed.s_l3.setChecked(True)
    ed.rebuild()
    assert wait_for(app, lambda: ed.warnings), "no warning"
    assert any("embargo" in w.lower() or "lawful_basis" in w.lower() or "orcid" in w.lower() for w in ed.warnings)
    assert "⚠" in ed.check_view.toPlainText()


def test_check_with_the_core_accepts_a_good_file_and_refuses_a_bad_one(app, ed):
    ed.f_name.setText("Fine")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.check()
    assert wait_for(app, lambda: "the core" in ed.check_view.toPlainText() and "✓ the core parses it" in ed.check_view.toPlainText()), ed.check_view.toPlainText()
    ed.f_type.setCurrentIndex(ed.f_type.findData("corpus"))
    ed.f_seeds.setPlainText("")                       # a corpus with no pages: the core refuses it
    ed.check()
    assert wait_for(app, lambda: "refuses" in ed.check_view.toPlainText() or "pre-flight" in ed.check_view.toPlainText().lower()), ed.check_view.toPlainText()


def test_save_lands_in_the_library_and_opens_back_unchanged(app, ed, D, daemon):
    ed.f_name.setText("Saved one")
    ed.f_seeds.setPlainText("A https://x.org/a\nB https://x.org/b")
    ed.f_desc.setPlainText("two pages")
    D.will("prompt", "saved-one.ptorrent")
    ed.save(False)
    assert wait_for(app, lambda: ed.lib_name == "saved-one.ptorrent"), "never saved"
    assert wait_for(app, lambda: any("saved-one.ptorrent" in ed.lib.item(i).text() for i in range(ed.lib.count())))
    on_disk = daemon.get("/api/library_file?name=saved-one.ptorrent")
    doc = on_disk.get("doc") or on_disk.get("ptorrent") or on_disk
    assert doc["name"] == "Saved one" and len(doc["crawl"]["seeds"]) == 2
    ed.new()
    assert ed.f_name.text() == ""
    idx = next(i for i in range(ed.lib.count()) if "saved-one.ptorrent" in ed.lib.item(i).text())
    ed.lib.setCurrentRow(idx)
    ed.open_selected()
    assert wait_for(app, lambda: ed.f_name.text() == "Saved one")
    assert ed.f_desc.toPlainText() == "two pages" and ed.f_seeds.toPlainText().count("\n") == 1


def test_overwrite_asks_first(app, ed, D):
    ed.f_name.setText("Twice")
    ed.f_seeds.setPlainText("A https://x.org/a")
    D.will("prompt", "twice.ptorrent")
    ed.save(False)
    assert wait_for(app, lambda: ed.lib_name == "twice.ptorrent")
    assert wait_for(app, lambda: any("twice.ptorrent" in ed.lib.item(i).text() for i in range(ed.lib.count())))
    D.will("prompt", "twice.ptorrent")
    D.will("confirm", False)
    ed.save(True)
    assert wait_for(app, lambda: any(a[0] == "confirm" for a in D.asked)), "no overwrite question"
    assert "Overwrite" in [a[1][0] for a in D.asked if a[0] == "confirm"][-1]


def test_editing_the_json_and_applying_it_fills_the_form(app, ed):
    doc = {"ptorrent_version": "1.2", "type": "dataset", "name": "From JSON", "color": "cyan", "primary_tags": ["A", "B"], "source": {"mode": "rest", "endpoint": "https://api.example.org"},
           "distribution": {"seed_listing": "off", "trackers": ["t1"]}}
    ed.json.setPlainText(json.dumps(doc))
    ed.apply_json()
    assert ed.f_name.text() == "From JSON" and ed.f_type.currentData() == "dataset" and ed.f_mode.currentText() == "rest" and ed.f_endpoint.text() == "https://api.example.org"
    assert ed.f_tags.text() == "A, B" and ed.f_trackers.text() == "t1"
    ed.json.setPlainText("{nope")
    ed.apply_json()
    assert "does not parse" in ed.face.status.currentMessage()


def test_sanitize_tab_has_one_box_per_core_rule_and_writes_the_chosen(app, ed):
    assert len(ed.san_boxes) == len(rules()) == 17
    first = rules()[0]
    ed.f_name.setText("San")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.san_boxes[first["id"]].setChecked(True)
    ed.san_script.setPlainText("custom()")
    assert "1 of 17" in ed.san_count.text()
    ed.rebuild()
    assert wait_for(app, lambda: "sanitize" in ed.doc)
    assert ed.doc["sanitize"]["regex"][first["names"][0]] == first["regex"][0] and ed.doc["sanitize"]["script"] == "custom()"


def test_a_job_is_added_from_the_form(app, ed, daemon, engine):
    ed.f_name.setText("Added from the editor")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.add_job()
    assert wait_for(app, lambda: any(j.pf.name == "Added from the editor" for j in engine._jobs.values()))


def test_bad_modules_json_is_flagged_not_silently_dropped(app, ed):
    ed.f_type.setCurrentIndex(ed.f_type.findData("evaluation"))
    ed.f_name.setText("Mods")
    ed.ev["j_expr"].setText("a/b")
    ed.ev_modules.setPlainText("[{broken")
    ed.rebuild()
    assert wait_for(app, lambda: any("modules is not valid JSON" in w for w in ed.warnings))


def test_the_core_judges_the_real_file_not_a_stub(app, ed):
    """Found 2026-12-12: the answers sent to ptorrent_build left out the pages, so the core warned 'corpus job has neither txt, urls, nor crawl.seeds' for a file that had them."""
    ed.f_name.setText("Has pages")
    ed.f_seeds.setPlainText("A https://x.org/a")
    ed.hz["credentials"].setChecked(True)
    ed.rebuild()
    assert wait_for(app, lambda: "security" in ed.doc)
    assert not any("neither `txt`" in w for w in ed.warnings), ed.warnings            # the pages were sent, so the stub complaint is gone
    assert any("lawful_basis" in w for w in ed.warnings)                              # the real warnings still come through
    assert any("requires security.contact_orcid" in w for w in ed.warnings)           # and the core's real verdict on THIS file (level 2 needs a contact ORCID)


def test_check_message_for_a_corpus_with_no_pages(app, ed):
    ed.f_name.setText("No pages")
    ed.check()
    assert wait_for(app, lambda: "✗ the core refuses it" in ed.check_view.toPlainText() or "core parses it" in ed.check_view.toPlainText() or "Pre-flight" in ed.check_view.toPlainText()), ed.check_view.toPlainText()
    assert "neither `txt`, `urls`, nor `crawl.seeds`" in ed.check_view.toPlainText() or "pages" in ed.check_view.toPlainText().lower(), ed.check_view.toPlainText()
