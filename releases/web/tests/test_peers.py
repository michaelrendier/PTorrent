"""Friends, presence, verified email and encrypted chat between two daemons (ptorrentd/peers.py, presence.py, emailverify.py, netaddr.py, settings.py).
Two Peers objects stand for two researchers' daemons; a fake network hands each POST to the daemon whose address it names."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd.emailverify import EmailVerify, EmailVerifyError  # noqa: E402
from ptorrentd.introductions import Introductions  # noqa: E402
from ptorrentd.netaddr import AddressError, normalize_address  # noqa: E402
from ptorrentd.peers import PeerError, Peers, safety_code  # noqa: E402
from ptorrentd.presence import Presence  # noqa: E402
from ptorrentd.profile import Profile  # noqa: E402
from ptorrentd.settings import Settings, SettingsError  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class Net:
    """The fake network: address -> Peers. A daemon that is switched off raises OSError, like an unreachable one."""
    def __init__(self):
        self.nodes, self.down, self.log = {}, set(), []

    def transport(self, url, headers, body, timeout):
        base, _, name = url.rpartition("/peer/")
        if base in self.down or base not in self.nodes:
            raise OSError("unreachable")
        self.log.append((base, name, body))
        st, out = self.nodes[base].serve(name, headers, body)
        return st, json.dumps(out).encode()


def make(tmp, net, clock, who, email, address):
    eng = str(tmp / who)
    prof = Profile(eng)
    prof.save({"name": who.title(), "emails": [email], "school_emails": [f"{who}@uni.example.edu"], "phones": ["+1 555 0100"], "bio": f"{who} bio", "institution": "Uni"})
    st = Settings(eng)
    st.patch({"my_address": address})
    pres = Presence(st, clock)
    p = Peers(eng, prof, pres, st, transport=net.transport, clock=clock)
    net.nodes[address] = p
    return p


@pytest.fixture
def duo(tmp_path):
    net, clock = Net(), Clock()
    a = make(tmp_path, net, clock, "alice", "alice@lab.example.org", "http://100.64.0.1:8801")
    b = make(tmp_path, net, clock, "bob", "bob@lab.example.org", "https://bob.example.ts.net")
    return net, clock, a, b


def befriend(a, b):
    assert a.add("bob@lab.example.org", address="https://bob.example.ts.net")["delivered"]
    fid_a = Peers.fid_for("alice@lab.example.org")
    b.approve(fid_a)
    return Peers.fid_for("bob@lab.example.org"), fid_a


# ── addresses and settings ──
def test_addresses():
    assert normalize_address("100.64.0.5:8801") == "http://100.64.0.5:8801"
    assert normalize_address("100.64.0.5") == "http://100.64.0.5:8801"
    assert normalize_address("https://m.ts.net/") == "https://m.ts.net"
    assert normalize_address("http://[fd7a::1]:9000") == "http://[fd7a::1]:9000"
    for bad in ("", "ftp://x", "http://u:p@h", "http://h?q=1", "http://h#f", "a b", "http://h:99999"):
        with pytest.raises(AddressError):
            normalize_address(bad)


def test_new_settings_validated_and_old_default_file_upgraded(tmp_path):
    st = Settings(str(tmp_path))
    assert st.get()["presence_offline_after_s"] == 300 and st.get()["presence_passive_after_s"] == 300 and st.get()["my_address"] == ""
    assert st.patch({"presence_offline_after_s": 600})["presence_offline_after_s"] == 600
    for k, v in (("presence_offline_after_s", 10), ("presence_passive_after_s", "5"), ("presence_passive_after_s", True), ("my_address", "ftp://x")):
        with pytest.raises(SettingsError):
            st.patch({k: v})
    old = tmp_path / "ptorrent.settings.default"
    old.write_text(json.dumps({"version": 1, "theme": "red-blue"}))                                          # a default copy from before presence existed
    assert Settings(str(tmp_path)).defaults()["presence_offline_after_s"] == 300 and not [f for f in os.listdir(tmp_path) if ".bad-" in f]


# ── presence ──
def test_presence_rules_and_click_cycle(tmp_path):
    clock = Clock()
    p = Presence(Settings(str(tmp_path)), clock)
    assert p.status()["state"] == "offline"                                                                  # no heartbeat yet: the app is not open
    assert p.heartbeat(True, 5)["state"] == "online"
    assert p.heartbeat(False, 5)["state"] == "passive"                                                       # open, another window has focus
    assert p.heartbeat(True, 301)["state"] == "passive"                                                      # focused but untouched for over 5 minutes
    p.heartbeat(True, 0); clock.t += 299
    assert p.status()["state"] == "online"
    clock.t += 2
    assert p.status()["state"] == "offline" and p.status()["last_beat_s"] == 301                             # 5 minutes without a heartbeat: not in the app
    p.settings.patch({"presence_offline_after_s": 3600}); clock.t += 100
    assert p.status()["state"] == "online"                                                                   # the setting decides how long
    seen = [p.cycle() for _ in range(4)]
    assert [(s["state"], s["mode"]) for s in seen] == [("offline", "manual"), ("passive", "manual"), ("online", "manual"), ("online", "auto")]
    assert p.cycle()["state"] == "offline" and p.cycle()["color"] == "yellow"                                # red → yellow → green → automatic → red …
    with pytest.raises(Exception):
        p.heartbeat("yes", 0)


# ── verified email ──
class FakeIntros(Introductions):
    def __init__(self, d, ready=True):
        super().__init__(str(d))
        self.ready, self.sent = ready, []

    def mail_status(self):
        return {"ready": self.ready, "problems": [] if self.ready else ["PHP is not installed"], "php": "", "sendmail": "", "from_set": True}

    def send(self, iid, sent_by=""):
        doc = self.read(iid); doc["state"] = "sent"; self._write(doc); self.sent.append(doc); return doc


def test_email_link_is_one_time_and_marks_verified(tmp_path):
    clock = Clock()
    prof = Profile(str(tmp_path)); prof.save({"emails": ["Me@Lab.Example.org"], "orcid": "0000-0002-1825-0097"})
    class O:
        def identity(self, o): return {"state": "VERIFIED", "orcid": "0000-0002-1825-0097"}
    intros = FakeIntros(tmp_path / "outbox")
    ev = EmailVerify(str(tmp_path), prof, intros, O(), fetch_orcid_emails=lambda o: ["me@lab.example.org"], clock=clock)
    with pytest.raises(EmailVerifyError, match="not in your profile"):
        ev.start("other@x.org", "http://127.0.0.1:8801")
    r = ev.start("me@lab.example.org", "http://127.0.0.1:8801/")
    assert r["state"] == "sent" and "token" not in json.dumps(r)                                             # the page never gets the link
    body = intros.sent[0]["body"]
    token = body.split("token=")[1].split()[0]
    assert intros.sent[0]["to"] == ["me@lab.example.org"] and intros.sent[0]["no_reply_to"] and "http://127.0.0.1:8801/api/email_confirm?token=" in body
    assert token not in open(ev.path).read()                                                                 # only its hash is stored
    assert ev.status()["emails"][0]["verified"] is False
    assert ev.confirm(token) == "me@lab.example.org"
    row = ev.status()["emails"][0]
    assert row["verified"] and row["orcid_listed"] is True                                                   # blue check, and the second mark from the ORCID record
    with pytest.raises(EmailVerifyError) as e:
        ev.confirm(token)
    assert e.value.status == 410                                                                             # once only
    ev.start("me@lab.example.org", "http://x:1"); t2 = intros.sent[1]["body"].split("token=")[1].split()[0]
    clock.t += 24 * 3600 + 1
    with pytest.raises(EmailVerifyError, match="expired"):
        ev.confirm(t2)                                                                                       # and after 24 hours
    for bad in ("", "short", None, "x" * 200):
        with pytest.raises(EmailVerifyError):
            ev.confirm(bad)


def test_email_not_on_orcid_record_and_mail_not_ready(tmp_path):
    prof = Profile(str(tmp_path)); prof.save({"emails": ["me@lab.example.org"]})
    class O:
        def identity(self, o): return {"state": "NONE"}
    intros = FakeIntros(tmp_path / "outbox", ready=False)
    ev = EmailVerify(str(tmp_path), prof, intros, O(), fetch_orcid_emails=lambda o: [])
    r = ev.start("me@lab.example.org", "http://x:1")
    assert r["state"] == "queued" and r["problems"] == ["PHP is not installed"]                              # stays queued, says why
    t = json.loads(open(os.path.join(intros.dir, r["id"] + ".json")).read())["body"].split("token=")[1].split()[0]
    ev.confirm(t)
    assert ev.status()["emails"][0]["orcid_listed"] is None                                                  # not signed in with ORCID: cannot be cross-checked
    with pytest.raises(EmailVerifyError, match="sign in with ORCID"):
        ev.recheck()


# ── friends ──
def test_request_approve_pins_keys_and_both_sides_see_the_same_safety_code(duo):
    net, clock, a, b = duo
    r = a.add("bob@lab.example.org", orcid="0000-0002-1825-0097", name="Bob", address="https://bob.example.ts.net")
    assert r["delivered"] and r["friend"]["state"] == "outgoing"
    inc = [f for f in b.listing()["friends"]][0]
    assert inc["state"] == "incoming" and inc["email"] == "alice@lab.example.org" and inc["address"] == "http://100.64.0.1:8801" and "safety_code" not in inc
    out = b.approve(inc["id"])
    assert out["state"] == "friends" and not out["accept_pending"]
    fa = a.listing()["friends"][0]
    assert fa["state"] == "friends" and fa["safety_code"] == out["safety_code"] and len(fa["safety_code"].split()) == 5
    assert fa["share"] is False and out["share"] is False                                                    # sharing is off until ticked
    with pytest.raises(PeerError, match="already friends"):
        a.add("bob@lab.example.org", address="https://bob.example.ts.net")


def test_decline_is_final_and_silent(duo):
    net, clock, a, b = duo
    a.add("bob@lab.example.org", address="https://bob.example.ts.net")
    b.decline(Peers.fid_for("alice@lab.example.org"))
    assert a.listing()["friends"][0]["state"] == "declined"
    r = a.add("bob@lab.example.org", address="https://bob.example.ts.net")                                  # asks again: accepted by the network, never shown to Bob
    assert r["delivered"] and [f["state"] for f in b.listing()["friends"]] == ["declined"]


def test_request_needs_my_address_and_a_valid_target(duo, tmp_path):
    net, clock, a, b = duo
    with pytest.raises(PeerError, match="own address"):
        a.add("alice@lab.example.org", address="https://bob.example.ts.net")
    with pytest.raises(PeerError, match="ORCID"):
        a.add("bob@lab.example.org", orcid="0000-0002-1825-0098", address="https://bob.example.ts.net")
    a.settings.patch({"my_address": ""})
    with pytest.raises(PeerError, match="My address"):
        a.add("bob@lab.example.org", address="https://bob.example.ts.net")
    a.settings.patch({"my_address": "http://100.64.0.1:8801"}); net.down.add("https://bob.example.ts.net")
    r = a.add("bob@lab.example.org", address="https://bob.example.ts.net")
    assert not r["delivered"] and "could not reach" in r["error"] and r["friend"]["state"] == "outgoing"      # kept, with the reason
    net.down.clear()
    assert a.resend(Peers.fid_for("bob@lab.example.org"))["delivered"]


def test_a_request_with_a_bad_signature_or_a_guessed_id_is_refused(duo):
    net, clock, a, b = duo
    a.add("bob@lab.example.org", address="https://bob.example.ts.net")
    body = json.loads([x for x in net.log if x[1] == "request"][0][2])
    body["email"] = "mallory@evil.example"                                                                   # altered after signing
    st, _ = b.serve("request", {}, json.dumps(body).encode())
    assert st == 401
    st, _ = b.serve("accept", {}, json.dumps({"rid": "A" * 24, "declined": True}).encode())                  # guessing a request id
    assert st == 404
    st, _ = a.serve("accept", {}, json.dumps({"rid": "x" * 24, "sign_pub": "A" * 43, "dh_pub": "A" * 43, "sig": "zz"}).encode())
    assert st == 404


def test_signed_calls_need_a_known_key_fresh_time_and_a_new_nonce(duo):
    net, clock, a, b = duo
    befriend(a, b)
    st, out = net.transport("https://bob.example.ts.net/peer/presence", {}, b"{}", 5); assert st == 401       # unsigned
    a._post("https://bob.example.ts.net", "presence", {})                                                    # signed: fine
    sent = {}
    orig = net.transport
    def spy(url, headers, body, timeout):
        sent.update(url=url, headers=dict(headers), body=body); return orig(url, headers, body, timeout)
    a.transport = spy
    a._post("https://bob.example.ts.net", "presence", {})
    st, _ = orig(sent["url"], sent["headers"], sent["body"], 5)
    assert st == 401                                                                                         # the same request again: replayed nonce
    clock.t += 301
    st, _ = orig(sent["url"], sent["headers"], sent["body"], 5)
    assert st == 401                                                                                         # and when stale
    other = make(duo[0].nodes and __import__("pathlib").Path(os.path.dirname(a.dir)).parent, net, clock, "eve", "eve@x.org", "http://6.6.6.6:8801")
    with pytest.raises(PeerError, match="401"):
        other._post("https://bob.example.ts.net", "presence", {})                                            # a stranger's key


def test_presence_polling_and_unreachable_is_offline(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    b.presence.heartbeat(True, 1)
    assert a.poll_presence()[fb]["color"] == "green"
    b.presence.set_manual("passive"); assert a.poll_presence()[fb]["color"] == "green"                        # cached for 20 s
    assert a.poll_presence(force=True)[fb]["label"] == "PASSIVE"
    net.down.add("https://bob.example.ts.net")
    p = a.poll_presence(force=True)[fb]
    assert p["state"] == "offline" and p["color"] == "red" and p["reachable"] is False
    assert a.listing()["friends"][0]["presence"]["color"] == "red"


def test_share_box_decides_what_a_friend_can_read(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    first = a.contact(fb)
    assert first["shared"] is False and "emails" not in first["profile"] and "phones" not in first["profile"]   # default: public view only
    b.set_share(fa, True)
    c = a.contact(fb)
    assert c["shared"] is True and c["profile"]["emails"] == ["bob@lab.example.org"] and c["profile"]["phones"] == ["+1 555 0100"] and c["profile"]["school_emails"]
    b.set_share(fa, False)
    assert a.contact(fb)["shared"] is False                                                                  # and it can be taken back
    with pytest.raises(PeerError):
        b.set_share(fa, "yes")


def test_removing_a_friend_ends_everything(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    a.remove(fb)
    assert a.listing()["friends"][0]["state"] == "removed" and b.listing()["friends"][0]["state"] == "removed"
    with pytest.raises(PeerError):
        a.send(fb, "hello")
    st, _ = net.nodes["http://100.64.0.1:8801"].serve("presence", {}, b"{}"); assert st == 401


# ── chat ──
def test_chat_is_encrypted_on_the_wire_and_read_on_the_other_side(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    r = a.send(fb, "the plasma frequency looks off by a factor of two")
    assert r["delivered"] and r["message"]["state"] == "delivered"
    wire = [x for x in net.log if x[1] == "message"][0][2].decode()
    assert "plasma" not in wire and "ct" in wire                                                             # nothing readable in transit
    got = b.messages(fa)
    assert [m["text"] for m in got["messages"]] == ["the plasma frequency looks off by a factor of two"] and got["messages"][0]["dir"] == "in"
    assert b.listing()["friends"][0]["unread"] == 1
    b.messages(fa, mark_read=True); assert b.listing()["friends"][0]["unread"] == 0
    b.send(fa, "agreed"); assert a.messages(fb, since=got["next"] - 1 + 1)["messages"][-1]["text"] == "agreed"
    with pytest.raises(PeerError):
        a.send(fb, "   ")
    with pytest.raises(PeerError, match="4000"):
        a.send(fb, "x" * 4001)


def test_tampered_or_misdirected_ciphertext_is_refused(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    a.send(fb, "hello")
    body = json.loads([x for x in net.log if x[1] == "message"][0][2])
    body["id"] = "0" * 24                                                                                    # same ciphertext under another message id: the id is authenticated
    with pytest.raises(PeerError, match="400"):
        a._post("https://bob.example.ts.net", "message", body)
    assert len(b.messages(fa)["messages"]) == 1


def test_messages_wait_for_an_offline_friend_then_arrive_or_expire(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    net.down.add("https://bob.example.ts.net")
    r = a.send(fb, "are you there?")
    assert not r["delivered"] and r["message"]["state"] == "queued" and a.listing()["friends"][0]["queued"] == 1
    a.tick(); assert a.messages(fb)["messages"][0]["state"] == "queued"
    net.down.clear(); a.tick()
    assert a.messages(fb)["messages"][0]["state"] == "delivered" and b.messages(fa)["messages"][0]["text"] == "are you there?"
    net.down.add("https://bob.example.ts.net")
    a.send(fb, "second")
    clock.t += 14 * 86400 + 1
    net.down.clear(); a.tick()
    last = a.messages(fb)["messages"][-1]
    assert last["state"] == "expired" and len(b.messages(fa)["messages"]) == 1                              # told, not silently dropped, and not delivered late


def test_a_duplicate_delivery_is_stored_once(duo):
    net, clock, a, b = duo
    fb, fa = befriend(a, b)
    a.send(fb, "once")
    wire = [x for x in net.log if x[1] == "message"][0][2]
    body = json.loads(wire)
    a._post("https://bob.example.ts.net", "message", body)
    assert len(b.messages(fa)["messages"]) == 1


def test_keys_are_private_stable_and_never_silently_replaced(duo, tmp_path):
    net, clock, a, b = duo
    path = os.path.join(a.dir, "peer_keys.json")
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    fp = a.keys.fp
    from ptorrentd.peers import PeerKeys
    assert PeerKeys(path).fp == fp                                                                            # same identity after a restart
    open(path, "w").write("garbage")
    with pytest.raises(PeerError, match="NOT replaced"):
        PeerKeys(path)
    fb, fa = befriend(a, b); a.send(fb, "x")
    for f in (a.fpath, os.path.join(a.chatdir, fb + ".json")):                                              # the friend list and the chat log are the owner's alone
        assert oct(os.stat(f).st_mode & 0o777) == "0o600"
