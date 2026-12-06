"""The sanitizer catalogue (2026-12-05): every pattern compiles and does what its description says on a small case; the page's copy is the generated one; a .ptorrent carrying a choice is accepted."""
import os
import re
import sys

import pytest

root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(root, "releases", "web", "tools"))
from build_sanitizers_js import text  # noqa: E402
from ptorrent_core import Engine  # noqa: E402
from ptorrent_core.sanitizers import IDS, RULES  # noqa: E402

R = {r["id"]: [re.compile(x) for x in r["regex"]] for r in RULES}


def test_catalogue_is_complete_and_the_page_copy_is_current():
    assert len(IDS) == len(set(IDS))
    for r in RULES:
        assert r["name"] and r["description"] and r["regex"] and r["explain"]
    assert open(os.path.join(root, "releases", "web", "site", "js", "sanitizers.js"), encoding="utf-8").read() == text()


@pytest.mark.parametrize("rid,src,out", [
    ("control", "a\x00b﻿�", "ab"), ("hyphen", "consti-\n tution Gaul-\nRome", "constitution Gaul-\nRome"),
    ("tags", '<p a="1">x 2<3</p>', "x 2<3"), ("citations", "Rome[1] [Gallia][edit]", "Rome [Gallia]"),
    ("urls", "see https://a.org/x, ok", "see , ok"), ("menus", "Home\nThe senate met at dawn.\n", "The senate met at dawn.\n"),
    ("teiheader", "<teiHeader><a/></teiHeader>x<note>n</note>", "  x ")])
def test_removing_rules(rid, src, out):
    for x in R[rid]:
        src = x.sub("", src) if rid != "teiheader" else x.sub(" ", src)
    assert src.replace("  x ", "  x ") == out or (rid == "teiheader" and src.strip() == "x")


def test_keeping_rules():
    assert [m.group(1) for m in R["usage"][0].finditer("Home Menu\nThe legion marched to the Rhine. Short. a fragment")] == ["The legion marched to the Rhine."]
    assert [m.group(0) for m in R["numeric"][0].finditer("2.73 K, v2, 45%")] == ["2.73 K", "45%"]
    assert R["python"][0].search("    return x") and R["c"][0].search("int x = 1;")


def doc_with(san):
    return {"ptorrent_version": "1.2", "type": "corpus", "name": "san", "bin": "s.bin", "primary_tags": ["X"], "color": "cyan", "description": "t",
            "sanitize": san, "crawl": {"seeds": [{"tag": "W", "url": "https://example.org/x"}]}}


def test_a_job_defines_its_sanitizers_in_full(tmp_path):
    eng = Engine(str(tmp_path))
    regex = {n: x for r in RULES for n, x in zip(r["names"], r["regex"])}
    san = {"dialect": "python-re", "regex": regex, "action": {n: a for r in RULES for n, a in zip(r["names"], r["actions"])}, "script": "# mine"}
    jid = eng.add(doc_with(san))["job_id"]
    assert eng._jobs[jid].pf.raw["sanitize"] == san and len(regex) == len(RULES) + 2


@pytest.mark.parametrize("san", [{"regex": {"bad": "("}, "action": {"bad": "remove"}}, {"regex": {"x": "a"}}, {"regex": {"x": "a"}, "action": {"x": "format"}}, {"regex": ["a"]}, "tags"])
def test_a_sanitizer_that_cannot_be_run_is_refused(tmp_path, san):
    with pytest.raises(Exception, match="sanitize"):
        Engine(str(tmp_path)).add(doc_with(san))
