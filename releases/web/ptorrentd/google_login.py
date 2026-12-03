"""Verify an email address with "Sign in with Google": Google's signed ID token says the address and that it is verified. No email is sent.

The installed-app flow Google documents (https://developers.google.com/identity/protocols/oauth2/native-app): a "Desktop app" client, the browser returns to this daemon on the loopback
address ``http://127.0.0.1:PORT/api/google_return``, PKCE (S256), plus ``state`` and ``nonce``. Only ``openid email`` is requested: PTorrent cannot read mail. The access token is discarded
unread. Accepted only if Google's key signed the ID token, Google issued it to this client for this sign-in, it has not expired, ``email_verified`` is true and the address is in the profile.
The browser that signs in must be on the daemon's own machine (the return address is loopback).
"""
import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from ptorrent_core import orcid_token as oidc

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
STATE_TTL_S = 600
MAX_PENDING = 8
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 Google-email-check"
_CLIENT_ID = re.compile(r"^[0-9A-Za-z_-]{6,120}\.apps\.googleusercontent\.com$")
_SECRET = re.compile(r"^[A-Za-z0-9_-]{16,100}$")
_CODE = re.compile(r"^[A-Za-z0-9_/.\-~+=]{4,1024}$")


class GoogleError(ValueError):
    """Refused; the message is safe to show (it never contains the secret)."""


def _post_form(url: str, data: dict, timeout: float = 15.0) -> dict:
    """Tests replace this."""
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(100_000))
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read(10_000)).get("error", e.code)
        except (ValueError, AttributeError):
            why = e.code
        raise GoogleError(f"Google refused the code: {str(why)[:60]}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise GoogleError(f"Google unreachable or answered nonsense: {type(e).__name__}") from None


def _fetch_jwks() -> dict:
    """Google's public keys. Tests replace this."""
    req = urllib.request.Request(JWKS_URL, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read(100_000))


class GoogleLogin:
    def __init__(self, engine_dir: str, port: int):
        self.path = os.path.join(os.path.expanduser(engine_dir), "profile", "google_client.json")
        self.redirect_uri = f"http://127.0.0.1:{port}/api/google_return"
        self._pending = {}                              # state -> (expiry, nonce, verifier); memory only
        self._lock = threading.Lock()

    def _settings(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def settings_view(self) -> dict:
        s = self._settings()
        return {"client_id": s.get("client_id", ""), "secret_set": bool(s.get("client_secret")), "ready": bool(s.get("client_id") and s.get("client_secret"))}

    def save_settings(self, doc) -> dict:
        """``{client_id, client_secret}``, or the whole JSON file Google's console offers for download (``{"installed": {...}}``)."""
        if not isinstance(doc, dict):
            raise GoogleError("settings: an object expected")
        if isinstance(doc.get("installed"), dict):
            doc = doc["installed"]
        cid, sec = str(doc.get("client_id") or "").strip(), str(doc.get("client_secret") or "").strip()
        if not _CLIENT_ID.match(cid):
            raise GoogleError("client id: it ends in .apps.googleusercontent.com (a “Desktop app” client)")
        if not _SECRET.match(sec):
            raise GoogleError("client secret: copy it from the same client")
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"client_id": cid, "client_secret": sec}, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        return self.settings_view()

    def begin(self, email_hint: str = "") -> dict:
        s = self._settings()
        if not (s.get("client_id") and s.get("client_secret")):
            raise GoogleError("Settings ▸ Google needs the client id and secret first")
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        now = time.monotonic()
        with self._lock:
            self._pending = {k: v for k, v in self._pending.items() if v[0] > now}
            if len(self._pending) >= MAX_PENDING:
                raise GoogleError("too many sign-ins pending; wait ten minutes or finish one")
            self._pending[state] = (now + STATE_TTL_S, nonce, verifier)
        q = {"client_id": s["client_id"], "response_type": "code", "scope": "openid email", "redirect_uri": self.redirect_uri, "state": state, "nonce": nonce,
             "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"}
        if email_hint:
            q["login_hint"] = email_hint
        return {"authorize_url": f"{AUTHORIZE_URL}?{urllib.parse.urlencode(q)}", "expires_in": STATE_TTL_S}

    def complete(self, code, state) -> str:
        """Returns the address Google vouches for."""
        with self._lock:
            p = self._pending.pop(state, None) if isinstance(state, str) else None      # single use
        if not p or p[0] <= time.monotonic():
            raise GoogleError("sign-in refused: unknown, used or expired (start it again from your profile)")
        if not isinstance(code, str) or not _CODE.match(code):
            raise GoogleError("sign-in refused: the authorization code is malformed")
        s = self._settings()
        ans = _post_form(TOKEN_URL, {"client_id": s.get("client_id", ""), "client_secret": s.get("client_secret", ""), "code": code, "code_verifier": p[2],
                                     "grant_type": "authorization_code", "redirect_uri": self.redirect_uri})
        try:
            claims = oidc.signed_claims(ans.get("id_token"), _fetch_jwks())
            oidc.check_claims(claims, issuers=ISSUERS, client_id=s["client_id"], nonce=p[1])
        except (oidc.TokenError, OSError, ValueError, AttributeError) as e:
            raise GoogleError(f"Google's token was refused ({e}); nothing was verified") from None
        email = claims.get("email")
        if claims.get("email_verified") is not True or not isinstance(email, str):
            raise GoogleError("Google does not report a verified email for that account; nothing was verified")
        return email.strip().lower()
