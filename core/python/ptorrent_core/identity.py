"""ORCID identity + the capability gate. VERIFIED comes ONLY from ORCID's signed ID token (``accept_official``).

States: ANONYMOUS -> CLAIMED (checksum ok) -> VERIFIED.

`identity_verify()` only looks the iD up on pub.orcid.org to fill in the name:
the state stays CLAIMED, because anyone can type someone else's iD. The sign-in
at orcid.org is run by the host (the web face's `orcid_login.py`), which hands
the token to `accept_official`.

Only VERIFIED unlocks: seeing another researcher's contact fields, sending
request_access / contact, seeding TLP>CLEAR, acknowledging Level 3, and voting.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass

from ._util import now_iso, orcid_checksum_ok, orcid_normalise
from . import orcid_token as _token
from .errors import PtErr, PtError

ANONYMOUS = "ANONYMOUS"
CLAIMED = "CLAIMED"
VERIFIED = "VERIFIED"
OFFICIAL = "orcid_openid"       # the only method that may carry VERIFIED


@dataclass
class Identity:
    state: str = ANONYMOUS
    orcid: str = ""
    name: str = ""
    verified_at: str = ""
    method: str = ""          # "public_api" (a lookup: CLAIMED) | "orcid_openid" (VERIFIED)

    def to_dict(self) -> dict:
        return {"state": self.state, "orcid": self.orcid, "name": self.name,
                "verified_at": self.verified_at, "method": self.method}

    @property
    def is_verified(self) -> bool:
        return self.state == VERIFIED


class IdentityManager:
    def __init__(self, token_path: str, db, oauth_client_id: str | None = None):
        self.token_path = token_path
        self.db = db
        self.oauth_client_id = oauth_client_id
        self._id = self._load()

    def current(self) -> Identity:
        return self._id

    # ── claim (offline checksum) ──
    def set_orcid(self, value: str) -> Identity:
        norm = orcid_normalise(value)
        if not norm or not orcid_checksum_ok(norm):
            raise PtError(PtErr.E_INVAL, f"{value!r} is not a valid ORCID (ISO 7064 check failed)")
        self._id = Identity(state=CLAIMED, orcid=norm)
        self._save()
        return self._id

    def clear(self) -> None:
        self._id = Identity()
        try:
            os.remove(self.token_path)
        except OSError:
            pass

    # ── verify (public API resolve — the stopgap) ──
    def verify_public(self, timeout: float = 8.0) -> Identity:
        if self._id.state == ANONYMOUS or not self._id.orcid:
            raise PtError(PtErr.E_INVAL, "set an ORCID before verifying")
        url = f"https://pub.orcid.org/v3.0/{self._id.orcid}/person"
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "PtorrentCore/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read())
        except Exception as e:
            raise PtError(PtErr.E_IO, f"ORCID public API unreachable: {e}") from None
        nm = (data.get("name") or {})
        given = ((nm.get("given-names") or {}) or {}).get("value", "")
        family = ((nm.get("family-name") or {}) or {}).get("value", "")
        if self._id.is_verified:
            return self._id
        self._id = Identity(state=CLAIMED, orcid=self._id.orcid,
                            name=(given + " " + family).strip() or self._id.orcid,
                            method="public_api")
        self._save()
        return self._id

    # ── official verification: ORCID's signed ID token, and nothing else ──
    def accept_official(self, id_token: str, jwks: dict, *, client_id: str, nonce: str,
                        name: str = "", now: float | None = None) -> Identity:
        try:
            claims = _token.verify_id_token(id_token, jwks, client_id=client_id, nonce=nonce, now=now)
        except _token.TokenError as e:
            raise PtError(PtErr.E_IDENTITY, f"ORCID verification refused: {e}") from None
        self._id = Identity(state=VERIFIED, orcid=claims["sub"], name=name or claims["sub"],
                            verified_at=now_iso(), method=OFFICIAL)
        self._save()
        return self._id

    # ── OAuth (entry points; require a registered client) ──
    def begin(self, redirect_uri: str) -> dict:
        if not self.oauth_client_id:
            raise PtError(PtErr.E_UNSUPPORTED,
                          "OAuth requires a registered ORCID client id (Settings ▸ ORCID in the web face)")
        state = os.urandom(12).hex()
        auth = (f"https://orcid.org/oauth/authorize?client_id={self.oauth_client_id}"
                f"&response_type=code&scope=/authenticate&redirect_uri={redirect_uri}&state={state}")
        self.db.config_set("oauth_state", state)
        return {"authorize_url": auth, "state": state}

    def complete(self, code: str, state: str) -> Identity:
        raise PtError(PtErr.E_UNSUPPORTED,
                      "OAuth token exchange not enabled in this build")

    # ── capability gate ──
    def require_verified(self, action: str) -> Identity:
        if not self._id.is_verified:
            raise PtError(PtErr.E_IDENTITY, f"{action} requires a VERIFIED ORCID identity")
        return self._id

    def peer_id(self, device_hash: str = "") -> str:
        if self._id.orcid:
            return f"ORCID:{self._id.orcid}" + (f"@{device_hash}" if device_hash else "")
        return f"anon:{device_hash or 'local'}"

    # ── persistence ──
    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.token_path) or ".", exist_ok=True)
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump(self._id.to_dict(), f)
        try:
            os.chmod(self.token_path, 0o600)
        except OSError:
            pass

    def _load(self) -> Identity:
        if not os.path.exists(self.token_path):
            return Identity()
        try:
            with open(self.token_path, encoding="utf-8") as f:
                d = json.load(f)
            i = Identity(**{k: d.get(k, "") for k in
                               ("state", "orcid", "name", "verified_at", "method")})
            if i.state == VERIFIED and i.method != OFFICIAL:      # an older lookup never was a verification
                i.state, i.verified_at = CLAIMED, ""
            return i
        except Exception:
            return Identity()
