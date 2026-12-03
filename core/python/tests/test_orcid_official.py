"""Only ORCID's own signed ID token may mark a researcher VERIFIED (ruling 2026-12-03).

The signing key here is a TEST key made for this file (invented); ORCID's real keys are at https://orcid.org/oauth/jwks. The iD is ORCID's documented example. No network.
Negative controls: every altered, foreign, expired or unsigned token must be refused, and a public-record lookup must leave the state at CLAIMED.
"""
import base64
import hashlib
import io
import json
import random

import pytest

from ptorrent_core import identity as I
from ptorrent_core import orcid_token as T

IID, CID, NOW = "0000-0002-1825-0097", "APP-TESTTESTTEST0001", 1_800_000_000


def _prime(bits, rnd):
    while True:
        n = rnd.getrandbits(bits) | (1 << (bits - 1)) | 1
        for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
            d, r = n - 1, 0
            while d % 2 == 0:
                d, r = d // 2, r + 1
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


def _key(seed):
    rnd = random.Random(seed)
    while True:
        p, q = _prime(1024, rnd), _prime(1024, rnd)
        if p != q and (p - 1) % 65537 and (q - 1) % 65537:
            n = p * q
            return n, pow(65537, -1, (p - 1) * (q - 1))


N, D = _key(1)
OTHER_N, OTHER_D = _key(2)
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
JWKS = {"keys": [{"kty": "RSA", "alg": "RS256", "kid": "k1", "n": b64(N.to_bytes(256, "big")), "e": "AQAB"}]}


def token(n=N, d=D, alg="RS256", **over):
    claims = {"iss": "https://orcid.org", "sub": IID, "aud": CID, "iat": NOW, "exp": NOW + 600, "nonce": "nonce-1", **over}
    head = b64(json.dumps({"alg": alg, "kid": "k1"}).encode()) + "." + b64(json.dumps(claims).encode())
    info = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(head.encode()).digest()
    em = b"\x00\x01" + b"\xff" * (256 - len(info) - 3) + b"\x00" + info
    return head + "." + b64(pow(int.from_bytes(em, "big"), d, n).to_bytes(256, "big"))


def check(tok, **kw):
    return T.verify_id_token(tok, JWKS, client_id=CID, nonce="nonce-1", now=NOW + 5, **kw)


def test_a_properly_signed_token_is_accepted():
    assert check(token())["sub"] == IID


@pytest.mark.parametrize("bad", [
    token(n=OTHER_N, d=OTHER_D), token(iss="https://evil.example"), token(aud="APP-SOMEONEELSE00001"), token(exp=NOW - 3600),
    token(nonce="replayed"), token(sub="0000-0000-0000-0000"), token(alg="none"), token()[:-8] + "AAAAAAAA",
    token().split(".")[0] + "." + b64(json.dumps({"sub": IID}).encode()) + "." + token().split(".")[2], "not-a-token", ""])
def test_anything_else_is_refused(bad):
    with pytest.raises(T.TokenError):
        check(bad)


def test_a_public_record_lookup_is_not_verification(tmp_path, monkeypatch):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(I.urllib.request, "urlopen", lambda *a, **k: R(json.dumps({"name": {"given-names": {"value": "Josiah"}}}).encode()))
    m = I.IdentityManager(str(tmp_path / "identity.json"), None)
    m.set_orcid(IID)
    assert m.verify_public().state == I.CLAIMED
    assert not m.current().is_verified


@pytest.mark.parametrize("method", ["public_api", "oauth", "orcid_oauth", ""])
def test_a_stored_verification_by_any_other_method_is_demoted_on_load(tmp_path, method):
    p = tmp_path / "identity.json"
    p.write_text(json.dumps({"state": "VERIFIED", "orcid": IID, "name": "x", "verified_at": "2026-12-01T00:00:00Z", "method": method}))
    assert I.IdentityManager(str(p), None).current().state == I.CLAIMED


def test_official_acceptance_persists(tmp_path):
    p = str(tmp_path / "identity.json")
    m = I.IdentityManager(p, None)
    m.accept_official(token(), JWKS, client_id=CID, nonce="nonce-1", name="Josiah Carberry", now=NOW + 5)
    assert I.IdentityManager(p, None).current().is_verified
