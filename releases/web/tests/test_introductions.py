"""Introductions (ptorrentd/introductions.py): consent, one per pair per seed, outbox first, sent only when SMTP is configured, the password never stored."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd.introductions import IntroError, Introductions, pair_id  # noqa: E402

A = {"name": "Ada", "orcid": "0000-0002-1825-0097", "verified": True, "institution": "Uni A", "emails": ["ada@a.org", "ada2@a.org"], "introduce": True}
B = {"name": "Bo", "orcid": "0000-0001-5109-3700", "verified": True, "institution": "Uni B", "emails": ["bo@b.org"]}
H = "ab" * 32
ENV = {"PTOL_MAIL_FROM": "ptorrent@host.example", "PTOL_SENDMAIL": "/bin/true"}      # /bin/true exists and is executable: the "sendmail" for readiness checks


class FakeRun:
    """Stands in for subprocess.run: records the command, answers like send_outbox.php."""
    calls, reply = [], '{"ok": true}'
    def __call__(self, cmd, **kw):
        FakeRun.calls.append((cmd, kw))
        class R: stdout = FakeRun.reply; stderr = ""
        return R()


@pytest.fixture(autouse=True)
def reset():
    FakeRun.calls, FakeRun.reply = [], '{"ok": true}'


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


def test_mailer_readiness_names_what_is_missing(tmp_path):
    st = Introductions(str(tmp_path), env={"PTOL_PHP": "/no/such/php"}).mail_status()
    assert st["ready"] is False and any("PHP is not installed" in p for p in st["problems"]) and any("PTOL_MAIL_FROM" in p for p in st["problems"])
    st = Introductions(str(tmp_path), env={"PTOL_MAIL_FROM": "a@b.example", "PTOL_SENDMAIL": "/no/such/sendmail"}).mail_status()
    assert any("sendmail is not installed" in p for p in st["problems"]) and st["from_set"] is True


@pytest.mark.skipif(not __import__("shutil").which("php"), reason="PHP not installed")
def test_send_runs_the_php_mailer_with_a_minimal_environment(tmp_path):
    i = Introductions(str(tmp_path), env={**ENV, "PTOL_SECRET": "must-not-leak"}, run=FakeRun())
    d = i.queue(A, B, "t", H)
    r = i.send(d["id"])
    cmd, kw = FakeRun.calls[-1]
    assert r["state"] == "sent" and r["via"] == "php mail() -> sendmail" and cmd[-2:] == [str(tmp_path / "outbox"), d["id"]] and cmd[-3].endswith("send_outbox.php")
    assert set(kw["env"]) == {"PATH", "PTOL_MAIL_FROM"} and "must-not-leak" not in repr(kw)
    with pytest.raises(IntroError):
        i.send(d["id"])                                                                                                      # not sent twice


def test_not_ready_stays_queued_and_failure_keeps_the_error(tmp_path):
    d = Introductions(str(tmp_path), env={"PTOL_MAIL_FROM": ""}, run=FakeRun()).queue(A, B, "t", H)
    with pytest.raises(IntroError, match="mailer is not ready"):
        Introductions(str(tmp_path), env={"PTOL_MAIL_FROM": ""}, run=FakeRun()).send(d["id"])
    if __import__("shutil").which("php"):
        FakeRun.reply = '{"ok": false, "error": "mail() was refused by sendmail"}'
        i = Introductions(str(tmp_path), env=ENV, run=FakeRun())
        with pytest.raises(IntroError, match="refused by sendmail"):
            i.send(d["id"])
        r = i.read(d["id"])
        assert r["state"] == "queued" and "refused" in r["last_error"]


@pytest.mark.skipif(not __import__("shutil").which("php"), reason="PHP not installed")
def test_the_real_php_script_with_a_stand_in_sendmail(tmp_path):
    """No MTA needed: php.ini's sendmail_path is pointed at a script that saves what mail() hands it. Checks the headers, quoting and header-injection refusal."""
    cap = tmp_path / "captured.eml"
    fake = tmp_path / "fakesendmail"
    fake.write_text(f"#!/bin/sh\ncat > {cap}\n"); fake.chmod(0o755)
    i = Introductions(str(tmp_path), env={"PTOL_MAIL_FROM": "ptorrent@host.example", "PTOL_SENDMAIL": str(fake)})
    d = i.queue(A, B, "t", H)
    r = i.send(d["id"])
    eml = cap.read_text()
    assert r["state"] == "sent" and 'From: "PTorrent: Ptolemy Seeder" <ptorrent@host.example>' in eml and "To: bo@b.org, ada@a.org" in eml and H in eml
    inj = i.queue({**A, "orcid": "0000-0003-1111-2222"}, {**B, "orcid": "0000-0004-1111-2223", "emails": ["bo@b.org"]}, "t2", H)
    doc = i.read(inj["id"]); doc["subject"] = "hello\r\nBcc: spy@evil.example"; i._write(doc)         # a corrupted outbox file must not become a header
    with pytest.raises(IntroError, match="line break"):
        i.send(inj["id"])
    assert i.read(inj["id"])["state"] == "queued"


def test_bad_ids_refused(tmp_path):
    for bad in ("../x", "intro-/../a", "x"):
        with pytest.raises(IntroError):
            Introductions(str(tmp_path)).read(bad)
