"""Devices: one account, many devices, each with its own long-lived credential and its own QR code (Cody 2026-11-29).

Model
- The machine running the daemon is the ``host`` device. It is trusted by holding the daemon token file (``--token-file``), and is recorded in ``this_device.json``.
- Another device joins with an **invite**: a one-time code (128 bits, valid ten minutes, used once, kept in memory only) shown as a QR code by an already-trusted
  device. The code is the fragment of a URL (``<address>/#enroll=<code>&daemon=<id>``), so it never reaches a server log.
- The new device exchanges the code for its **own device credential**: a 256-bit random token, shown to that device once. The daemon keeps only its SHA-256, never the
  token, so a copy of the daemon's files cannot be used to sign in as a device. The credential is long-lived until revoked.
- A new device is ``pending`` and works only after an already-trusted device **approves** it (the approval screen names the device and where the request came from).
- Every device can issue its own invites (the QR of that device), recorded as ``introduced_by``: who vouched for whom is part of the record. Revoking one device leaves the
  others alone; a revoked or denied device's credential stops working at once.
- Nothing here carries a password, the daemon token, or an ORCID secret. Public-address detection is a separate, explicit action (:func:`detect_public_ip`).
"""
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import unicodedata
import urllib.request

import segno

INVITE_TTL_S = 600
MAX_INVITES = 8
MAX_PENDING = 10
MAX_DEVICES = 64
ENROLL_FAILS_PER_MIN = 10
KINDS = ("browser", "phone", "desktop", "daemon")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 address-check"
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_ID = re.compile(r"^[a-z0-9]{6,32}$")


class DeviceError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def clean_name(name, default="") -> str:
    if name is None or name == "":
        name = default
    if not isinstance(name, str):
        raise DeviceError("a device name is required")
    name = _CTRL.sub("", unicodedata.normalize("NFC", name)).strip()
    if not 1 <= len(name) <= 60:
        raise DeviceError("a device name is 1 to 60 characters")
    return name


def clean_base(url) -> str:
    """The address the page is reached at, as the QR will carry it (http(s), no fragment, no spaces)."""
    if not isinstance(url, str) or not url.strip():
        return ""
    u = url.strip()
    if len(u) > 200 or re.search(r"\s", u) or "#" in u or not re.match(r"^https?://[^/\s]+(/[^\s#]*)?$", u):
        raise DeviceError("an address looks like https://example.org/PTorrent/ (no spaces, no #fragment)")
    return u


class Devices:
    def __init__(self, engine_dir: str, host_name: str = "", clock=time.time):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "profile")
        self.path = os.path.join(self.dir, "devices.json")
        self.this_path = os.path.join(self.dir, "this_device.json")
        self.clock = clock
        self._lock = threading.Lock()
        self._invites = {}                      # sha256(code) -> {by, name, exp}; memory only: a restart voids pending invites
        self._fails = []                        # times of recent failed enrolments
        self._seen_flush = 0.0
        st = self._read()
        changed = False
        if not st["daemon_id"]:
            st["daemon_id"] = secrets.token_hex(8); changed = True
        if "host" not in st["devices"]:
            st["devices"]["host"] = {"id": "host", "name": clean_name(host_name or socket.gethostname() or "this machine"), "kind": "daemon", "status": "active",
                                     "created": self._iso(), "approved_by": "", "introduced_by": "", "last_seen": self._iso(), "last_ip": "", "token_sha256": ""}
            changed = True
        if changed:
            self._write(st)
        self._write_this(st)

    # ── storage ──
    def _iso(self, t=None):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock() if t is None else t))

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        devs = d.get("devices") if isinstance(d.get("devices"), dict) else {}
        out = {}
        for k, v in devs.items():
            if isinstance(v, dict) and _ID.match(str(k)) or k == "host":
                out[str(k)] = {"id": str(k), "name": str(v.get("name", ""))[:60], "kind": v.get("kind") if v.get("kind") in KINDS else "browser",
                               "status": v.get("status") if v.get("status") in ("pending", "active", "revoked") else "revoked",
                               "created": str(v.get("created", "")), "approved_by": str(v.get("approved_by", "")), "introduced_by": str(v.get("introduced_by", "")),
                               "last_seen": str(v.get("last_seen", "")), "last_ip": str(v.get("last_ip", ""))[:64], "token_sha256": str(v.get("token_sha256", ""))}
        return {"daemon_id": d.get("daemon_id") if isinstance(d.get("daemon_id"), str) and re.fullmatch(r"[0-9a-f]{16}", d.get("daemon_id", "")) else "",
                "name": str(d.get("name", ""))[:60], "advertise": d.get("advertise") if isinstance(d.get("advertise"), str) else "", "devices": out,
                "primary": d.get("primary") if isinstance(d.get("primary"), str) and d.get("primary") in out and out[d["primary"]]["status"] == "active" else ""}

    def _write(self, st: dict):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=2, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def _write_this(self, st):
        """What an on-box client finds beside its configuration: who this device is, and which daemon it belongs to (no secret)."""
        h = st["devices"]["host"]
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"device_id": "host", "daemon_id": st["daemon_id"], "name": h["name"], "kind": h["kind"]}, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.this_path)

    @staticmethod
    def _view(d: dict) -> dict:
        return {k: v for k, v in d.items() if k != "token_sha256"}

    # ── listing ──
    def listing(self) -> dict:
        st = self._read()
        order = {"pending": 0, "active": 1, "revoked": 2}
        return {"daemon_id": st["daemon_id"], "advertise": st["advertise"], "primary": st["primary"],
                "devices": sorted((self._view(d) for d in st["devices"].values()), key=lambda d: (order[d["status"]], d["created"]))}

    def set_advertise(self, url) -> dict:
        st = self._read(); st["advertise"] = clean_base(url); self._write(st)
        return self.listing()

    def set_host_name(self, name) -> dict:
        st = self._read(); st["devices"]["host"]["name"] = clean_name(name); self._write(st); self._write_this(st)
        return self.listing()

    # ── invites (a QR code) ──
    def invite(self, by: str, base: str = "", name_hint: str = "") -> dict:
        st = self._read()
        d = st["devices"].get(by)
        if not d or d["status"] != "active":
            raise DeviceError("only a trusted device can issue an invite", 403)
        base = clean_base(st["advertise"] or base)
        if not base:
            raise DeviceError("no address to put in the QR code: set the advertised address first")
        hint = clean_name(name_hint, default="new device") if name_hint else ""
        now = self.clock()
        with self._lock:
            self._invites = {k: v for k, v in self._invites.items() if v["exp"] > now}
            if len(self._invites) >= MAX_INVITES:
                raise DeviceError("too many invites waiting; use or let them expire", 429)
            code = secrets.token_urlsafe(16)
            self._invites[_sha(code)] = {"by": by, "name": hint, "exp": now + INVITE_TTL_S}
        url = f"{base}#enroll={code}&daemon={st['daemon_id']}"
        return {"code": code, "url": url, "expires_in": INVITE_TTL_S, "issued_by": by, "svg": self.qr_svg(url)}

    @staticmethod
    def qr_svg(text: str) -> str:
        if not isinstance(text, str) or not text or len(text) > 700:
            raise DeviceError("nothing to encode")
        buf = io.BytesIO()
        segno.make(text, error="m").save(buf, kind="svg", scale=5, border=2, dark="#000", light="#fff", xmldecl=False, svgns=True)
        return buf.getvalue().decode("utf-8")

    # ── a new device presents the code (no session token: the code is the credential for this one step) ──
    def _too_many_fails(self):
        now = self.clock()
        self._fails = [t for t in self._fails if now - t < 60]
        return len(self._fails) >= ENROLL_FAILS_PER_MIN

    def enroll(self, code, name, kind="browser", ip="") -> dict:
        with self._lock:
            if self._too_many_fails():
                raise DeviceError("too many attempts; wait a minute", 429)
            inv = self._invites.pop(_sha(code), None) if isinstance(code, str) and 8 <= len(code) <= 64 else None     # used once, even when expired
            if not inv or inv["exp"] <= self.clock():
                self._fails.append(self.clock())
                raise DeviceError("this invite is unknown, used or expired: ask for a new QR code", 403)
        name = clean_name(name, default=inv["name"])
        kind = kind if kind in KINDS else "browser"
        st = self._read()
        if len(st["devices"]) >= MAX_DEVICES or sum(d["status"] == "pending" for d in st["devices"].values()) >= MAX_PENDING:
            raise DeviceError("too many devices or pending requests", 429)
        did = secrets.token_hex(6)
        token = secrets.token_urlsafe(32)
        st["devices"][did] = {"id": did, "name": name, "kind": kind, "status": "pending", "created": self._iso(), "approved_by": "", "introduced_by": inv["by"],
                              "last_seen": "", "last_ip": str(ip)[:64], "token_sha256": _sha(token)}
        self._write(st)
        return {"device_id": did, "token": token, "status": "pending", "daemon_id": st["daemon_id"]}       # the token is shown here once

    def enroll_status(self, device_id, token) -> dict:
        d = self._read()["devices"].get(device_id) if isinstance(device_id, str) else None
        ok = bool(d) and isinstance(token, str) and d["token_sha256"] and hmac.compare_digest(_sha(token), d["token_sha256"])
        if not ok:
            raise DeviceError("unknown device or wrong credential", 403)
        return {"device_id": device_id, "status": d["status"], "name": d["name"]}

    # ── a trusted device decides ──
    def _need_trusted(self, by):
        d = self._read()["devices"].get(by)
        if not d or d["status"] != "active":
            raise DeviceError("only a trusted device may do this", 403)

    def approve(self, device_id, by) -> dict:
        self._need_trusted(by)
        st = self._read(); d = st["devices"].get(device_id)
        if not d:
            raise DeviceError("no such device", 404)
        if d["status"] != "pending":
            raise DeviceError("that device is not waiting for approval", 409)
        if device_id == by:
            raise DeviceError("a device cannot approve itself", 403)
        d["status"] = "active"; d["approved_by"] = by
        self._write(st)
        return self.listing()

    def deny(self, device_id, by) -> dict:
        self._need_trusted(by)
        st = self._read(); d = st["devices"].get(device_id)
        if not d:
            raise DeviceError("no such device", 404)
        if d["status"] != "pending":
            raise DeviceError("only a waiting request can be denied (revoke an approved device)", 409)
        d["status"] = "revoked"; d["token_sha256"] = ""                     # kept as a record: failures and refusals stay
        self._write(st)
        return self.listing()

    def revoke(self, device_id, by) -> dict:
        self._need_trusted(by)
        if device_id == "host":
            raise DeviceError("the host device cannot be revoked", 409)
        st = self._read(); d = st["devices"].get(device_id)
        if not d:
            raise DeviceError("no such device", 404)
        d["status"] = "revoked"; d["token_sha256"] = ""
        self._write(st)
        return self.listing()

    def set_primary(self, device_id, by) -> dict:
        """The account's primary machine (the profile's checkbox): exactly one active device, or none (``""``). A revoked device is never primary."""
        self._need_trusted(by)
        st = self._read()
        if device_id:
            d = st["devices"].get(device_id)
            if not d:
                raise DeviceError("no such device", 404)
            if d["status"] != "active":
                raise DeviceError("only an approved device can be the primary machine", 409)
        st["primary"] = device_id or ""
        self._write(st)
        return self.listing()

    def rename(self, device_id, name, by) -> dict:
        self._need_trusted(by)
        st = self._read()
        if device_id not in st["devices"]:
            raise DeviceError("no such device", 404)
        st["devices"][device_id]["name"] = clean_name(name)
        self._write(st)
        return self.listing()

    # ── every request from a device ──
    def verify(self, token, ip=""):
        """The ACTIVE device this credential belongs to, or ``None``. Compared in constant time against every stored hash; last_seen is flushed at most once a minute."""
        if not isinstance(token, str) or not 20 <= len(token) <= 100:
            return None
        h = _sha(token)
        st = self._read()
        hit = None
        for d in st["devices"].values():
            if d["token_sha256"] and hmac.compare_digest(h, d["token_sha256"]) and d["status"] == "active":
                hit = d
        if hit and self.clock() - self._seen_flush > 60:
            self._seen_flush = self.clock()
            hit["last_seen"] = self._iso(); hit["last_ip"] = str(ip)[:64] or hit["last_ip"]
            self._write(st)
        return self._view(hit) if hit else None


# ── the address a device should use to reach this daemon (explicit, never automatic) ──
def lan_address() -> str:
    """This machine's LAN address: the source address the OS would use for an outside route (a UDP connect sends nothing)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def detect_public_ip(fetch=None, url="https://checkip.amazonaws.com") -> str:
    """Ask a public what-is-my-address service (Mozilla user agent). One request, only when the user asks. ``fetch`` is injectable for tests."""
    def _get(u):
        req = urllib.request.Request(u, headers={"User-Agent": USER_AGENT, "Accept": "text/plain"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.read(100).decode("ascii", "replace")
    try:
        ip = ipaddress.ip_address((fetch or _get)(url).strip())
    except (OSError, ValueError) as e:
        raise DeviceError(f"could not find the public address ({type(e).__name__})", 502)
    if ip.is_private or ip.is_loopback or ip.is_link_local:
        raise DeviceError("the service answered a private address: this machine is probably behind another router layer", 502)
    return str(ip)
