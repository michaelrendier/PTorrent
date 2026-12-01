"""A daemon's reachable address, as a researcher types it: ``ip:port``, ``host:port`` or a full ``http(s)://host[:port][/prefix]`` (Cody 2026-12-01: "if the user has an ip:port they can use that;
if they have to use a holepunch, set up tailscale and connect, and use those ip:port addresses"). Normalised to ``scheme://host[:port][/prefix]``; a bare ``host`` or ``host:port`` is http
and, with no port, 8801 (the daemon's default). Never userinfo, query or fragment (an address is where to knock, not a place to hide a credential)."""
from urllib.parse import urlsplit

DEFAULT_PORT = 8801


class AddressError(ValueError):
    pass


def normalize_address(text) -> str:
    s = text.strip() if isinstance(text, str) else ""
    if not s or len(s) > 300 or any(c in s for c in " \t\r\n\0\\"):
        raise AddressError("an address like 100.64.0.5:8801 or https://my-machine.example.ts.net is required")
    bare = "://" not in s
    try:
        u = urlsplit(("http://" + s) if bare else s)
        port = u.port
    except ValueError:
        raise AddressError(f"{s!r} is not a valid address")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise AddressError("the address must be http:// or https:// (or just host:port)")
    if u.username is not None or u.password is not None or u.query or u.fragment:
        raise AddressError("the address cannot contain a user name, password, query or #fragment")
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    if port is None and bare:
        port = DEFAULT_PORT
    return f"{u.scheme}://{host}" + (f":{port}" if port else "") + u.path.rstrip("/")
