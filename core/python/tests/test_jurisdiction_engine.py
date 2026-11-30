"""Jurisdiction on the Engine: node location, the check, requests carrying the recipient's country, the recorded acknowledgement, the gate before a grant."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrent_core import jurisdiction as J  # noqa: E402
from ptorrent_core.errors import PtError  # noqa: E402
from ptorrent_core.identity import Identity, VERIFIED  # noqa: E402

ORCID = "0000-0002-1825-0097"


def cyber_doc(name="Exploit samples", classes=("exploit-code",)):
    return {"ptorrent_version": "1.2", "type": "corpus", "name": name, "bin": "monad_x.bin", "txt": "x.txt", "color": "red",
            "security": {"level": 1, "classification": "restricted", "labels": {"tlp": "AMBER", "hazard_class": list(classes)}}}


ORDINARY = {"ptorrent_version": "1.2", "type": "corpus", "name": "Plain corpus", "bin": "monad_p.bin", "txt": "p.txt", "color": "blue"}


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng")); e.identity._id = Identity(state=VERIFIED, orcid=ORCID, name="Owner"); yield e; e.close()


def seed(e, doc):
    jid = e.add(doc)["job_id"]
    return e.artifacts.acquire(b"payload " + doc["name"].encode(), kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": doc.get("security", {}).get("labels", {}).get("tlp", "CLEAR")}).file_hash


def reviewed(version, rules):
    return {"format": 1, "version": version, "groups": {"EU": list(J.EU27)}, "rules": rules}


def rv(id, side, where, effect, **kw):
    r = {"id": id, "side": side, "where": where, "classes": ["exploit-code"], "effect": effect, "status": "reviewed", "reviewed_by": "A. Analyst", "reviewed_on": "2026-11-30", **kw}
    if effect == "conditional": r.setdefault("conditions", ["file the notice"])
    return r


PACK_OK = lambda v="p1": reviewed(v, [rv("eu.from", "from", ["EU"], "allow"), rv("eu.to", "to", ["EU"], "allow"), rv("us.to", "to", ["US"], "refuse", note="not lawful to hold here"), rv("us.from", "from", ["US"], "allow")])


def test_node_country_and_the_check(eng):
    e = eng; h = seed(e, cyber_doc())
    assert e.node_country() == ""
    r = e.jurisdiction_check(h, "DE"); assert r["decision"] == "hold" and r["classes"] == ["exploit-code"] and r["unreviewed"] and any("location is unknown" in x["text"] for x in r["reasons"])
    e.config_set({"node.country": "us"}); assert e.node_country() == "US"
    r = e.jurisdiction_check(h, "DE"); assert r["from"] == "US" and r["to"] == "DE" and r["decision"] == "hold" and {x["rule"] for x in r["reasons"]} >= {"us.export.intrusion", "de.possess.tools"}
    e.config_set({"node.country": "ZZ"}); assert e.node_country() == ""                                  # garbage in the setting is not a country
    assert e.jurisdiction_check(seed(e, ORDINARY), "DE")["decision"] == "allow"                         # ordinary data: nothing applies


def test_a_reviewed_pack_makes_eu_free_and_the_us_refuse(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"})
    e.jurisdiction_import(PACK_OK())
    assert e.jurisdiction_check(h, "FR")["decision"] == "allow"
    r = e.jurisdiction_check(h, "US"); assert r["decision"] == "refuse" and r["can_grant"] is False
    assert e.jurisdiction_rules()["active"]["version"] == "p1" and e.jurisdiction_rules()["node_country"] == "DE"
    assert any(ev["kind"] == "JURISDICTION_PACK" for ev in e.events())


def test_the_grant_is_gated_by_the_decision_and_the_ack_is_recorded(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"}); e.jurisdiction_import(PACK_OK())
    # allowed corridor: no ack needed
    rid = e.request_access(h, "please", requester_country="fr")["request_id"]; out = e.grant_access(rid, "secret-1"); assert out["deliver_to"] == ORCID
    chain = open(e.roots.chain_path, encoding="utf-8").read(); assert "jurisdiction=allow:p1:DE->FR" in chain
    # refused corridor: no grant, no ack possible
    rid = e.request_access(h, "please", requester_country="US")["request_id"]
    with pytest.raises(PtError, match="refused"): e.grant_access(rid, "s")
    with pytest.raises(PtError, match="cannot be acknowledged"): e.jurisdiction_ack(rid, "I accept")
    assert e.db.query_one("SELECT state FROM requests WHERE id=?", (rid,))["state"] != "GRANTED"
    # a country with no rule: hold; the grant waits for a recorded decision
    rid = e.request_access(h, "please", requester_country="JP")["request_id"]
    with pytest.raises(PtError, match="jurisdiction review needed"): e.grant_access(rid, "s")
    a = e.jurisdiction_ack(rid, "reviewed with counsel"); assert a["acknowledged"] is True and a["decision"] == "hold" and a["to"] == "JP"
    assert e.grant_access(rid, "s2")["target"] == h
    chain = open(e.roots.chain_path, encoding="utf-8").read()
    assert "jurisdiction DE->JP hold pack=p1" in chain and "jurisdiction=hold+ack:p1:DE->JP" in chain                                  # the decision and the pack version are on the chain
    assert any(ev["kind"] == "JURISDICTION_ACK" for ev in e.events())


def test_the_ack_counts_only_for_that_request_that_decision_and_that_pack_version(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"}); e.jurisdiction_import(PACK_OK("p1"))
    r1 = e.request_access(h, "a", requester_country="JP")["request_id"]; r2 = e.request_access(h, "b", requester_country="JP")["request_id"]
    e.jurisdiction_ack(r1, "ok")
    with pytest.raises(PtError, match="jurisdiction review needed"): e.grant_access(r2, "s")                 # another request needs its own acknowledgement
    e.jurisdiction_import(PACK_OK("p2"))                                                                      # the rules changed: the old acknowledgement no longer stands
    with pytest.raises(PtError, match="jurisdiction review needed"): e.grant_access(r1, "s")
    e.jurisdiction_ack(r1, "ok again"); assert e.grant_access(r1, "s")["deliver_to"] == ORCID
    e.config_set({"node.country": "FR"})                                                                      # the seed moved: a different decision, needs its own look
    r3 = e.request_access(h, "c", requester_country="JP")["request_id"]
    with pytest.raises(PtError): e.grant_access(r3, "s")


def test_conditions_must_be_confirmed_in_the_note(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"})
    e.jurisdiction_import(reviewed("pc", [rv("eu.from", "from", ["EU"], "allow"), rv("ch.to", "to", ["CH"], "conditional", conditions=["file the notice with the regulator"])]))
    rid = e.request_access(h, "x", requester_country="CH")["request_id"]
    d = e.jurisdiction_check(h, "CH"); assert d["decision"] == "conditional" and d["conditions"] == ["file the notice with the regulator"]
    with pytest.raises(PtError, match="conditions must be confirmed"): e.jurisdiction_ack(rid, "fine")
    e.jurisdiction_ack(rid, "Conditions met: notice filed 2026-11-30"); assert e.grant_access(rid, "s")["target"] == h


def test_unknown_requester_country_holds_and_a_bad_one_is_refused_at_the_door(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"}); e.jurisdiction_import(PACK_OK())
    rid = e.request_access(h, "who knows")["request_id"]
    with pytest.raises(PtError, match="jurisdiction review needed"): e.grant_access(rid, "s")
    with pytest.raises(PtError): e.request_access(h, "x", requester_country="USA")
    with pytest.raises(PtError): e.request_access(h, "x", requester_country="ZZ")


def test_ordinary_seeds_grant_exactly_as_before(eng):
    e = eng; h = seed(e, ORDINARY)
    rid = e.request_access(h, "please")["request_id"]; assert e.grant_access(rid, "s")["target"] == h
    assert "jurisdiction=" not in open(e.roots.chain_path, encoding="utf-8").read()


def test_the_requests_list_shows_each_decision(eng):
    e = eng; h = seed(e, cyber_doc()); e.config_set({"node.country": "DE"}); e.jurisdiction_import(PACK_OK())
    e.request_access(h, "a", requester_country="FR"); e.request_access(h, "b", requester_country="US")
    got = {r["requester_country"]: r["jurisdiction"]["decision"] for r in e.requests("incoming")}
    assert got == {"FR": "allow", "US": "refuse"}


def test_a_bad_pack_changes_nothing_and_the_old_rules_stay(eng):
    e = eng; e.jurisdiction_import(PACK_OK("good"))
    with pytest.raises(PtError): e.jurisdiction_import({"format": 1, "version": "bad", "rules": [{"id": "x"}]})
    assert e.jurisdiction_rules()["active"]["version"] == "good"


def test_old_engine_directories_gain_the_column(tmp_path):
    import sqlite3
    base = str(tmp_path / "old"); e = Engine(base); e.close()
    con = sqlite3.connect(os.path.join(base, "ptorrent.db")); con.execute("ALTER TABLE requests DROP COLUMN requester_country"); con.commit(); con.close()
    e2 = Engine(base); assert "requester_country" in {r[1] for r in e2.db.query("PRAGMA table_info(requests)")}; e2.close()
