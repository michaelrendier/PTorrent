"""ORCID sign-in (authorization-code flow) against a FAKE ORCID: no network, no real credentials, no browser.

What the fake returns if the hypothesis (the daemon verifies an iD) is FALSE is tested too: forged state, replayed state,
expired state, an answer with no iD or a bad checksum, and ORCID refusing the code must all leave the identity at NONE.
Run from the branch root:  .venv/bin/python -m pytest releases/web/tests -q
"""
import http.server
import json
import os
import stat
import sys
import threading
import urllib.parse

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd import orcid_login  # noqa: E402
from ptorrentd.orcid_login import OrcidError, OrcidLogin  # noqa: E402
from ptorrentd.profile import Profile  # noqa: E402
import fake_orcid  # noqa: E402

# Test values only. The ORCID iD is ORCID's own documented example (Josiah Carberry); the client id and secret are invented.
CLIENT_ID = "APP-TESTTESTTEST0001"
SECRET = "00000000-test-test-test-000000000000"
REDIRECT = "https://127.0.0.1/PTorrent"
IID = "0000-0002-1825-0097"


@pytest.fixture
def login(tmp_path):
    lg = OrcidLogin(str(tmp_path), default_redirect=REDIRECT, env={})
    lg.save_settings({"client_id": CLIENT_ID, "client_secret": SECRET})
    return lg


@pytest.fixture
def fake(monkeypatch):
    sign = fake_orcid.install(monkeypatch)
    """A scripted ORCID token endpoint; ``fake.calls`` records every request the daemon would have sent."""
    class Fake:
        calls = []
        answer = {"access_token": "ACCESS-TOKEN-MUST-NOT-BE-KEPT", "token_type": "bearer", "orcid": IID, "name": "Josiah Carberry",
                  "scope": "/authenticate"}

        def post(self, url, data, timeout=15.0):
            self.calls.append((url, dict(data)))
            if isinstance(self.answer, Exception):
                raise self.answer
            return sign(self.answer, data["client_id"])
    f = Fake()
    f.calls = []
    monkeypatch.setattr(orcid_login, "_post_form", f.post)
    return f


def start(login):
    url = login.begin()["authorize_url"]
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return url, q, q["state"][0]


def test_authorize_url_is_exactly_the_documented_request(login):
    url, q, state = start(login)
    assert url.startswith("https://orcid.org/oauth/authorize?")
    assert q["client_id"] == [CLIENT_ID] and q["response_type"] == ["code"] and q["scope"] == ["openid"] and len(q["nonce"][0]) >= 30
    assert q["redirect_uri"] == [REDIRECT]                          # exactly the registered string: no trailing slash added
    assert len(state) >= 40 and SECRET not in url


def test_begin_needs_settings(tmp_path):
    with pytest.raises(OrcidError, match="Settings"):
        OrcidLogin(str(tmp_path), default_redirect=REDIRECT, env={}).begin()


def test_happy_path_verifies_and_keeps_no_token(login, fake, tmp_path):
    _, _, state = start(login)
    ident = login.complete("ABC123", state)
    assert ident["state"] == "VERIFIED" and ident["orcid"] == IID and ident["method"] == "orcid_openid"
    url, sent = fake.calls[0]
    assert url == "https://orcid.org/oauth/token"
    assert sent == {"client_id": CLIENT_ID, "client_secret": SECRET, "grant_type": "authorization_code",
                    "redirect_uri": REDIRECT, "code": "ABC123"}
    raw = open(login.identity_path).read()
    assert "ACCESS-TOKEN-MUST-NOT-BE-KEPT" not in raw and SECRET not in raw       # the access token and the secret are never stored here
    assert stat.S_IMODE(os.stat(login.identity_path).st_mode) == 0o600
    assert login.identity(IID)["state"] == "VERIFIED"


def test_state_is_single_use(login, fake):
    _, _, state = start(login)
    login.complete("ABC123", state)
    with pytest.raises(OrcidError, match="state"):
        login.complete("ABC123", state)                              # replay
    assert len(fake.calls) == 1                                      # the replay never reached ORCID


@pytest.mark.parametrize("forged", ["", "x" * 43, "A" * 16, None, 12345, "../../etc/passwd", "a b c d e f g h i j k l m n o p"])
def test_forged_state_is_refused_before_any_network_call(login, fake, forged):
    start(login)
    with pytest.raises(OrcidError, match="state"):
        login.complete("ABC123", forged)
    assert fake.calls == [] and login.identity()["state"] == "NONE"


def test_state_from_another_login_is_refused(tmp_path, fake):
    a = OrcidLogin(str(tmp_path / "a"), REDIRECT, env={}); a.save_settings({"client_id": CLIENT_ID, "client_secret": SECRET})
    b = OrcidLogin(str(tmp_path / "b"), REDIRECT, env={}); b.save_settings({"client_id": CLIENT_ID, "client_secret": SECRET})
    _, _, state_a = start(a)
    with pytest.raises(OrcidError, match="state"):
        b.complete("ABC123", state_a)                                # a link made by someone else's daemon does not log you in
    assert fake.calls == []


def test_expired_state_is_refused_and_consumed(login, fake, monkeypatch):
    _, _, state = start(login)
    real = orcid_login.time.monotonic
    monkeypatch.setattr(orcid_login.time, "monotonic", lambda: real() + orcid_login.STATE_TTL_S + 1)
    with pytest.raises(OrcidError, match="expired"):
        login.complete("ABC123", state)
    assert fake.calls == []


def test_state_is_consumed_even_when_the_exchange_fails(login, fake):
    _, _, state = start(login)
    fake.answer = OrcidError("ORCID refused the code: invalid_grant")
    with pytest.raises(OrcidError, match="invalid_grant"):
        login.complete("ABC123", state)
    fake.answer = {"orcid": IID}
    with pytest.raises(OrcidError, match="state"):
        login.complete("ABC123", state)                              # one attempt per state


@pytest.mark.parametrize("bad", ["", "ab", "a" * 129, "co de", "co;de", None, 7])
def test_malformed_code_is_refused_before_any_network_call(login, fake, bad):
    _, _, state = start(login)
    with pytest.raises(OrcidError, match="code"):
        login.complete(bad, state)
    assert fake.calls == []


@pytest.mark.parametrize("answer", [{}, {"orcid": ""}, {"orcid": None}, {"orcid": 5}, {"orcid": "0000-0002-1825-0098"},
                                    {"orcid": "not-an-id"}, {"access_token": "x"}, [], "ok", None])
def test_a_forged_or_empty_answer_verifies_nothing(login, fake, answer):
    _, _, state = start(login)
    fake.answer = answer
    with pytest.raises(OrcidError, match="nothing was verified"):
        login.complete("ABC123", state)
    assert login.identity()["state"] == "NONE" and not os.path.exists(login.identity_path)


@pytest.mark.parametrize("record", [{"history": {"verified-email": False}}, {"history": {}}, {}, {"history": {"verified-email": True, "deactivation-date": {"value": 1}}}])
def test_a_record_without_a_verified_email_or_deactivated_is_refused(login, fake, monkeypatch, record):
    _, _, state = start(login)
    monkeypatch.setattr(orcid_login, "_get_record", lambda orcid: record)
    with pytest.raises(OrcidError, match="nothing was verified"):
        login.complete("ABC123", state)
    assert login.identity()["state"] == "NONE"


def test_the_old_method_no_longer_reads_as_verified(login):
    os.makedirs(os.path.dirname(login.identity_path), exist_ok=True)
    open(login.identity_path, "w").write(json.dumps({"state": "VERIFIED", "orcid": IID, "method": "orcid_oauth"}))
    assert login.identity()["state"] == "NONE"


def test_orcid_refusal_does_not_leak_the_secret(login, fake):
    _, _, state = start(login)
    fake.answer = OrcidError("ORCID refused the code: invalid_grant")
    with pytest.raises(OrcidError) as e:
        login.complete("ABC123", state)
    assert SECRET not in str(e.value) and CLIENT_ID not in str(e.value)


def test_name_is_cleaned(login, fake):
    _, _, state = start(login)
    fake.answer = {"orcid": IID.lower(), "name": "Jo\x00si\x1bah " + "x" * 400}
    ident = login.complete("ABC123", state)
    assert "\x00" not in ident["name"] and "\x1b" not in ident["name"] and len(ident["name"]) <= 200


def test_identity_compared_with_the_typed_profile_id(login, fake):
    _, _, state = start(login)
    login.complete("ABC123", state)
    assert login.identity(IID)["matches_profile"] is True
    assert login.identity("")["matches_profile"] is True             # nothing typed yet: nothing contradicts
    other = login.identity("0000-0001-5109-3700")
    assert other["matches_profile"] is False and other["orcid"] == IID    # the iD ORCID returned wins; the page shows the mismatch


def test_a_posted_profile_cannot_claim_to_be_verified(tmp_path):
    p = Profile(str(tmp_path))
    p.save({"name": "Mallory", "orcid": IID, "state": "VERIFIED", "method": "orcid_oauth", "verified_at": "2026-01-01T00:00:00Z"})
    assert "state" not in p.load() and "method" not in p.load()      # unknown keys are dropped
    assert OrcidLogin(str(tmp_path), REDIRECT, env={}).identity(IID)["state"] == "NONE"


@pytest.mark.parametrize("content", ['{"state":"VERIFIED","orcid":"0000-0002-1825-0098"}', '{"state":"CLAIMED","orcid":"0000-0002-1825-0097"}',
                                     "not json", "[]"])
def test_a_tampered_identity_file_reads_as_none(login, content):
    os.makedirs(os.path.dirname(login.identity_path), exist_ok=True)
    open(login.identity_path, "w").write(content)
    assert login.identity()["state"] == "NONE"


def test_clear_identity(login, fake):
    _, _, state = start(login)
    login.complete("ABC123", state)
    login.clear_identity()
    assert login.identity()["state"] == "NONE"


def test_pending_sign_ins_are_capped(login):
    for _ in range(orcid_login.MAX_PENDING):
        login.begin()
    with pytest.raises(OrcidError, match="too many"):
        login.begin()


# ── settings ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_settings_never_return_the_secret(login):
    view = login.settings_view()
    assert view == {"client_id": CLIENT_ID, "secret_set": True, "redirect_uri": REDIRECT, "source": "settings"}
    assert SECRET not in json.dumps(view)
    assert stat.S_IMODE(os.stat(login.settings_path).st_mode) == 0o600


def test_blank_secret_keeps_the_stored_one(login):
    login.save_settings({"client_id": "APP-TESTTESTTEST0002", "client_secret": ""})
    s = login._settings()
    assert s["client_id"] == "APP-TESTTESTTEST0002" and s["client_secret"] == SECRET


@pytest.mark.parametrize("bad", [{"client_id": "app-lower"}, {"client_id": "APP-SHORT"}, {"client_id": CLIENT_ID + "X"},
                                 {"client_secret": "short"}, {"client_secret": "has space 0000000000000000"},
                                 {"redirect_uri": "http://127.0.0.1/PTorrent"}, {"redirect_uri": "https://127.0.0.1/PTorrent#frag"},
                                 {"redirect_uri": "javascript:alert(1)"}, {"redirect_uri": "https://"}, "nope"])
def test_settings_are_validated(login, bad):
    with pytest.raises(OrcidError):
        login.save_settings(bad)


def test_environment_is_the_fallback_and_settings_win(tmp_path):
    env = {"ORCID_CLIENT_ID": CLIENT_ID, "ORCID_CLIENT_SECRET": SECRET}
    lg = OrcidLogin(str(tmp_path), REDIRECT, env=env)
    assert lg.settings_view() == {"client_id": CLIENT_ID, "secret_set": True, "redirect_uri": REDIRECT, "source": "environment"}
    lg.save_settings({"client_id": "APP-TESTTESTTEST0003", "client_secret": "11111111-test-test-test-111111111111"})
    assert lg._settings()["client_id"] == "APP-TESTTESTTEST0003" and lg.settings_view()["source"] == "settings"


def test_forget_settings(login):
    login.forget_settings()
    assert login.settings_view()["secret_set"] is False


# ── the real network function, against a local server (no ORCID) ────────────────────────────────────────────────────
class _Handler(http.server.BaseHTTPRequestHandler):
    seen = {}

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        _Handler.seen = {"ua": self.headers.get("User-Agent"), "ct": self.headers.get("Content-Type"),
                         "accept": self.headers.get("Accept"), "body": self.rfile.read(n).decode()}
        if self.path == "/bad":
            self.send_response(400); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({"error": "invalid_grant", "error_description": "Authorization code: secret-echo"}).encode())
        else:
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({"orcid": IID}).encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def local_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_post_form_sends_a_form_with_a_mozilla_user_agent(local_server):
    out = orcid_login._post_form(local_server + "/token", {"a": "1", "code": "x y"})
    assert out == {"orcid": IID}
    assert _Handler.seen["ua"].startswith("Mozilla/5.0") and _Handler.seen["ct"] == "application/x-www-form-urlencoded"
    assert _Handler.seen["accept"] == "application/json" and urllib.parse.parse_qs(_Handler.seen["body"]) == {"a": ["1"], "code": ["x y"]}


def test_post_form_reports_only_the_error_code_from_orcid(local_server):
    with pytest.raises(OrcidError) as e:
        orcid_login._post_form(local_server + "/bad", {"a": "1"})
    assert "invalid_grant" in str(e.value) and "secret-echo" not in str(e.value)    # the description is not echoed


def test_post_form_unreachable_is_an_error_not_a_crash():
    with pytest.raises(OrcidError, match="unreachable"):
        orcid_login._post_form("http://127.0.0.1:9/", {"a": "1"}, timeout=2)
