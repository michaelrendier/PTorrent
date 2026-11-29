"""ORCID sign-in by the authorization-code flow (Authorize request, then Token request), for a researcher's OWN ORCID client.

Cody 2026-11-29: the researcher registers a free ORCID Public API client of their own and enters three values in Settings:
their ORCID iD (the profile field), the client id (``APP-XXXXXXXXXXXXXXXX``) and the client secret. No secret ships with
PTorrent. Flow, as the ORCID developer-tools page lists it:

1. Authorize request: the page is sent to ``https://orcid.org/oauth/authorize?client_id=..&response_type=code&scope=/authenticate
   &redirect_uri=..&state=..``; the researcher signs in at ORCID and approves.
2. ORCID returns the browser to the registered redirect URI with ``?code=..&state=..``.
3. Token request: this daemon POSTs the code and the client secret to ``https://orcid.org/oauth/token``; the answer names the
   authenticated iD. That answer, received over TLS from ORCID in reply to our secret, is the proof of control of the iD.

What is checked, and what is not kept:
- ``state`` is random, single use, expires after ten minutes, and is compared in constant time: a login started by someone
  else's link is refused.
- The iD in the answer must pass the ISO 7064 check. The ORCID access token is discarded unread (it could read public
  record data; this module needs only the identity) and is never stored or logged.
- The client secret is stored mode 0600 in its own file, is never returned by any endpoint, and is kept out of every error.
- The verified identity lives in ``identity.json``, a file the profile form cannot write to, so a posted profile can never
  claim to be verified.

The distinction the Legal custody profile needs: a typed iD is a CLAIM, a signed-in iD is VERIFIED (method ``orcid_oauth``).
"""
import hmac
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

from .profile import _CTRL, orcid_ok

AUTHORIZE_URL = "https://orcid.org/oauth/authorize"
TOKEN_URL = "https://orcid.org/oauth/token"
STATE_TTL_S = 600
MAX_PENDING = 8
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 ORCID-signin"     # every outbound request carries a Mozilla UA
_CLIENT_ID = re.compile(r"^APP-[A-Z0-9]{16}$")
_SECRET = re.compile(r"^[A-Za-z0-9-]{16,64}$")
_CODE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")
_STATE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class OrcidError(ValueError):
    """Sign-in or settings refused; the message is safe to show (it never contains the secret)."""


def _post_form(url: str, data: dict, timeout: float = 15.0) -> dict:
    """POST form-encoded ``data`` to ORCID and return the decoded JSON. Tests replace this function; nothing else calls the network."""
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT,
                                          "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(100_000))
    except urllib.error.HTTPError as e:                  # ORCID answers an invalid code with 400 and a JSON body
        try:
            body = json.loads(e.read(10_000))
        except ValueError:
            body = {}
        raise OrcidError(f"ORCID refused the code: {str(body.get('error', e.code))[:60]}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise OrcidError(f"ORCID unreachable or answered nonsense: {type(e).__name__}") from None


def _atomic_write(path: str, doc: dict):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(json.dumps(doc, indent=2).encode("utf-8"))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class OrcidLogin:
    """Client settings, pending sign-ins, and the verified identity for one Engine directory."""

    def __init__(self, engine_dir: str, default_redirect: str = "", env=None):
        d = os.path.join(os.path.expanduser(engine_dir), "profile")
        self.settings_path = os.path.join(d, "orcid_client.json")
        self.identity_path = os.path.join(d, "identity.json")
        self.default_redirect = default_redirect
        self.env = os.environ if env is None else env
        self._pending = {}                              # state -> expiry (monotonic); lives in memory only
        self._lock = threading.Lock()

    # ── settings: the researcher's own ORCID API client ──────────────────────────────────────────────────────────
    def _settings(self) -> dict:
        s = _read(self.settings_path)
        cid = s.get("client_id") or self.env.get("ORCID_CLIENT_ID", "")
        sec = s.get("client_secret") or self.env.get("ORCID_CLIENT_SECRET", "")
        src = "settings" if s.get("client_id") else ("environment" if cid else "none")
        return {"client_id": cid, "client_secret": sec, "redirect_uri": s.get("redirect_uri") or self.default_redirect, "source": src}

    def settings_view(self) -> dict:
        """What the page may see: the secret is reported only as set / not set, never returned."""
        s = self._settings()
        return {"client_id": s["client_id"], "secret_set": bool(s["client_secret"]), "redirect_uri": s["redirect_uri"],
                "source": s["source"]}

    def save_settings(self, doc: dict) -> dict:
        if not isinstance(doc, dict):
            raise OrcidError("settings: an object expected")
        cur = _read(self.settings_path)
        cid = str(doc.get("client_id") or "").strip()
        sec = str(doc.get("client_secret") or "").strip()
        red = str(doc.get("redirect_uri") or "").strip()
        if cid and not _CLIENT_ID.match(cid):
            raise OrcidError("client id: the form is APP- followed by 16 capital letters or digits")
        if sec and not _SECRET.match(sec):
            raise OrcidError("client secret: 16 to 64 letters, digits or hyphens")
        if red:
            u = urllib.parse.urlsplit(red)
            if u.scheme != "https" or not u.netloc or u.fragment or re.search(r"\s", red) or len(red) > 300:
                raise OrcidError("redirect URI: an https:// address without a #fragment, exactly as registered at ORCID")
        out = {"client_id": cid or cur.get("client_id", ""), "redirect_uri": red or cur.get("redirect_uri", ""),
               "client_secret": sec or cur.get("client_secret", "")}      # a blank secret keeps the stored one
        _atomic_write(self.settings_path, out)
        return self.settings_view()

    def forget_settings(self):
        try:
            os.remove(self.settings_path)
        except OSError:
            pass

    # ── step 1: the Authorize request ────────────────────────────────────────────────────────────────────────────
    def begin(self) -> dict:
        s = self._settings()
        if not (s["client_id"] and s["client_secret"] and s["redirect_uri"]):
            raise OrcidError("Settings need the client id, the client secret and the redirect URI before ORCID sign-in")
        state = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            self._pending = {k: v for k, v in self._pending.items() if v > now}
            if len(self._pending) >= MAX_PENDING:
                raise OrcidError("too many sign-ins pending; wait ten minutes or finish one")
            self._pending[state] = now + STATE_TTL_S
        q = urllib.parse.urlencode({"client_id": s["client_id"], "response_type": "code", "scope": "/authenticate",
                                    "redirect_uri": s["redirect_uri"], "state": state}, safe="/")
        return {"authorize_url": f"{AUTHORIZE_URL}?{q}", "expires_in": STATE_TTL_S}

    def _take_state(self, state) -> bool:
        """Consume ``state``: valid once, only before it expires, compared in constant time against every pending value."""
        if not isinstance(state, str) or not _STATE.match(state):
            return False
        now = time.monotonic()
        found = False
        with self._lock:
            for k, exp in list(self._pending.items()):
                if hmac.compare_digest(k.encode(), state.encode()):
                    found = exp > now
                    del self._pending[k]                  # single use, even when it had expired
        return found

    # ── steps 2 and 3: the return and the Token request ──────────────────────────────────────────────────────────
    def complete(self, code, state) -> dict:
        if not self._take_state(state):
            raise OrcidError("sign-in refused: unknown, used or expired state (start the sign-in again from this page)")
        if not isinstance(code, str) or not _CODE.match(code):
            raise OrcidError("sign-in refused: the authorization code is malformed")
        s = self._settings()
        if not (s["client_id"] and s["client_secret"] and s["redirect_uri"]):
            raise OrcidError("Settings are incomplete")
        ans = _post_form(TOKEN_URL, {"client_id": s["client_id"], "client_secret": s["client_secret"],
                                     "grant_type": "authorization_code", "redirect_uri": s["redirect_uri"], "code": code})
        orcid = ans.get("orcid") if isinstance(ans, dict) else None
        if not isinstance(orcid, str) or not orcid_ok(orcid.upper()):
            raise OrcidError("ORCID's answer carried no valid iD; nothing was verified")
        name = ans.get("name")
        name = _CTRL.sub("", name).strip()[:200] if isinstance(name, str) else ""
        ident = {"state": "VERIFIED", "orcid": orcid.upper(), "name": name, "method": "orcid_oauth",
                 "client_id": s["client_id"], "scope": "/authenticate",
                 "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        _atomic_write(self.identity_path, ident)           # the access token in `ans` is dropped here: never stored, never logged
        return ident

    # ── the verified identity ────────────────────────────────────────────────────────────────────────────────────
    def identity(self, profile_orcid: str = "") -> dict:
        """The verified identity (or ``{"state": "NONE"}``) and whether it matches the iD typed into the profile."""
        d = _read(self.identity_path)
        if d.get("state") != "VERIFIED" or not orcid_ok(str(d.get("orcid", ""))):
            return {"state": "NONE", "profile_orcid": profile_orcid, "matches_profile": False}
        d["profile_orcid"] = profile_orcid
        d["matches_profile"] = (not profile_orcid) or profile_orcid.upper() == d["orcid"]
        return d

    def clear_identity(self):
        try:
            os.remove(self.identity_path)
        except OSError:
            pass
