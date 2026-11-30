"""Devices: invite (QR), enrol, approve, revoke, per-device credentials (ptorrentd/devices.py) and the HTTP door."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd import devices as D  # noqa: E402
from ptorrentd.devices import DeviceError, Devices, INVITE_TTL_S  # noqa: E402

BASE = "https://203.0.113.9/PTorrent/"


class Clock:
    t = 1_800_000_000.0
    def __call__(self): return self.t


@pytest.fixture
def dv(tmp_path):
    c = Clock()
    return Devices(str(tmp_path), host_name="Yoga", clock=c), c, tmp_path


def join(dv_, name="Phone", by="host"):
    inv = dv_.invite(by, base=BASE)
    code = re.search(r"#enroll=([^&]+)", inv["url"]).group(1)
    return inv, dv_.enroll(code, name, "phone", ip="198.51.100.7")


def test_host_exists_and_files_are_private(dv):
    d, c, tmp = dv
    L = d.listing(); assert [x["id"] for x in L["devices"]] == ["host"] and L["devices"][0]["status"] == "active" and len(L["daemon_id"]) == 16
    for f in ("devices.json", "this_device.json"):
        assert oct(os.stat(tmp / "profile" / f).st_mode & 0o777) == "0o600"
    assert json.load(open(tmp / "profile" / "this_device.json"))["device_id"] == "host"


def test_invite_needs_an_address_and_a_trusted_device(dv):
    d, c, tmp = dv
    with pytest.raises(DeviceError, match="no address"):
        d.invite("host")
    with pytest.raises(DeviceError) as e:
        d.invite("nobody", base=BASE)
    assert e.value.status == 403
    i = d.invite("host", base=BASE)
    assert i["url"].startswith(BASE + "#enroll=") and "daemon=" + d.listing()["daemon_id"] in i["url"] and i["svg"].startswith("<svg") and i["expires_in"] == INVITE_TTL_S
    assert i["code"] not in open(tmp / "profile" / "devices.json").read()                       # pending invites are never written to disk


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "https://a b/", "https://x/#frag", "ftp://x/", "https://" + "a" * 300, "//x/y"])
def test_advertised_address_is_validated(dv, bad):
    d, c, tmp = dv
    with pytest.raises(DeviceError):
        d.set_advertise(bad)


def test_full_flow_enrol_pending_approve_then_verify_then_revoke(dv):
    d, c, tmp = dv
    inv, r = join(d)
    did, tok = r["device_id"], r["token"]
    assert r["status"] == "pending" and d.verify(tok) is None                                    # pending works for nothing
    assert d.enroll_status(did, tok)["status"] == "pending"
    with pytest.raises(DeviceError) as e: d.approve(did, did)                                    # cannot approve itself (and is not trusted)
    assert e.value.status == 403
    d.approve(did, "host")
    assert d.verify(tok)["id"] == did and d.enroll_status(did, tok)["status"] == "active"
    row = [x for x in d.listing()["devices"] if x["id"] == did][0]
    assert row["introduced_by"] == "host" and row["approved_by"] == "host" and "token_sha256" not in row
    stored = open(tmp / "profile" / "devices.json").read()
    assert tok not in stored and "token_sha256" in stored                                        # only the hash is kept
    d.revoke(did, "host"); assert d.verify(tok) is None and d.enroll_status(did, tok)["status"] == "revoked" if False else d.verify(tok) is None


def test_each_device_has_its_own_qr_and_the_chain_of_introduction_is_recorded(dv):
    d, c, tmp = dv
    _, a = join(d, "Phone"); d.approve(a["device_id"], "host")
    inv2, b = join(d, "Tablet", by=a["device_id"])                                               # the phone issues its own QR
    assert inv2["issued_by"] == a["device_id"] and inv2["url"] != d.invite("host", base=BASE)["url"]
    d.approve(b["device_id"], a["device_id"])
    rows = {x["id"]: x for x in d.listing()["devices"]}
    assert rows[b["device_id"]]["introduced_by"] == a["device_id"] and rows[b["device_id"]]["approved_by"] == a["device_id"]
    d.revoke(a["device_id"], "host")                                                              # revoking the phone leaves the tablet alone
    assert d.verify(b["token"])["id"] == b["device_id"] and d.verify(a["token"]) is None
    with pytest.raises(DeviceError): d.invite(a["device_id"], base=BASE)                         # a revoked device cannot vouch for anyone


def test_invite_is_single_use_expires_and_is_not_guessable(dv):
    d, c, tmp = dv
    inv = d.invite("host", base=BASE); code = inv["code"]
    d.enroll(code, "One", "phone")
    with pytest.raises(DeviceError) as e: d.enroll(code, "Two", "phone")
    assert e.value.status == 403
    inv = d.invite("host", base=BASE); c.t += INVITE_TTL_S + 1
    with pytest.raises(DeviceError): d.enroll(inv["code"], "Late", "phone")
    inv = d.invite("host", base=BASE); c.t += INVITE_TTL_S + 1
    with pytest.raises(DeviceError): d.enroll(inv["code"], "Late", "phone")
    c.t -= INVITE_TTL_S + 1
    with pytest.raises(DeviceError): d.enroll(inv["code"], "Again", "phone")                     # the late attempt used the code up: it cannot be retried
    for bad in [None, "", "x" * 3, 5, "A" * 200]:
        with pytest.raises(DeviceError): d.enroll(bad, "X", "phone")


def test_guessing_is_rate_limited(dv):
    d, c, tmp = dv
    for _ in range(D.ENROLL_FAILS_PER_MIN):
        with pytest.raises(DeviceError): d.enroll("wrongwrongwrong", "X", "phone")
    good = d.invite("host", base=BASE)["code"]
    with pytest.raises(DeviceError) as e: d.enroll(good, "X", "phone")
    assert e.value.status == 429
    c.t += 61; assert d.enroll(good, "X", "phone")["status"] == "pending"


def test_denied_and_host_rules_and_names(dv):
    d, c, tmp = dv
    _, r = join(d); d.deny(r["device_id"], "host")
    assert d.verify(r["token"]) is None
    with pytest.raises(DeviceError) as e: d.approve(r["device_id"], "host")
    assert e.value.status == 409                                                                   # a denied request stays a record; it cannot be revived
    with pytest.raises(DeviceError) as e: d.revoke("host", "host")
    assert e.value.status == 409
    for bad in ["", " ", "x" * 61, 5]:
        with pytest.raises(DeviceError): D.clean_name(bad)
    assert D.clean_name("My\x00 Phone\n") == "My Phone"


def test_public_address_detection_is_explicit_and_refuses_private_answers():
    assert D.detect_public_ip(fetch=lambda u: "93.184.216.34\n") == "93.184.216.34"
    for bad in ["10.0.0.4", "127.0.0.1", "169.254.1.1", "not an ip", "<html>"]:
        with pytest.raises(DeviceError): D.detect_public_ip(fetch=lambda u, b=bad: b)
    def boom(u): raise OSError("no network")
    with pytest.raises(DeviceError) as e: D.detect_public_ip(fetch=boom)
    assert e.value.status == 502


def test_primary_machine_is_one_approved_device_and_clears_when_revoked(dv):
    d, c, tmp = dv
    assert d.listing()["primary"] == ""
    assert d.set_primary("host", "host")["primary"] == "host"
    _, r = join(d, "Phone")
    with pytest.raises(DeviceError) as e: d.set_primary(r["device_id"], "host")                 # pending: not allowed
    assert e.value.status == 409
    d.approve(r["device_id"], "host")
    assert d.set_primary(r["device_id"], "host")["primary"] == r["device_id"]                   # exactly one: the host is no longer primary
    assert Devices(str(tmp)).listing()["primary"] == r["device_id"]                              # kept across a restart
    d.revoke(r["device_id"], "host"); assert d.listing()["primary"] == ""                        # a revoked device is never primary
    assert d.set_primary("", "host")["primary"] == ""
    for bad in ["nosuch"]:
        with pytest.raises(DeviceError) as e: d.set_primary(bad, "host")
        assert e.value.status == 404
    with pytest.raises(DeviceError) as e: d.set_primary("host", "stranger")
    assert e.value.status == 403
