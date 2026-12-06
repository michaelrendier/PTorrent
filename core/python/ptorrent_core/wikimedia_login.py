"""Wikimedia login for a higher API rate limit (2026-12-06).  OFF by default.

Wikimedia's rate-limit page (mediawiki.org/wiki/Wikimedia_APIs/Rate_limits, read 2026-12-05; "new in 2026 and subject to change") gives each client class a limit per minute:
unidentified 10, compliant User-Agent only 200, authenticated new editors 200, established editors 2000, bot-flagged accounts exempt.  Its advice: when using OAuth, use short-lived
tokens (OAuth 2 client credentials); if you cannot, make sure the client keeps the cookies the server sets.  So there are two methods, in this order of preference:

  oauth2        client id + client secret of an OAuth 2 consumer you registered; the secret is traded for a short-lived Bearer token (``TOKEN_URL``), renewed before it ends.
  bot_password  ``Name@botname`` + a password made at Special:BotPasswords; logged in with action=login (token first), the session cookies kept and sent back.

Nothing here logs in unless ``enabled`` is true, and credentials are sent ONLY to Wikipedia (useragent.is_wikipedia) API addresses (API_PATHS) over https.  The file ``wikimedia_login.json`` is mode 0600 beside the
profile, never in a repository, never returned by ``view()`` (the secret shows only as set / not set), never written to the custody chain.  Wikimedia asks for at most 3 requests at once.
Whether client credentials work for a given consumer is not settled in the documentation: ``test()`` tries it for real and reports the answer, so nobody has to guess.
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import useragent

FILE = "wikimedia_login.json"
TOKEN_URL = "https://meta.wikimedia.org/w/rest.php/oauth2/access_token"
API_URL = "https://en.wikipedia.org/w/api.php"
API_PATHS = ("/w/api.php", "/w/rest.php", "/api/rest_v1/")          # where a login is understood; never on article pages
METHODS = ("oauth2", "bot_password")
PROJECT = "en.wikipedia.org"          # the wiki a consumer was registered for ("*" = all); the login is offered nowhere else
_ID = re.compile(r"^[0-9a-f]{16,64}$", re.I)
_SECRET = re.compile(r"^[0-9a-zA-Z]{16,128}$")
_BOT_USER = re.compile(r"^[^@\s|]{1,85}@[^@\s|]{1,50}$")
_BOT_PASS = re.compile(r"^\S{16,128}$")


class LoginError(ValueError):
    """Refused or failed; the message is safe to show (it never contains a secret)."""


def explanation() -> dict:
    """The text the settings page shows (one place, so the curses and Android skins can say the same)."""
    return {
        "scope": "The login is used for the API addresses of the project your consumer was registered for, and nowhere else: ordinary article pages refuse it.",
        "why": "A Wikipedia request with no identification is allowed about 10 a minute; one with a compliant User-Agent about 200; a logged-in established editor about 2,000; "
               "a bot-flagged account is exempt (Wikimedia's own table, new in 2026 and subject to change).  Signing in lets PTorrent's Wikipedia downloads run in the faster class.",
        "which": "Prefer OAuth 2 (Wikipedia's own page says OAuth is more secure and should be preferred whenever the program supports it): register an owner-only consumer at meta.wikimedia.org "
                 "(Special:OAuthConsumerRegistration) and paste its client id and secret.  Only if you cannot, use a bot password: open Special:BotPasswords yourself, in your browser, "
                 "give it the 'basic' grant, and paste Name@botname and the password.",
        "account": "Which account counts: the limit follows the account that signs in.  A brand-new separate bot account is a new editor (about 200 a minute, the same as a compliant User-Agent alone); "
                   "the 2,000 class is for established editors; bot-flagged accounts are exempt.  Wikipedia's bot-password page asks you to create one while signed in to the bot's own account, not the owner's.  Choosing is yours.",
        "more": "Wikimedia asks for at most 3 requests at once and for a User-Agent with contact details.  Higher limits for a community project: ask for the bot flag.",
        "source": "https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits",
    }


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: str, doc: dict) -> None:
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(json.dumps(doc, indent=2).encode("utf-8"))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _post(url: str, data: dict, opener=None, timeout: float = 20.0) -> dict:
    """POST form data and decode the JSON answer.  Tests replace this; nothing else here touches the network."""
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"User-Agent": useragent.wikipedia(url), "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with (opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)) as r:
            return json.loads(r.read(200_000))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read(20_000))
        except ValueError:
            body = {}
        raise LoginError(f"Wikimedia refused: HTTP {e.code} {str(body.get('error') or body.get('message') or '')[:80]}".strip()) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise LoginError(f"Wikimedia unreachable or answered nonsense: {type(e).__name__}") from None


class WikimediaLogin:
    def __init__(self, base_dir: str, post=None, clock=time.time):
        self.path = os.path.join(os.path.expanduser(base_dir), FILE)
        self._injected = post                    # tests; otherwise the module's _post is looked up at call time (tests may replace it)
        self._clock = clock
        self._lock = threading.Lock()
        self._token = None                       # (bearer, expiry)  oauth2
        self._jar = None                         # cookie jar        bot_password
        self._opener = None

    def _send(self, url, data, opener=None):
        return (self._injected or _post)(url, data, opener=opener)

    # ── settings ─────────────────────────────────────────────────────────────
    def view(self) -> dict:
        s = _read(self.path)
        return {"enabled": bool(s.get("enabled")), "method": s.get("method") or "oauth2", "client_id": s.get("client_id", ""), "secret_set": bool(s.get("client_secret")),
                "project": s.get("project") or PROJECT, "bot_user": s.get("bot_user", ""), "bot_password_set": bool(s.get("bot_password")), "explanation": explanation()}

    def save(self, doc: dict) -> dict:
        if not isinstance(doc, dict):
            raise LoginError("settings: an object expected")
        cur = _read(self.path)
        method = str(doc.get("method") or cur.get("method") or "oauth2")
        if method not in METHODS:
            raise LoginError("method: oauth2 or bot_password")
        cid, sec = str(doc.get("client_id") or "").strip(), str(doc.get("client_secret") or "").strip()
        bu, bp = str(doc.get("bot_user") or "").strip(), str(doc.get("bot_password") or "").strip()
        if cid and not _ID.match(cid):
            raise LoginError("client id: 16 to 64 hexadecimal characters, as Wikimedia shows it")
        if sec and not _SECRET.match(sec):
            raise LoginError("client secret: 16 to 128 letters and digits")
        if bu and not _BOT_USER.match(bu):
            raise LoginError("bot user: the form is Name@botname")
        if bp and not _BOT_PASS.match(bp):
            raise LoginError("bot password: 16 to 128 characters with no spaces")
        out = {"method": method, "client_id": cid or cur.get("client_id", ""), "client_secret": sec or cur.get("client_secret", ""),
               "bot_user": bu or cur.get("bot_user", ""), "bot_password": bp or cur.get("bot_password", "")}      # a blank secret keeps the stored one
        project = str(doc.get("project") or cur.get("project") or PROJECT).strip().lower()
        if project != "*" and not re.fullmatch(r"([a-z0-9-]+\.)?wikipedia\.org", project):
            raise LoginError("project: a Wikipedia host such as en.wikipedia.org, or * for all")
        out["project"] = project
        enabled = bool(doc.get("enabled", cur.get("enabled", False)))
        if enabled and not ((method == "oauth2" and out["client_id"] and out["client_secret"]) or (method == "bot_password" and out["bot_user"] and out["bot_password"])):
            raise LoginError("switching on needs the credentials for the chosen method")
        out["enabled"] = enabled
        with self._lock:
            _write(self.path, out)
            self._token = self._jar = self._opener = None                # a changed setting forgets every session
        return self.view()

    def forget(self) -> None:
        with self._lock:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self._token = self._jar = self._opener = None

    # ── use ──────────────────────────────────────────────────────────────────
    def _s(self) -> dict:
        return _read(self.path)

    def active(self, url: str) -> bool:
        # API addresses only.  FAILED 2026-12-06: the first version sent the Bearer token with every Wikipedia request; an ordinary article page (/wiki/Steiner_chain)
        # then answered 400 Bad Request (200 without the token), so every page download would have failed with sign-in on.
        s, u = self._s(), urllib.parse.urlsplit(url)
        project = s.get("project") or PROJECT
        return (bool(s.get("enabled")) and url.startswith("https://") and useragent.is_wikipedia(url)
                and project in ("*", (u.hostname or "").lower()) and u.path.startswith(API_PATHS))

    def _bearer(self, s: dict) -> str:
        now = self._clock()
        with self._lock:
            if self._token and self._token[1] - 30 > now:
                return self._token[0]
        d = self._send(TOKEN_URL, {"grant_type": "client_credentials", "client_id": s["client_id"], "client_secret": s["client_secret"]})
        tok = d.get("access_token")
        if not tok:
            raise LoginError("Wikimedia gave no access token for this client id and secret")
        with self._lock:
            self._token = (tok, now + float(d.get("expires_in") or 3600))
        return tok

    def _login_cookies(self, s: dict):
        with self._lock:
            if self._opener is not None:
                return self._opener
            jar = http.cookiejar.CookieJar()
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        t = self._send(API_URL, {"action": "query", "meta": "tokens", "type": "login", "format": "json"}, opener=op)
        lt = (((t.get("query") or {}).get("tokens") or {}).get("logintoken"))
        if not lt:
            raise LoginError("Wikimedia gave no login token")
        r = self._send(API_URL, {"action": "login", "lgname": s["bot_user"], "lgpassword": s["bot_password"], "lgtoken": lt, "format": "json"}, opener=op)
        if (r.get("login") or {}).get("result") != "Success":
            raise LoginError(f"login refused: {(r.get('login') or {}).get('result', 'no answer')}")
        with self._lock:
            self._jar, self._opener = jar, op
        return op

    def headers_for(self, url: str) -> dict:
        """Extra request headers for ``url``: the Bearer token for oauth2 on Wikipedia hosts when switched on, else nothing."""
        s = self._s()
        if not self.active(url) or s.get("method") != "oauth2":
            return {}
        return {"Authorization": f"Bearer {self._bearer(s)}"}

    def opener_for(self, url: str):
        """A urllib opener that keeps the session cookies (bot_password), or None."""
        s = self._s()
        if not self.active(url) or s.get("method") != "bot_password":
            return None
        return self._login_cookies(s)

    def test(self) -> dict:
        """Try the stored credentials for real (the only call that logs in on request).  Never returns a secret."""
        s = self._s()
        if not s:
            raise LoginError("nothing saved yet")
        try:
            if s.get("method") == "oauth2":
                self._bearer(s)
                return {"ok": True, "method": "oauth2", "note": "Wikimedia issued a short-lived token for this client."}
            self._login_cookies(s)
            return {"ok": True, "method": "bot_password", "note": "login succeeded; the session cookies are kept and sent back."}
        except LoginError as e:
            return {"ok": False, "method": s.get("method"), "error": str(e)}
