"""The new-user setup wizard, server side (Cody 2026-11-29). The wizard page itself is site/js/app.js (PAGES.wizard); this module gives it what only the daemon can see.

- ``tailscale_status()``: is Tailscale installed here, is it running, this machine's tailnet address and name, and the other devices on the tailnet. Read-only: it runs
  ``tailscale status --json`` and nothing else. Installing Tailscale is a system change: the wizard shows the commands for the user's platform and never runs them.
- ``tailscale_ping(target)``: ``tailscale ping`` to a device name or address (the target is validated, no shell).
- ``probe(address)``: does a PTorrent page answer at this address (the primary machine)? The daemon fetches the page on the user's behalf, so the address is restricted to the places a
  user's own devices live (loopback, private LAN, the Tailscale 100.64.0.0/10 range, tailnet names): never an arbitrary address on the internet.
- ``WizardState``: which path the user chose (``primary`` or ``secondary``, "I already have a primary machine") and when they finished; ``<engine>/profile/wizard.json``, mode 600, no secrets.
"""
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 setup-wizard"
_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,200}[A-Za-z0-9])?$")
TAILNET = ipaddress.ip_network("100.64.0.0/10")
TAILNET6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


class WizardError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _run(cmd, runner=None, timeout=15):
    if runner:
        return runner(cmd)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    return p.returncode, p.stdout, p.stderr


def system_info() -> dict:
    return {"os": platform.system(), "release": platform.release(), "machine": platform.machine(), "hostname": socket.gethostname(),
            "distro": _distro()}


def _distro() -> str:
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            kv = dict(l.strip().split("=", 1) for l in f if "=" in l)
        return kv.get("PRETTY_NAME", "").strip('"')
    except OSError:
        return ""


def tailscale_status(runner=None, which=shutil.which) -> dict:
    """``{installed, state, running, self:{name, ip4, ip6}, peers:[{name, ip4, online, os}]}``. Never raises."""
    if not which("tailscale"):
        return {"installed": False, "state": "NotInstalled", "running": False, "self": None, "peers": []}
    try:
        rc, out, err = _run(["tailscale", "status", "--json"], runner)
        d = json.loads(out) if out.strip() else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"installed": True, "state": "Unknown", "running": False, "self": None, "peers": []}

    def ips(x):
        addrs = x.get("TailscaleIPs") or []                  # tailscaled that has not finished starting reports "TailscaleIPs": null (crashed the daemon at boot, 2026-12-12)
        v4 = next((i for i in addrs if ":" not in i), "")
        v6 = next((i for i in addrs if ":" in i), "")
        return v4, v6
    me = d.get("Self") or {}
    v4, v6 = ips(me)
    peers = []
    for p in (d.get("Peer") or {}).values():
        a, _ = ips(p)
        peers.append({"name": (p.get("DNSName") or p.get("HostName") or "").rstrip("."), "short": p.get("HostName", ""), "ip4": a, "online": bool(p.get("Online")), "os": p.get("OS", "")})
    state = d.get("BackendState", "Unknown")
    return {"installed": True, "state": state, "running": state == "Running",
            "self": {"name": (me.get("DNSName") or me.get("HostName") or "").rstrip("."), "short": me.get("HostName", ""), "ip4": v4, "ip6": v6} if me else None,
            "peers": sorted(peers, key=lambda p: (not p["online"], p["short"].lower()))}


def valid_target(t) -> str:
    if not isinstance(t, str):
        raise WizardError("a device name or address is required")
    t = t.strip()
    try:
        ipaddress.ip_address(t)
        return t
    except ValueError:
        pass
    if not _HOST.match(t) or t.startswith("-"):
        raise WizardError("that is not a device name or address")
    return t


def tailscale_ping(target, runner=None, which=shutil.which) -> dict:
    t = valid_target(target)
    if not which("tailscale"):
        raise WizardError("Tailscale is not installed on this machine", 409)
    try:
        rc, out, err = _run(["tailscale", "ping", "-c", "3", "--timeout", "4s", t], runner, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise WizardError("the ping did not finish", 504)
    lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
    pongs = [l for l in lines if l.startswith("pong")]
    ms = [float(m.group(1)) for l in pongs for m in [re.search(r"in ([\d.]+)ms", l)] if m]
    return {"target": t, "ok": bool(pongs), "pongs": len(pongs), "best_ms": min(ms) if ms else None,
            "path": ("direct" if any("DERP" not in l for l in pongs) else "relay") if pongs else "", "detail": (lines[-1] if lines else (err or "").strip())[:200]}


def _allowed_ip(ip) -> bool:
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:                     # 169.254.169.254 (cloud metadata) and friends: never
        return False
    return bool(ip.is_loopback or ip.is_private or ip in TAILNET or ip in TAILNET6)


def check_address(address, resolver=socket.getaddrinfo) -> str:
    """Normalise ``address`` to ``scheme://host[:port]/path/`` and refuse anything that is not one of the user's own places."""
    if not isinstance(address, str) or not address.strip() or len(address) > 300:
        raise WizardError("an address is required")
    a = address.strip()
    if "://" not in a:
        a = "http://" + a
    u = urllib.parse.urlsplit(a)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.fragment:
        raise WizardError("an address looks like http://100.x.y.z:8801/ or https://name.tailnet.ts.net/PTorrent/")
    host = u.hostname
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        if not _HOST.match(host):
            raise WizardError("that is not a device name or address")
        try:
            ips = [ipaddress.ip_address(x[4][0].split("%")[0]) for x in resolver(host, None)]
        except OSError:
            raise WizardError(f"cannot find {host}: is Tailscale connected on this machine?", 404)
    if not ips or not all(_allowed_ip(i) for i in ips):
        raise WizardError("only your own devices can be checked here: a loopback, local network or Tailscale (100.x) address, or a tailnet name", 403)
    path = u.path if u.path.endswith("/") else u.path + "/"
    return urllib.parse.urlunsplit((u.scheme, u.netloc, path, "", ""))


def probe(address, fetch=None, resolver=socket.getaddrinfo) -> dict:
    """Does a PTorrent page answer at ``address``? One GET of the page (no token, no data sent)."""
    base = check_address(address, resolver)

    def _get(url):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.read(60_000).decode("utf-8", "replace")
    try:
        code, body = (fetch or _get)(base)
    except urllib.error.HTTPError as e:
        return {"address": base, "reachable": True, "ptorrent": False, "detail": f"answered HTTP {e.code}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"address": base, "reachable": False, "ptorrent": False, "detail": f"no answer ({getattr(e, 'reason', type(e).__name__)})"}
    is_pt = bool(re.search(r"<title>\s*PTorrent", body, re.I))
    return {"address": base, "reachable": True, "ptorrent": is_pt, "detail": "a PTorrent page answered" if is_pt else f"something answered (HTTP {code}) but it is not PTorrent"}


class WizardState:
    def __init__(self, engine_dir: str):
        self.path = os.path.join(os.path.expanduser(engine_dir), "profile", "wizard.json")

    def read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        return {"completed": d.get("completed") is True, "role": d.get("role") if d.get("role") in ("primary", "secondary") else "",
                "finished": str(d.get("finished", "")), "primary_address": str(d.get("primary_address", ""))[:300], "skipped": d.get("skipped") is True}

    def finish(self, role, primary_address="", skipped=False) -> dict:
        if role not in ("primary", "secondary"):
            raise WizardError("role is 'primary' or 'secondary'")
        addr = check_address(primary_address) if (role == "secondary" and primary_address) else ""
        d = {"completed": not skipped, "skipped": bool(skipped), "role": role, "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "primary_address": addr}
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        return self.read()

    def reset(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


class NetworkSettings:
    """Whether this daemon also answers on this machine's Tailscale address (so the user's other devices can reach it). Off until the user turns it on in the wizard;
    it never listens on the LAN or the open internet: only on the Tailscale 100.x address, and every request still needs a session token or a device credential."""
    def __init__(self, engine_dir: str):
        self.path = os.path.join(os.path.expanduser(engine_dir), "profile", "network.json")

    def read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        return {"listen_tailscale": isinstance(d, dict) and d.get("listen_tailscale") is True}

    def set_listen(self, on: bool) -> dict:
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"listen_tailscale": bool(on), "changed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        return self.read()


LISTENING = []          # addresses (host:port) the running daemon answers on besides 127.0.0.1; filled by listen_on_tailnet


def tailnet_address(status=None):
    """The Tailscale IPv4 and names of this machine if Tailscale is running, else ``None``."""
    st = status if status is not None else tailscale_status()
    me = st.get("self") if st.get("running") else None
    if not me or not me.get("ip4"):
        return None
    try:
        if ipaddress.ip_address(me["ip4"]) not in TAILNET:
            return None
    except ValueError:
        return None
    return {"ip4": me["ip4"], "names": [n for n in {me.get("name", ""), me.get("short", "")} if n]}


def listen_on_tailnet(engine_dir, port, threads, allowed, status=None, server_factory=None) -> str:
    """At daemon start: if the user turned it on and Tailscale is running, also listen on the Tailscale address and allow that page origin. Returns ``""`` or ``host:port``."""
    if not NetworkSettings(engine_dir).read()["listen_tailscale"]:
        return ""
    t = tailnet_address(status)
    if not t:
        return ""
    import cherrypy
    from cherrypy import _cpserver
    srv = (server_factory or _cpserver.Server)()
    srv.socket_host, srv.socket_port, srv.thread_pool = t["ip4"], port, threads
    srv.subscribe()
    srv.start()
    for host in [t["ip4"]] + t["names"]:
        o = f"http://{host}:{port}"
        if o not in allowed:
            allowed.append(o)
    addr = f"{t['ip4']}:{port}"
    LISTENING.append(addr)
    return addr
