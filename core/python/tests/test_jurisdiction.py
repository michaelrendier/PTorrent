"""Jurisdiction rules (ptorrent_core/jurisdiction.py): a seed's classes, where it sits, where it is going, and the road between."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import jurisdiction as J  # noqa: E402
from ptorrent_core.errors import PtError  # noqa: E402


def pack(rules, **kw):
    return J.Pack({"format": 1, "version": kw.pop("version", "t1"), "groups": {"EU": list(J.EU27)}, "rules": rules, **kw})


def rule(id, side, where, effect, classes=("exploit-code",), status="reviewed", **kw):
    r = {"id": id, "side": side, "classes": list(classes), "effect": effect, "status": status, **kw}
    if side == "pair": r["from"], r["to"] = where
    else: r["where"] = list(where)
    if status == "reviewed": r.update(reviewed_by="A. Analyst", reviewed_on="2026-11-30")
    if effect == "conditional": r.setdefault("conditions", ["file the notice"])
    return r


CL = ["exploit-code"]


def d(p, frm, to, cl=CL): return J.evaluate(p, cl, frm, to)


# ── the two ends and the road between ──
def test_legal_in_the_eu_but_refused_in_the_us_is_refused_both_ways():
    p = pack([rule("eu.hold", "to", ["EU"], "allow"), rule("eu.send", "from", ["EU"], "allow"), rule("us.hold", "to", ["US"], "refuse", note="not lawful to hold"), rule("us.send", "from", ["US"], "allow")])
    assert d(p, "DE", "FR")["decision"] == "allow"                                         # inside the EU: unrestricted
    r = d(p, "DE", "US"); assert r["decision"] == "refuse" and r["can_grant"] is False and any(x["rule"] == "us.hold" and x["side"] == "to" for x in r["reasons"])
    assert d(p, "US", "DE")["decision"] == "allow"                                         # the same data may go the other way: the US end allows sending, the EU end allows holding
    assert d(p, "US", "US")["decision"] == "refuse"                                        # and may not even stay where holding is refused


def test_the_pair_rule_judges_the_corridor():
    p = pack([rule("a", "from", ["EU"], "allow"), rule("b", "to", ["US"], "allow"), rule("eu-us", "pair", (["EU"], ["US"]), "conditional", conditions=["use the agreed transfer clause"])])
    r = d(p, "FR", "US"); assert r["decision"] == "conditional" and r["conditions"] == ["use the agreed transfer clause"] and r["needs_ack"] is True and r["can_grant"] is True
    assert d(p, "US", "FR")["decision"] == "hold"                                         # the corridor rule is one way; the reverse has no rules on file (US has no 'from' rule): held


def test_strictest_effect_wins():
    p = pack([rule("a", "to", ["DE"], "allow"), rule("b", "to", ["DE"], "hold"), rule("c", "to", ["DE"], "conditional"), rule("s", "from", ["US"], "allow")])
    assert d(p, "US", "DE")["decision"] == "hold"
    p2 = pack([rule("a", "to", ["DE"], "allow"), rule("b", "to", ["DE"], "refuse"), rule("s", "from", ["US"], "allow")]); assert d(p2, "US", "DE")["decision"] == "refuse"


# ── no rule, no door ──
def test_no_rule_for_a_country_is_a_hold_never_an_allow():
    p = pack([rule("s", "from", ["US"], "allow")])
    r = d(p, "US", "JP"); assert r["decision"] == "hold" and any(x["side"] == "to" and not x["listed"] and "no rule on file for JP" in x["text"] for x in r["reasons"])
    assert d(p, "JP", "US")["decision"] == "hold"
    assert d(pack([]), "US", "US")["decision"] == "hold"                                  # an empty pack opens nothing


@pytest.mark.parametrize("bad", ["", None, "XX", "usa", "U", "12", 5])
def test_unknown_location_is_a_hold(bad):
    p = pack([rule("s", "from", ["US"], "allow"), rule("t", "to", ["US"], "allow")])
    r = d(p, "US", bad); assert r["decision"] == "hold" and any("location is unknown" in x["text"] for x in r["reasons"])


def test_an_unreviewed_rule_can_only_close_doors():
    p = pack([rule("s", "from", ["US"], "allow", status="unverified"), rule("t", "to", ["DE"], "allow", status="reviewed")])
    r = d(p, "US", "DE"); assert r["decision"] == "hold" and r["unreviewed"] is True and any("unreviewed" in x["text"] for x in r["reasons"])       # an unverified allow holds
    p = pack([rule("s", "from", ["US"], "allow"), rule("t", "to", ["DE"], "conditional", status="unverified")]); assert d(p, "US", "DE")["decision"] == "hold"  # so does a conditional
    p = pack([rule("s", "from", ["US"], "allow"), rule("t", "to", ["DE"], "refuse", status="unverified")]); assert d(p, "US", "DE")["decision"] == "refuse"  # an unverified refuse stands
    p = pack([rule("s", "from", ["US"], "allow"), rule("t", "to", ["DE"], "allow")]); r = d(p, "US", "DE"); assert r["decision"] == "allow" and r["unreviewed"] is False


def test_ordinary_data_is_not_touched():
    r = J.evaluate(pack([]), [], "US", "DE"); assert r["decision"] == "allow" and r["can_grant"] and r["needs_ack"] is False
    assert J.evaluate(pack([]), ["not-a-class"], "US", "DE")["decision"] == "allow"
    assert J.restricted_classes({"labels": {"hazard_class": ["exploit-code", "bogus"]}}) == ["exploit-code"]
    assert J.restricted_classes({"track": "cybersecurity", "labels": {}}) == ["cybersecurity"] and J.restricted_classes({"track": "general"}) == [] and J.restricted_classes(None) == []


def test_rules_apply_only_to_their_classes():
    p = pack([rule("s", "from", ["US"], "allow", classes=["*"]), rule("t", "to", ["DE"], "allow", classes=["credential-dump"])])
    assert d(p, "US", "DE", ["credential-dump"])["decision"] == "allow"
    assert d(p, "US", "DE", ["exploit-code"])["decision"] == "hold"                        # no DE rule for this class: unlisted
    assert d(p, "US", "DE", ["exploit-code", "credential-dump"])["decision"] == "hold"      # any one class with no cover holds the lot


def test_groups_expand_and_country_codes_are_case_insensitive():
    p = pack([rule("s", "from", ["EU"], "allow"), rule("t", "to", ["EU"], "allow")])
    assert d(p, "nl", "pl")["decision"] == "allow" and d(p, "NL", "CH")["decision"] == "hold"


# ── the baseline ──
def test_baseline_only_restricts_and_is_unreviewed():
    b = J.Pack.baseline(); s = b.summary()
    assert s["reviewed_rules"] == 0 and s["unreviewed_rules"] == s["rules"] > 0 and "EU" in s["groups"] and len(J.EU27) == 27
    for frm, to in (("US", "DE"), ("DE", "US"), ("GB", "FR"), ("JP", "BR"), ("DE", "DE")):
        for cl in (["exploit-code"], ["credential-dump"], ["pre-publication-vuln"], ["pii"], ["cybersecurity"]):
            assert J.evaluate(b, cl, frm, to)["decision"] in ("hold", "refuse")             # nothing restricted is ever allowed by the baseline
    r = J.evaluate(b, ["exploit-code"], "US", "DE"); assert {x["rule"] for x in r["reasons"]} >= {"us.export.intrusion", "de.possess.tools"} and r["needs_ack"]


# ── validation: fail closed ──
GOOD = {"format": 1, "version": "v1", "groups": {"EU": ["DE", "FR"]}, "rules": [rule("a", "to", ["EU"], "allow")]}


@pytest.mark.parametrize("mut", [
    lambda x: x.update(format=2), lambda x: x.update(version=""), lambda x: x.update(version="a/b"), lambda x: x.update(rules="no"), lambda x: x.update(groups={"us": ["DE"]}),
    lambda x: x.update(groups={"US": ["DE"]}), lambda x: x.update(groups={"G": ["ZZ"]}), lambda x: x.update(groups={"G": []}), lambda x: x.update(defaults={"unlisted": "allow"}),
    lambda x: x.update(defaults={"other": "hold"}), lambda x: x["rules"][0].update(side="both"), lambda x: x["rules"][0].update(where=["ZZ"]), lambda x: x["rules"][0].update(where=[]),
    lambda x: x["rules"][0].update(classes=["bogus"]), lambda x: x["rules"][0].update(effect="maybe"), lambda x: x["rules"][0].update(status="trusted"),
    lambda x: x["rules"][0].pop("reviewed_by"), lambda x: x["rules"][0].update(reviewed_on="yesterday"), lambda x: x["rules"][0].update(id="a b"),
    lambda x: x["rules"].append(copy.deepcopy(x["rules"][0])), lambda x: x["rules"][0].update(effect="conditional"), lambda x: x["rules"][0].update(citation="x" * 501),
    lambda x: x["rules"][0].update(conditions="do it"), lambda x: x["rules"].__setitem__(0, 5)])
def test_pack_validation_is_fail_closed(mut):
    doc = copy.deepcopy(GOOD); mut(doc)
    with pytest.raises(PtError): J.Pack(doc)


def test_a_default_can_only_tighten():
    p = pack([rule("s", "from", ["US"], "allow")], defaults={"unlisted": "refuse"})
    assert d(p, "US", "JP")["decision"] == "refuse"


# ── packs on disk: versioned, never overwritten ──
def test_import_activate_history_and_never_overwrite(tmp_path):
    jr = J.JurisdictionRules(str(tmp_path))
    assert jr.active().version == J.Pack.baseline().version and jr.summary()["baseline"] is True and jr.versions() == []
    s = jr.import_pack({**GOOD, "version": "2026.12.1"}); assert s["active"] and jr.active().version == "2026.12.1" and jr.versions() == ["2026.12.1"]
    assert oct(os.stat(jr._path("2026.12.1")).st_mode & 0o777) == "0o600"
    jr.import_pack({**GOOD, "version": "2026.12.1"})                                         # the identical pack again is fine
    with pytest.raises(PtError, match="never overwritten"): jr.import_pack({**GOOD, "version": "2026.12.1", "rules": []})
    jr.import_pack({**GOOD, "version": "2026.12.2", "rules": []}); assert jr.active().version == "2026.12.2" and jr.versions() == ["2026.12.1", "2026.12.2"]
    jr.activate("2026.12.1"); assert jr.active().version == "2026.12.1"                        # rolling back is allowed; nothing was deleted
    with pytest.raises(PtError): jr.activate("nope")
    with pytest.raises(PtError): jr.import_pack({"format": 1, "version": "bad", "rules": [{"id": "x"}]})
    assert jr.versions() == ["2026.12.1", "2026.12.2"]                                          # a refused pack leaves no trace
    os.remove(jr._path("2026.12.1")); assert jr.active_version() == "" and jr.active().version == J.Pack.baseline().version      # a missing active pack falls back to the strict baseline
