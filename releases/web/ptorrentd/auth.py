"""Who may call the daemon: a per-run session token and an Origin allowlist.

A daemon on 127.0.0.1 is reachable by every page the user has open, so every request must carry the token printed at
start-up, and a cross-origin request is answered only for the origins listed here.
"""
import hmac
import os
import re
import secrets
import stat

DEFAULT_ALLOWED_ORIGINS = ("https://michaelrendier.github.io",)
TOKEN_HEADER = "X-PTorrent-Token"


def new_token() -> str:
    """Return a fresh session token (32 random bytes, URL-safe)."""
    return secrets.token_urlsafe(32)


def persistent_token(path: str) -> str:
    """The token kept in ``path`` across restarts (``--keep-token``): reused only if the file is ours, mode 0600 or tighter, and holds a well-formed token
    (43 URL-safe characters, as :func:`new_token` makes); anything else is replaced by a fresh one, so a planted or damaged file is never trusted."""
    path = os.path.expanduser(path)
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not (st.st_mode & 0o077):
            with open(path, encoding="ascii") as f:
                t = f.read(200).strip()
            if re.fullmatch(r"[A-Za-z0-9_-]{43}", t):
                return t
    except (OSError, UnicodeDecodeError):
        pass
    return new_token()


def token_ok(given, expected: str) -> bool:
    """Compare a presented token with the session token in constant time.

    :param given: the token from the request header or query (may be ``None``)
    :param expected: the session token
    :returns: ``True`` only for an exact match
    """
    return isinstance(given, str) and hmac.compare_digest(given.encode(), expected.encode())


def origin_ok(origin, own_origin: str, allowed=DEFAULT_ALLOWED_ORIGINS) -> bool:
    """Decide whether a request's ``Origin`` header may reach the API.

    A missing Origin (curl, the urllib tests, a same-origin GET) is allowed: the token still guards it.

    :param origin: the ``Origin`` header value, or ``None``
    :param own_origin: ``http://127.0.0.1:<port>``, the daemon's own origin
    :param allowed: further origins that may call cross-origin (exact match, no wildcards)
    """
    if origin is None:
        return True
    return origin == own_origin or origin in allowed
