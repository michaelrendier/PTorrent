"""A stand-in for ORCID's signing and record: a TEST key (core/python/tests/test_orcid_official.py), ORCID's documented example iD, no network."""
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "core", "python", "tests"))
from test_orcid_official import JWKS, token  # noqa: E402

from ptorrentd import orcid_login  # noqa: E402

RECORD = {"history": {"verified-email": True, "deactivation-date": None}}


def install(monkeypatch):
    """Fake ORCID's keys and record, and remember each sign-in's nonce as the browser would carry it. Returns ``sign(answer, client_id)``."""
    seen = {}
    real = orcid_login.OrcidLogin.begin

    def begin(self):
        out = real(self)
        seen["nonce"] = urllib.parse.parse_qs(urllib.parse.urlsplit(out["authorize_url"]).query)["nonce"][0]
        return out
    monkeypatch.setattr(orcid_login.OrcidLogin, "begin", begin)
    monkeypatch.setattr(orcid_login, "_fetch_jwks", lambda: JWKS)
    monkeypatch.setattr(orcid_login, "_get_record", lambda orcid: RECORD)

    def sign(answer, client_id):
        iid = answer.get("orcid") if isinstance(answer, dict) else None
        if not isinstance(iid, str) or iid.upper() != "0000-0002-1825-0097":
            return answer                                   # a forged or empty answer carries no token
        now = int(time.time())
        return {**answer, "id_token": token(aud=client_id, nonce=seen.get("nonce", ""), iat=now, exp=now + 600)}
    return sign
