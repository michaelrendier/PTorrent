"""Introductions (ptorrentd/introductions.py): consent, one per pair per seed, outbox first, sent only when SMTP is configured, the password never stored."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd.introductions import IntroError, Introductions, pair_id  # noqa: E402

A = {"name": "Ada", "orcid": "0000-0002-1825-0097", "verified": True, "institution": "Uni A", "emails": ["ada@a.org", "ada2@a.org"], "introduce": True}
B = {"name": "Bo", "orcid": "0000-0001-5109-3700", "verified": True, "institution": "Uni B", "emails": ["bo@b.org"]}
H = "ab" * 32
ENV = {"PTOL_SMTP_HOST": "smtp.x", "PTOL_SMTP_USER": "u", "PTOL_SMTP_FROM": "ptorrent@x", "PTOL_SMTP_PASS": "hunter2-secret"}


class FakeSMTP:
    sent, fail = [], False
    def __init__(self, host, port, timeout=0): self.host = host
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self): pass
    def login(self, u, p): pass
    def send_message(self, m):
        if FakeSMTP.fail: raise OSError("down")
        FakeSMTP.sent.append(m)


@pytest.fixture(autouse=True)
def reset():
    FakeSMTP.sent, FakeSMTP.fail = [], False


def test_queue_addresses_both_first_emails_only(tmp_path):
    i = Introductions(str(tmp_path), env={})
    d = i.queue(A, B, "tiny.bin", H)
    assert d["state"] == "queued" and d["to"] == ["bo@b.org", "ada@a.org"] and "ada2@a.org" not in d["body"] and H in d["body"] and "switch off" in d["body"]


@pytest.mark.parametrize("who,change,why", [("a", {"verified": False}, "verified ORCID"), ("b", {"introduce": False}, "switched introductions off"), ("a", {"emails": []}, "no email")])
def test_no_consent_no_introduction_and_it_is_recorded(tmp_path, who, change, why):
    a, b = ({**A, **change}, B) if who == "a" else (A, {**B, **change})
    d = Introductions(str(tmp_path), env={}).queue(a, b, "t", H)
    assert d["state"] == "skipped" and why in d["reason"] and "to" not in d


def test_self_and_repeat(tmp_path):
    i = Introductions(str(tmp_path), env={})
    assert i.queue(A, {**A}, "t", H)["state"] == "skipped"
    first = i.queue(A, B, "t", H)
    assert i.queue(B, A, "t", H) == first and pair_id(A["orcid"], B["orcid"], H) == pair_id(B["orcid"], A["orcid"], H)     # same pair, either direction: one record
    assert len(i.listing()["introductions"]) == 2                                                                           # the skipped self one + the real one; none overwritten


def test_send_needs_smtp_then_marks_sent_and_keeps_the_record(tmp_path):
    d = Introductions(str(tmp_path), env={}).queue(A, B, "t", H)
    with pytest.raises(IntroError, match="SMTP is not configured"):
        Introductions(str(tmp_path), env={}).send(d["id"])
    i = Introductions(str(tmp_path), env=ENV, smtp_factory=FakeSMTP)
    r = i.send(d["id"])
    assert r["state"] == "sent" and len(FakeSMTP.sent) == 1 and FakeSMTP.sent[0]["To"] == "bo@b.org, ada@a.org"
    assert "hunter2-secret" not in open(i._path(d["id"])).read()
    with pytest.raises(IntroError):
        i.send(d["id"])                                                                                                      # not sent twice


def test_failed_send_stays_queued_with_the_error(tmp_path):
    i = Introductions(str(tmp_path), env=ENV, smtp_factory=FakeSMTP); d = i.queue(A, B, "t", H)
    FakeSMTP.fail = True
    with pytest.raises(IntroError):
        i.send(d["id"])
    r = i.read(d["id"])
    assert r["state"] == "queued" and "OSError" in r["last_error"]


def test_bad_ids_refused(tmp_path):
    for bad in ("../x", "intro-/../a", "x"):
        with pytest.raises(IntroError):
            Introductions(str(tmp_path)).read(bad)
