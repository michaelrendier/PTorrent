"""Email verification by Google's signed ID token, against a fake Google (TEST key from the core tests; no network). Every refusal must leave the address unverified."""
import base64
import hashlib
import time
import urllib.parse

import pytest

import fake_orcid  # noqa: F401  (puts the core test key on the path)
from test_orcid_official import D, JWKS, N, OTHER_D, OTHER_N, token

from ptorrentd import google_login
from ptorrentd.emailverify import EmailVerify, EmailVerifyError
from ptorrentd.google_login import GoogleError, GoogleLogin
from ptorrentd.introductions import Introductions
from ptorrentd.orcid_login import OrcidLogin
from ptorrentd.profile import Profile

CID, SECRET, ME = "123456-test.apps.googleusercontent.com", "TEST-not-a-real-secret-000", "ada@example.org"


@pytest.fixture
def world(tmp_path, monkeypatch):
    g = GoogleLogin(str(tmp_path), 8801)
    g.save_settings({"installed": {"client_id": CID, "client_secret": SECRET}})
    prof = Profile(str(tmp_path)); prof.save({"name": "Ada", "emails": [ME]})
    ev = EmailVerify(str(tmp_path), prof, Introductions(str(tmp_path)), OrcidLogin(str(tmp_path), env={}))
    ctl = {"claims": {}, "key": (N, D), "sent": []}
    monkeypatch.setattr(google_login, "_fetch_jwks", lambda: JWKS)

    def post(url, data, timeout=15.0):
        ctl["sent"].append(dict(data))
        now = int(time.time())
        c = {"iss": "https://accounts.google.com", "sub": "1076915035", "aud": CID, "nonce": ctl["nonce"], "iat": now, "exp": now + 3600, "email": ME, "email_verified": True, **ctl["claims"]}
        return {"access_token": "x", "id_token": token(n=ctl["key"][0], d=ctl["key"][1], **c)}
    monkeypatch.setattr(google_login, "_post_form", post)

    def start():
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(g.begin(ME)["authorize_url"]).query))
        ctl["nonce"] = q["nonce"]
        return q
    return g, ev, ctl, start


def verified(ev):
    return [r for r in ev.status()["emails"] if r["verified"]]


def test_the_request_and_the_happy_path(world):
    g, ev, ctl, start = world
    q = start()
    assert q["scope"] == "openid email" and q["redirect_uri"] == "http://127.0.0.1:8801/api/google_return" and q["code_challenge_method"] == "S256"
    ev.accept_provider(g.complete("4/abc", q["state"]), "google")
    v = ctl["sent"][0]["code_verifier"]
    assert base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode() == q["code_challenge"]
    assert verified(ev)[0]["email"] == ME and verified(ev)[0]["method"] == "google"
    with pytest.raises(GoogleError, match="used"):
        g.complete("4/abc", q["state"])


@pytest.mark.parametrize("claims,key", [({"email_verified": False}, None), ({"email_verified": "true"}, None), ({"email": None}, None), ({"iss": "https://evil.example"}, None),
                                        ({"aud": "other.apps.googleusercontent.com"}, None), ({"nonce": "old"}, None), ({"exp": 5}, None), ({}, (OTHER_N, OTHER_D))])
def test_bad_tokens_verify_nothing(world, claims, key):
    g, ev, ctl, start = world
    q = start()
    ctl["claims"], ctl["key"] = claims, key or ctl["key"]
    with pytest.raises(GoogleError, match="nothing was verified"):
        g.complete("4/abc", q["state"])
    assert verified(ev) == []


def test_an_address_not_in_the_profile_is_refused(world):
    g, ev, ctl, start = world
    q = start(); ctl["claims"] = {"email": "someone.else@example.org"}
    with pytest.raises(EmailVerifyError, match="not in your profile"):
        ev.accept_provider(g.complete("4/abc", q["state"]), "google")
    assert verified(ev) == []


def test_forged_state_never_reaches_google(world):
    g, ev, ctl, start = world
    start()
    for bad in ("x" * 43, None, 5):
        with pytest.raises(GoogleError):
            g.complete("4/abc", bad)
    assert ctl["sent"] == []


def test_settings_never_return_the_secret(world):
    assert SECRET not in str(world[0].settings_view())
