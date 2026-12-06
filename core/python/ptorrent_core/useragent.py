"""The PTorrent User-Agent and the Wikipedia User-Agent Protocol (2026-12-05).

Wikimedia's policy (foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) asks every automated client for
``clientname/version (contact information) library/version`` and says not to copy a browser's string.  A compliant header is what
puts a client in the faster rate class; a non-compliant one may be blocked.  Everywhere else PTorrent keeps the Mozilla-style string
the project has always sent, so the choice is made per host, and only Wikipedia gets the protocol string: ``for_url(url, default)``.

The contact is the public project address by default.  A person's mailbox goes into the header only when ALL of these hold (Cody 2026-12-05):
the settings file ``~/.ptorrent/useragent.json`` (``PTOL_UA_SETTINGS`` overrides the path; never in the repository) holds an address, ``share_email``
is true (default FALSE), a reason is written down, and the host is in ``share_sites``.  Purpose: a better rate class on sites whose policy rewards a
contact.  ``PTOL_UA_CONTACT`` still replaces the project address.

``PROTOCOL`` also records the rest of the protocol (series not parallel, a pause between requests, ``maxlag=5``, honour Retry-After),
which the client code reads from here so there is one place that says it.
"""
from __future__ import annotations

import json
import os
import platform
import re
from urllib.parse import urlsplit


CLIENT = "PTorrent"
PROJECT_URL = "https://github.com/michaelrendier/PTorrent"
PURPOSE = "non-commercial research reading list"
MOZILLA = "Mozilla/5.0 (X11; Linux x86_64)"

# Only Wikipedia (Cody 2026-12-05): a host matches when it equals an entry or ends with "." + entry.  Other Wikimedia projects are NOT matched.
WIKIPEDIA_DOMAINS = ("wikipedia.org",)

PROTOCOL = {"parallel": 1, "min_gap_seconds": 5.0, "maxlag": 5, "honour_retry_after": True, "retry_backoff": "exponential", "browser_ua": False}


def _version() -> str:
    from . import __version__          # imported late: the package imports this module while it is still loading
    return __version__


DEFAULTS = {"email": "", "share_email": False, "share_sites": [], "reason": ""}
_EMAIL = re.compile(r"^[^@\s<>()]+@[^@\s<>()]+\.[^@\s<>()]+$")


def settings_path() -> str:
    return os.environ.get("PTOL_UA_SETTINGS") or os.path.join(os.path.expanduser("~"), ".ptorrent", "useragent.json")


def settings() -> dict:
    """The stored choice; every missing or damaged field falls back to the default (sharing OFF)."""
    out = dict(DEFAULTS)
    try:
        with open(settings_path(), encoding="utf-8") as f:
            d = json.load(f)
        for k in DEFAULTS:
            if k in d and isinstance(d[k], type(DEFAULTS[k])):
                out[k] = d[k]
    except (OSError, ValueError):
        pass
    return out


def save_settings(email: str, share_email: bool, share_sites: list, reason: str) -> dict:
    """Write the choice (mode 0600).  Switching sharing ON needs a valid address, a written reason and at least one site."""
    email, reason = email.strip(), reason.strip()
    sites = sorted({x.strip().lower().lstrip(".") for x in share_sites if x.strip()})
    if email and not _EMAIL.match(email):
        raise ValueError("not an email address")
    if share_email and not (email and reason and sites):
        raise ValueError("sharing an address needs the address, a reason and at least one site")
    d = {"email": email, "share_email": bool(share_email), "share_sites": sites, "reason": reason}
    path = settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return d


def _host_in(url: str, domains) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


PLACEHOLDER = "{EMAIL}"


def shares_email(url: str) -> bool:
    """True only for a real address: the untouched placeholder {EMAIL} never counts."""
    s = settings()
    return bool(s["share_email"] and _EMAIL.match(s["email"]) and s["reason"] and _host_in(url, s["share_sites"]))


def contact(url: str = "") -> str:
    base = os.environ.get("PTOL_UA_CONTACT", "").strip() or PROJECT_URL
    return f"{base}; {settings()['email']}" if url and shares_email(url) else base


def library() -> str:
    return f"python-urllib/{platform.python_version()}"


def wikipedia(url: str = "") -> str:
    """clientname/version (contact; purpose) library/version  (``url`` lets a site the user opted in carry the mail address)"""
    return f"{CLIENT}/{_version()} ({contact(url)}; {PURPOSE}) {library()}"


def template() -> str:
    """What a Wikipedia request looks like once the address is filled in and sharing is switched on."""
    return f"{CLIENT}/{_version()} ({PROJECT_URL}; {PLACEHOLDER}; {PURPOSE}) {library()}"


def general(url: str = "") -> str:
    """The Mozilla-style string sent to every host that has no published policy of its own."""
    return f"{MOZILLA} {CLIENT}/{_version()} ({PURPOSE}; contact via {contact(url)})"


def is_wikipedia(url: str) -> bool:
    return _host_in(url, WIKIPEDIA_DOMAINS)


def for_url(url: str, default: str | None = None) -> str:
    """The header to send to this address.  Wikipedia hosts always get the protocol string, whatever the caller passed."""
    if is_wikipedia(url):
        return wikipedia(url)
    return default if default else general(url)


def compliant(ua: str) -> bool:
    """True when ``ua`` is clientname/version (contact) ... and is not a browser string."""
    return bool(re.match(r"^[A-Za-z][\w.-]*/[\w.+-]+ \([^)]*(?:https?://|@|User:)[^)]*\)", ua)) and not ua.startswith("Mozilla/")
