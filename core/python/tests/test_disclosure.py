"""Cybersecurity-track labels, the CVE check, the researcher match, the country list, and the seeding hold (wiki/Cybersecurity-Seeds.md).
No network: every lookup goes through an injected fake. Stdlib unittest, like test_smoke.py."""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ptorrent_core import Engine, countries, disclosure  # noqa: E402
from ptorrent_core import ptfile  # noqa: E402
from ptorrent_core.errors import PtErr, PtError  # noqa: E402

IID = "0000-0002-1825-0097"          # ORCID's documented example iD (a test value, not a real researcher)
SEC = {"track": "cybersecurity", "level": 0, "classification": "public", "labels": {"tlp": "CLEAR"},
       "disclosure": {"status": "in_progress", "cve_id": "CVE-2026-1234", "reported_on": "2026-11-20"},
       "jurisdiction": {"researcher_country": "US", "acknowledged": True}}


def doc(**sec_changes):
    sec = copy.deepcopy(SEC)
    for k, v in sec_changes.items():
        if v is None:
            sec.pop(k, None)
        else:
            sec[k] = v
    return {"ptorrent_version": "1.2", "type": "dataset", "name": "Disclosure test", "description": "d", "color": "red", "primary_tags": ["SEC"], "security": sec}


def refused(testcase, d, fragment):
    with testcase.assertRaises(PtError) as c:
        ptfile.parse(json.dumps(d))
    testcase.assertIn(fragment, str(c.exception))


class TestCyberLabels(unittest.TestCase):
    def test_a_complete_cybersecurity_file_is_accepted(self):
        pf = ptfile.parse(json.dumps(doc()))
        self.assertEqual(pf.security["disclosure"]["status"], "in_progress")

    def test_the_required_answers(self):
        refused(self, doc(labels={}), "explicit security.labels.tlp")
        refused(self, doc(disclosure=None), "security.disclosure.status")
        refused(self, doc(disclosure={}), "security.disclosure.status")
        refused(self, doc(jurisdiction=None), "jurisdiction")
        refused(self, doc(jurisdiction={"researcher_country": "US"}), "acknowledged: true")
        refused(self, doc(jurisdiction={"researcher_country": "US", "acknowledged": False}), "acknowledged: true")
        refused(self, doc(jurisdiction={"acknowledged": True}), "researcher_country")

    def test_bad_values(self):
        refused(self, doc(track="spy"), "security.track")
        for c in ("us", "XX", "USA", "", 5):
            refused(self, doc(jurisdiction={"researcher_country": c, "acknowledged": True}), "researcher_country")
        refused(self, doc(jurisdiction={"researcher_country": "US", "acknowledged": "yes"}), "acknowledged must be")
        refused(self, doc(disclosure={"status": "in_progress", "cve_id": "CVE-26-1"}), "cve_id")
        refused(self, doc(disclosure={"status": "in_progress", "reported_on": "last week"}), "reported_on")
        refused(self, doc(disclosure="in_progress"), "must be an object")

    def test_a_file_can_never_declare_itself_released(self):
        refused(self, doc(disclosure={"status": "released", "cve_id": "CVE-2026-1234"}), "decided by the seeding engine")
        refused(self, doc(disclosure={"status": "done"}), "status must be")

    def test_the_general_track_and_old_files_are_unaffected(self):
        ptfile.parse(json.dumps({"ptorrent_version": "1.2", "type": "dataset", "name": "n"}))
        ptfile.parse(json.dumps({"ptorrent_version": "1.0", "type": "dataset", "name": "n", "security": {"level": 1, "classification": "sensitive", "labels": {"tlp": "GREEN"}}}))
        ptfile.parse(json.dumps(doc(track="general", jurisdiction=None)))             # general track + a disclosure label is fine, jurisdiction optional
        ptfile.parse(json.dumps(doc(disclosure={"status": "not_applicable"})))


# ── the lookups, against recorded shapes of the real services (2026-11-29) ───────────────────────────────────────────────────────
def cve_body(cve="CVE-2026-1234", state="PUBLISHED", credits=(), refs=(), adp=None):
    cna = {"credits": [{"lang": "en", "value": c, "type": "finder"} for c in credits], "references": [{"url": u} for u in refs]}
    b = {"cveMetadata": {"cveId": cve, "state": state, "datePublished": "2026-11-28T00:00:00.000Z", "assignerShortName": "mitre"}, "containers": {"cna": cna}}
    if adp:
        b["containers"]["adp"] = [adp]
    return b


def orcid_body(dois=(), urls=(), via_summary_url=()):
    g = [{"external-ids": {"external-id": [{"external-id-type": "doi", "external-id-value": d}]}, "work-summary": []} for d in dois]
    g += [{"external-ids": {"external-id": [{"external-id-type": "uri", "external-id-value": u}]}, "work-summary": []} for u in urls]
    g += [{"external-ids": {"external-id": []}, "work-summary": [{"url": {"value": u}}]} for u in via_summary_url]
    return {"group": g}


class Fake:
    def __init__(self, cve=(200, None), orcid=(200, None)):
        self.cve, self.orcid, self.calls = cve, orcid, []

    def __call__(self, url, timeout=15.0):
        self.calls.append(url)
        if url.startswith(disclosure.CVE_API):
            return self.cve
        if url.startswith(disclosure.ORCID_API):
            return self.orcid
        raise AssertionError(f"unexpected host: {url}")


class TestLookup(unittest.TestCase):
    def test_published(self):
        f = Fake(cve=(200, cve_body(credits=["A. Finder"], refs=["https://example.org/a"], adp={"references": [{"url": "https://example.org/b"}], "credits": [{"lang": "en", "value": "B"}]})))
        r = disclosure.lookup("CVE-2026-1234", f)
        self.assertEqual((r["state"], r["assigner"]), ("PUBLISHED", "mitre"))
        self.assertEqual(r["credits"], ["A. Finder", "B"]); self.assertEqual(r["references"], ["https://example.org/a", "https://example.org/b"])
        self.assertEqual(f.calls, ["https://cveawg.mitre.org/api/cve/CVE-2026-1234"])

    def test_404_is_not_published_yet(self):
        self.assertEqual(disclosure.lookup("CVE-2026-1234", Fake(cve=(404, {"error": "CVE_RECORD_DNE"})))["state"], "NOT_PUBLISHED")

    def test_rejected_and_odd_answers(self):
        self.assertEqual(disclosure.lookup("CVE-2026-1234", Fake(cve=(200, cve_body(state="REJECTED"))))["state"], "REJECTED")
        for bad in ((500, None), (200, None), (200, []), (200, {"no": "meta"}), (200, cve_body(cve="CVE-2026-9999"))):
            with self.assertRaises(PtError, msg=str(bad)[:40]):
                disclosure.lookup("CVE-2026-1234", Fake(cve=bad))

    def test_the_id_is_validated_before_any_request(self):
        for bad in ("cve-2026-1234", "CVE-2026-12", "CVE-2026-1234/../../x", "CVE-2026-1234?x=1", "CVE-2026-1234 ", "", None, 5, "http://evil.example/CVE-2026-1234"):
            f = Fake()
            with self.assertRaises(PtError, msg=repr(bad)):
                disclosure.lookup(bad, f)
            self.assertEqual(f.calls, [], repr(bad))                 # nothing was ever requested

    def test_orcid_id_is_validated_before_any_request(self):
        for bad in ("0000-0002-1825-0098", "x", "0000-0002-1825-0097/../x", None, ""):
            f = Fake()
            with self.assertRaises(PtError, msg=repr(bad)):
                disclosure.orcid_works(bad, f)
            self.assertEqual(f.calls, [])


class TestMatch(unittest.TestCase):
    def rec(self, **kw):
        return disclosure.lookup("CVE-2026-1234", Fake(cve=(200, cve_body(**kw))))

    def test_orcid_match_by_doi_in_any_form(self):
        r = self.rec(refs=["https://doi.org/10.5281/ZENODO.123456", "https://example.org/x"])
        m = disclosure.match(r, "", IID, Fake(orcid=(200, orcid_body(dois=["10.5281/zenodo.123456"]))))
        self.assertEqual(m["match"], "orcid"); self.assertEqual(m["evidence"], ["10.5281/zenodo.123456"])
        m = disclosure.match(self.rec(refs=["http://dx.doi.org/10.5281/zenodo.123456"]), "", IID, Fake(orcid=(200, orcid_body(dois=["https://doi.org/10.5281/ZENODO.123456"]))))
        self.assertEqual(m["match"], "orcid")

    def test_orcid_match_by_url_ignores_scheme_www_fragment_trailing_slash(self):
        r = self.rec(refs=["http://www.arxiv.org/abs/2601.00001/#v2"])
        for works in (orcid_body(urls=["https://arxiv.org/abs/2601.00001"]), orcid_body(via_summary_url=["https://arxiv.org/abs/2601.00001/"])):
            self.assertEqual(disclosure.match(r, "", IID, Fake(orcid=(200, works)))["match"], "orcid")

    def test_no_orcid_match_when_the_papers_differ(self):
        m = disclosure.match(self.rec(refs=["https://doi.org/10.1/aaa"]), "", IID, Fake(orcid=(200, orcid_body(dois=["10.1/bbb"]))))
        self.assertEqual(m["match"], "none")

    def test_name_match_is_family_name_plus_given_name_or_initial(self):
        for credit in ("Cody Allison", "Allison, Cody", "C. Allison", "Cody M. Allison (independent)", "ALLISON cody"):
            self.assertEqual(disclosure.match(self.rec(credits=[credit]), "Cody Michael Allison")["match"], "name", credit)
        for credit in ("Allison Wonderland", "Cody Smith", "Codyallison", "Someone Else", "A"):
            self.assertEqual(disclosure.match(self.rec(credits=[credit]), "Cody Michael Allison")["match"], "none", credit)

    def test_single_word_names_and_empty_names_never_match(self):
        self.assertEqual(disclosure.match(self.rec(credits=["Madonna"]), "Madonna")["match"], "none")
        self.assertEqual(disclosure.match(self.rec(credits=["Cody Allison"]), "")["match"], "none")

    def test_accents_fold(self):
        self.assertEqual(disclosure.match(self.rec(credits=["José Müller"]), "Jose Muller")["match"], "name")

    def test_orcid_failure_falls_back_to_name_and_says_so(self):
        r = self.rec(credits=["Cody Allison"])
        m = disclosure.match(r, "Cody Allison", IID, Fake(orcid=(503, None)))
        self.assertEqual(m["match"], "name"); self.assertIn("ORCID works could not be read", m["note"])
        self.assertEqual(disclosure.match(r, "Cody Allison", "0000-0002-1825-0098", Fake())["match"], "name")      # a bad iD is not fatal either


class TestCheck(unittest.TestCase):
    def test_released_only_when_published_and_matched(self):
        f = Fake(cve=(200, cve_body(refs=["https://doi.org/10.1/aaa"])), orcid=(200, orcid_body(dois=["10.1/aaa"])))
        r = disclosure.check("CVE-2026-1234", "", IID, f, country="DE")
        self.assertTrue(r["released"]); self.assertEqual((r["match"], r["country"]), ("orcid", "DE")); self.assertIn("DE", r["official"])

    def test_the_hold_stays_with_a_reason(self):
        r = disclosure.check("CVE-2026-1234", "Cody Allison", IID, Fake(cve=(404, {"error": "CVE_RECORD_DNE"})))
        self.assertFalse(r["released"]); self.assertIn("No published record", r["reason"])
        r = disclosure.check("CVE-2026-1234", "Cody Allison", IID, Fake(cve=(200, cve_body(state="RESERVED"))))
        self.assertFalse(r["released"]); self.assertIn("RESERVED", r["reason"])                 # an unknown state is not a release
        r = disclosure.check("CVE-2026-1234", "Cody Allison", "", Fake(cve=(200, cve_body(credits=["Someone Else"]))))
        self.assertFalse(r["released"]); self.assertIn("nothing links it to you", r["reason"])


# ── the seeding engine holds and releases ────────────────────────────────────────────────────────────────────────────────────────
class TestSeedingHold(unittest.TestCase):
    def setUp(self):
        self.e = Engine(tempfile.mkdtemp(prefix="ptdisc-"))
        self.jid = self.e.add(doc())["job_id"]
        self.art = self.e.artifacts.acquire(b"dataset bytes", kind="dump", job_id=self.jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash

    def tearDown(self):
        self.e.close()

    def test_a_held_seed_cannot_be_seeded(self):
        with self.assertRaises(PtError) as c:
            self.e.seed(self.art)
        self.assertEqual(c.exception.code, PtErr.E_EMBARGO); self.assertIn("disclosure_check", str(c.exception))
        v = self.e.artifact(self.art)["disclosure"]
        self.assertEqual((v["status"], v["cve_id"], v["held"]), ("in_progress", "CVE-2026-1234", True))

    def test_the_check_releases_and_then_the_seed_is_allowed(self):
        self.e.identity.set_orcid(IID)
        self.e._fetch_json = Fake(cve=(200, cve_body(credits=["Cody Allison"])), orcid=(200, orcid_body()))
        res = self.e.disclosure_check(self.art, name="Cody Michael Allison")
        self.assertTrue(res["released"]); self.assertFalse(res["held"]); self.assertEqual(res["match"], "name")
        self.assertEqual(self.e.seed(self.art)["file_hash"], self.art)
        v = self.e.artifact(self.art)["disclosure"]
        self.assertFalse(v["held"]); self.assertEqual(v["match"], "name"); self.assertTrue(v["released_at"])

    def test_a_failed_check_keeps_the_hold(self):
        self.e._fetch_json = Fake(cve=(404, {"error": "CVE_RECORD_DNE"}))
        res = self.e.disclosure_check(self.art, name="Cody Allison")
        self.assertFalse(res["released"]); self.assertTrue(res["held"])
        with self.assertRaises(PtError):
            self.e.seed(self.art)

    def test_release_survives_a_restart_and_is_not_in_the_editable_config(self):
        self.e._fetch_json = Fake(cve=(200, cve_body(credits=["Cody Allison"])))
        self.e.disclosure_check(self.art, name="Cody Allison")
        self.assertNotIn("disclosure", json.dumps(self.e.db.config_all()))           # config_set could otherwise forge a release
        base = self.e.roots.base
        self.e.close()
        self.e = Engine(base)
        self.assertFalse(self.e.artifact(self.art)["disclosure"]["held"])

    def test_the_check_needs_a_cve_id_and_a_real_artifact(self):
        jid = self.e.add(doc(disclosure={"status": "in_progress"}))["job_id"]
        h = self.e.artifacts.acquire(b"other bytes", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        with self.assertRaises(PtError) as c:
            self.e.disclosure_check(h)
        self.assertEqual(c.exception.code, PtErr.E_INVAL)
        with self.assertRaises(PtError) as c:
            self.e.disclosure_check("0" * 64)
        self.assertEqual(c.exception.code, PtErr.E_NOTFOUND)

    def test_seeds_without_the_label_are_not_held(self):
        jid = self.e.add({"ptorrent_version": "1.2", "type": "dataset", "name": "plain"})["job_id"]
        h = self.e.artifacts.acquire(b"plain bytes", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.assertEqual(self.e.seed(h)["file_hash"], h)
        self.assertEqual(self.e.disclosure_check(h)["held"], False)

    def test_running_the_job_is_not_blocked_by_the_label(self):
        """The label holds SEEDING only; the researcher can still add and evaluate their own data."""
        j = self.e.job(self.jid)
        self.assertEqual(j["error"], "")                                           # the label raised no pre-flight failure
        self.assertNotEqual(j["status"].upper(), "BLOCKED")


class TestCountries(unittest.TestCase):
    def test_list_and_flags(self):
        self.assertEqual(len(countries.COUNTRIES), 249)
        self.assertEqual(countries.flag("US"), "\U0001F1FA\U0001F1F8"); self.assertEqual(countries.flag("DE"), "\U0001F1E9\U0001F1EA")
        self.assertEqual(countries.flag("us"), ""); self.assertEqual(countries.flag("XX"), ""); self.assertEqual(countries.flag(None), "")
        for code in countries.COUNTRIES:
            f = countries.flag(code)
            self.assertEqual(len(f), 2); self.assertTrue(all(0x1F1E6 <= ord(ch) <= 0x1F1FF for ch in f))
            self.assertEqual("".join(chr(ord(ch) - 0x1F1E6 + 65) for ch in f), code)      # the flag round-trips to the code

    def test_matches_iso_3166_when_pycountry_is_installed(self):
        try:
            import pycountry
        except ImportError:
            self.skipTest("pycountry not installed")
        self.assertEqual(set(countries.COUNTRIES), {c.alpha_2 for c in pycountry.countries})


if __name__ == "__main__":
    unittest.main()


class TestAttestedRelease(unittest.TestCase):
    """The request being followed is to wait for ASSIGNMENT, not publication (Cody 2026-11-29). Assignment is not public, so it can only be attested."""

    def setUp(self):
        self.e = Engine(tempfile.mkdtemp(prefix="ptatt-"))
        self.jid = self.e.add(doc(disclosure={"status": "in_progress"}))["job_id"]          # no CVE id yet: it is assigned later
        self.art = self.e.artifacts.acquire(b"attested bytes", kind="dump", job_id=self.jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.net = Fake()
        self.e._fetch_json = self.net

    def tearDown(self):
        self.e.close()

    def test_attesting_the_assigned_id_releases_the_seed_without_any_network(self):
        with self.assertRaises(PtError):
            self.e.seed(self.art)
        r = self.e.disclosure_attest(self.art, "CVE-2026-4321")
        self.assertTrue(r["released"]); self.assertFalse(r["held"]); self.assertEqual(r["match"], "attested"); self.assertIn("Not verified", r["reason"])
        self.assertEqual(self.net.calls, [])                                                # nothing was looked up: an assigned ID has no public record
        self.assertEqual(self.e.seed(self.art)["file_hash"], self.art)
        v = self.e.artifact(self.art)["disclosure"]
        self.assertEqual((v["held"], v["match"]), (False, "attested"))

    def test_bad_ids_and_a_mismatch_with_the_file_are_refused(self):
        for bad in ("CVE-26-1", "cve-2026-4321", "CVE-2026-4321/../x", "", None):
            with self.assertRaises(PtError, msg=repr(bad)):
                self.e.disclosure_attest(self.art, bad)
        jid = self.e.add(doc(disclosure={"status": "in_progress", "cve_id": "CVE-2026-1111"}))["job_id"]
        h = self.e.artifacts.acquire(b"other", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        with self.assertRaises(PtError) as c:
            self.e.disclosure_attest(h, "CVE-2026-2222")
        self.assertIn("CVE-2026-1111", str(c.exception))
        self.assertTrue(self.e.artifact(h)["disclosure"]["held"])                            # still held after a refused attestation
        self.assertTrue(self.e.disclosure_attest(h, "CVE-2026-1111")["released"])

    def test_it_needs_a_declared_disclosure_and_a_real_artifact(self):
        jid = self.e.add({"ptorrent_version": "1.2", "type": "dataset", "name": "plain"})["job_id"]
        h = self.e.artifacts.acquire(b"plain", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.assertFalse(self.e.disclosure_attest(h, "CVE-2026-4321")["released"])
        with self.assertRaises(PtError) as c:
            self.e.disclosure_attest("0" * 64, "CVE-2026-4321")
        self.assertEqual(c.exception.code, PtErr.E_NOTFOUND)

    def test_a_verified_check_upgrades_an_attestation_and_an_attestation_never_downgrades_a_verified_release(self):
        self.e.disclosure_attest(self.art, "CVE-2026-1234")
        self.assertEqual(self.e.artifact(self.art)["disclosure"]["match"], "attested")
        self.e._fetch_json = Fake(cve=(200, cve_body(credits=["Cody Allison"])))
        # the file records no id, so the verified check needs one: give the job's file the id by re-adding with it
        jid = self.e.add(doc(disclosure={"status": "in_progress", "cve_id": "CVE-2026-1234"}))["job_id"]
        h = self.e.artifacts.acquire(b"verified bytes", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.e.disclosure_attest(h, "CVE-2026-1234")
        self.assertEqual(self.e.artifact(h)["disclosure"]["match"], "attested")
        self.assertTrue(self.e.disclosure_check(h, name="Cody Michael Allison")["released"])
        self.assertEqual(self.e.artifact(h)["disclosure"]["match"], "name")                  # upgraded to verified
        again = self.e.disclosure_attest(h, "CVE-2026-1234")
        self.assertEqual(again["match"], "name"); self.assertIn("Already released", again["reason"])
        self.assertEqual(self.e.artifact(h)["disclosure"]["match"], "name")                  # not downgraded

    def test_a_failed_verified_check_leaves_an_attested_release_in_place(self):
        jid = self.e.add(doc(disclosure={"status": "in_progress", "cve_id": "CVE-2026-1234"}))["job_id"]
        h = self.e.artifacts.acquire(b"keep", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.e.disclosure_attest(h, "CVE-2026-1234")
        self.e._fetch_json = Fake(cve=(404, {"error": "CVE_RECORD_DNE"}))                      # not published yet: the usual case right after assignment
        r = self.e.disclosure_check(h, name="Cody Allison")
        self.assertFalse(r["released"]); self.assertFalse(r["held"])                           # not verified, but the attested release stands
        self.assertEqual(self.e.seed(h)["file_hash"], h)

    def test_a_file_without_an_id_can_still_be_verified_later_with_the_attested_id(self):
        with self.assertRaises(PtError) as c:
            self.e.disclosure_check(self.art, name="Cody Allison")                          # no id anywhere yet
        self.assertEqual(c.exception.code, PtErr.E_INVAL)
        self.e.disclosure_attest(self.art, "CVE-2026-4321")
        self.e._fetch_json = Fake(cve=(200, cve_body(cve="CVE-2026-4321", credits=["Cody Allison"])))
        r = self.e.disclosure_check(self.art, name="Cody Michael Allison")
        self.assertTrue(r["released"]); self.assertEqual(self.e.artifact(self.art)["disclosure"]["match"], "name")
        self.assertEqual(self.e._fetch_json.calls, ["https://cveawg.mitre.org/api/cve/CVE-2026-4321"])

    def test_a_rejected_or_refused_request_releases_too(self):
        r = self.e.disclosure_attest(self.art, outcome="rejected", note="request 2052943\nrefused by the CNA")          # no CVE id exists: none was assigned
        self.assertTrue(r["released"]); self.assertEqual((r["match"], r["outcome"]), ("attested", "rejected")); self.assertIn("nothing is pending", r["reason"])
        self.assertNotIn("\n", r["reference"]); self.assertEqual(self.net.calls, [])
        v = self.e.artifact(self.art)["disclosure"]
        self.assertEqual((v["held"], v["outcome"]), (False, "rejected"))
        self.assertEqual(self.e.seed(self.art)["file_hash"], self.art)

    def test_a_rejection_attestation_may_carry_an_id_but_it_must_still_be_valid_and_match(self):
        with self.assertRaises(PtError):
            self.e.disclosure_attest(self.art, "CVE-26-1", outcome="rejected")
        jid = self.e.add(doc(disclosure={"status": "in_progress", "cve_id": "CVE-2026-1111"}))["job_id"]
        h = self.e.artifacts.acquire(b"rej", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        with self.assertRaises(PtError):
            self.e.disclosure_attest(h, "CVE-2026-2222", outcome="rejected")
        self.assertTrue(self.e.disclosure_attest(h, outcome="rejected")["released"])             # the id is optional for a rejection, even when the file records one

    def test_only_assigned_and_rejected_are_outcomes_and_assigned_needs_an_id(self):
        for kw in ({"outcome": "maybe"}, {"outcome": "assigned"}, {"outcome": ""}):
            with self.assertRaises(PtError, msg=str(kw)):
                self.e.disclosure_attest(self.art, **kw)
        self.assertTrue(self.e.artifact(self.art)["disclosure"]["held"])

    def test_a_published_record_that_is_rejected_releases_by_the_public_record(self):
        jid = self.e.add(doc(disclosure={"status": "in_progress", "cve_id": "CVE-2026-1234"}))["job_id"]
        h = self.e.artifacts.acquire(b"pubrej", kind="dump", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}).file_hash
        self.e._fetch_json = Fake(cve=(200, cve_body(state="REJECTED")))
        r = self.e.disclosure_check(h)
        self.assertTrue(r["released"]); self.assertEqual((r["match"], r["outcome"]), ("rejected", "rejected"))
        self.assertEqual(self.e.seed(h)["file_hash"], h)
        again = self.e.disclosure_attest(h, outcome="rejected")                                  # verified already: not replaced by an attestation
        self.assertEqual(again["match"], "rejected"); self.assertIn("Already released", again["reason"])

    def test_attestation_survives_a_restart(self):
        self.e.disclosure_attest(self.art, "CVE-2026-4321")
        base = self.e.roots.base
        self.e.close(); self.e = Engine(base)
        self.assertFalse(self.e.artifact(self.art)["disclosure"]["held"])
