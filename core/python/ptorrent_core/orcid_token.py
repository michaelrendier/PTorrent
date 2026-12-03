"""Official ORCID verification: check the ID token ORCID signed (OpenID Connect, RS256). Standard library only.

ORCID publishes its issuer and keys (https://orcid.org/.well-known/openid-configuration, /oauth/jwks). A token is accepted only if ORCID's key signed it, ORCID issued it, it was
issued to the expected client for the expected nonce, and it has not expired. Anything else raises :class:`TokenError`. RS256 verification is the RSA public operation followed by an
exact comparison with the one correct PKCS#1 v1.5 encoding (RFC 8017 §8.2.2), so there is no padding to parse.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.request

from ._util import orcid_checksum_ok

ISSUER = "https://orcid.org"
JWKS_URL = "https://orcid.org/oauth/jwks"
SKEW_S = 120
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 ORCID-verify"
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class TokenError(ValueError):
    """The token is not proof of anything."""


def fetch_jwks(timeout: float = 10.0) -> dict:
    """ORCID's public keys, from ORCID, over TLS."""
    req = urllib.request.Request(JWKS_URL, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(100_000))


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def signed_claims(token, jwks: dict) -> dict:
    """The claims of an RS256 token that one of ``jwks`` signed. The caller must still check them (:func:`check_claims`)."""
    try:
        head_s, body_s, sig_s = token.split(".")
        head, claims, sig = json.loads(_unb64(head_s)), json.loads(_unb64(body_s)), _unb64(sig_s)
        if head.get("alg") != "RS256":
            raise TokenError("not an RS256 token")
        keys = [k for k in jwks["keys"] if k.get("kty") == "RSA" and (not head.get("kid") or k.get("kid") == head["kid"])]
        info = _SHA256_PREFIX + hashlib.sha256(f"{head_s}.{body_s}".encode("ascii")).digest()
        for k in keys:
            n, e = int.from_bytes(_unb64(k["n"]), "big"), int.from_bytes(_unb64(k["e"]), "big")
            size, s = (n.bit_length() + 7) // 8, int.from_bytes(sig, "big")
            if size < 256 or len(sig) != size or s >= n:
                continue
            want = b"\x00\x01" + b"\xff" * (size - len(info) - 3) + b"\x00" + info
            if hmac.compare_digest(pow(s, e, n).to_bytes(size, "big"), want):
                if not isinstance(claims, dict):
                    raise TokenError("unreadable claims")
                return claims
        raise TokenError("the signature does not match the issuer's keys")
    except TokenError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as ex:
        raise TokenError(f"unreadable token: {type(ex).__name__}") from None


def check_claims(claims: dict, *, issuers, client_id: str, nonce: str, now: float | None = None) -> None:
    """Right issuer, issued to this application, the answer to this sign-in, not expired."""
    now = time.time() if now is None else now
    if claims.get("iss") not in issuers:
        raise TokenError("wrong issuer")
    aud = claims.get("aud")
    if not client_id or client_id not in (aud if isinstance(aud, list) else [aud]):
        raise TokenError("issued to a different application")
    if not nonce or claims.get("nonce") != nonce:
        raise TokenError("not the answer to this sign-in")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] + SKEW_S < now:
        raise TokenError("expired")


def verify_id_token(token, jwks: dict, *, client_id: str, nonce: str, now: float | None = None) -> dict:
    """ORCID: return the claims of a good token, else raise :class:`TokenError`."""
    claims = signed_claims(token, jwks)
    check_claims(claims, issuers=(ISSUER,), client_id=client_id, nonce=nonce, now=now)
    sub = claims.get("sub")
    if not isinstance(sub, str) or not orcid_checksum_ok(sub):
        raise TokenError("no valid ORCID iD in the token")
    return claims
