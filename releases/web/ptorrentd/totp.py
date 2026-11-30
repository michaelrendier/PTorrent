"""Six-digit authenticator codes (RFC 6238 TOTP, the kind Google Authenticator keeps): a second factor for joining PTorrent.

Cody 2026-11-29: PTorrent shows a QR code, he adds it to Google Authenticator, and from then on a new device must also give the current six digits. The factors
for a new device are then: the one-time invite code (something it was given), the six digits (something only the owner's authenticator knows), and the approval of an
already trusted device.

- The secret is 160 random bits, shown once as a QR code / text for the authenticator, kept in ``<engine>/profile/totp.json`` (mode 600). It must be kept in the clear: the daemon
  has to compute the same digits to check them. Setup is not active until the owner types one valid code (so a mistyped scan cannot lock anyone out).
- SHA-1, 6 digits, 30 seconds: what Google Authenticator and every other authenticator support. A code is accepted for the current step and one step either side (clock drift), and
  **a code is accepted once**: a second use of the same or an earlier step is refused (replay).
- Eight single-use **recovery codes** are made at activation and shown once; only their SHA-256 is kept. They work in place of the six digits (a lost phone must not lock the owner out).
- Guessing is limited: five wrong tries in a minute locks checking for a minute.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import tempfile
import threading
import time
import urllib.parse

STEP = 30
DIGITS = 6
WINDOW = 1
MAX_FAILS = 5
LOCK_S = 60


class TotpError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def hotp(secret: bytes, counter: int, digits: int = DIGITS) -> str:
    mac = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    n = (struct.unpack(">I", mac[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(n).zfill(digits)


def uri(secret_b32: str, account: str, issuer: str = "PTorrent") -> str:
    label = urllib.parse.quote(f"{issuer}:{account}", safe="")
    q = urllib.parse.urlencode({"secret": secret_b32, "issuer": issuer, "algorithm": "SHA1", "digits": DIGITS, "period": STEP})
    return f"otpauth://totp/{label}?{q}"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Totp:
    def __init__(self, engine_dir: str, clock=time.time):
        self.path = os.path.join(os.path.expanduser(engine_dir), "profile", "totp.json")
        self.clock = clock
        self._lock = threading.Lock()
        self._fails = []

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        return {"secret": d.get("secret") if isinstance(d.get("secret"), str) else "", "enabled": d.get("enabled") is True,
                "last_counter": d.get("last_counter") if isinstance(d.get("last_counter"), int) else -1,
                "recovery": [x for x in d.get("recovery", []) if isinstance(x, str)] if isinstance(d.get("recovery"), list) else [],
                "created": str(d.get("created", ""))}

    def _write(self, d: dict):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    @property
    def enabled(self) -> bool:
        return self._read()["enabled"]

    def status(self) -> dict:
        d = self._read()
        return {"enabled": d["enabled"], "pending": bool(d["secret"]) and not d["enabled"], "recovery_left": len(d["recovery"]) if d["enabled"] else 0}

    def _locked(self):
        now = self.clock()
        self._fails = [t for t in self._fails if now - t < LOCK_S]
        return len(self._fails) >= MAX_FAILS

    def _check(self, d: dict, code, consume=True) -> bool:
        """True if ``code`` is a current six-digit code not used before, or an unused recovery code. Caller holds the lock."""
        if not isinstance(code, str):
            return False
        c = code.strip().replace(" ", "")
        if d["secret"] and c.isdigit() and len(c) == DIGITS:
            key = base64.b32decode(d["secret"])
            now = int(self.clock() // STEP)
            for k in range(now - WINDOW, now + WINDOW + 1):
                if k > d["last_counter"] and hmac.compare_digest(hotp(key, k), c):
                    if consume:
                        d["last_counter"] = k
                    return True
            return False
        h = _sha(c.lower())
        for r in d["recovery"]:
            if hmac.compare_digest(h, r):
                if consume:
                    d["recovery"].remove(r)
                return True
        return False

    # ── setup ──
    def begin(self, account: str) -> dict:
        d = self._read()
        if d["enabled"]:
            raise TotpError("already set up: disable it first (with a current code) to make a new one", 409)
        secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
        self._write({"secret": secret, "enabled": False, "last_counter": -1, "recovery": [], "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        return {"secret": secret, "uri": uri(secret, account)}

    def confirm(self, code) -> dict:
        with self._lock:
            d = self._read()
            if not d["secret"] or d["enabled"]:
                raise TotpError("there is no setup waiting for a code", 409)
            if self._locked():
                raise TotpError("too many wrong codes: wait a minute", 429)
            if not self._check({**d, "recovery": []}, code, consume=False):
                self._fails.append(self.clock())
                raise TotpError("that code is not right: check the clock on the phone and try the next code", 403)
            self._check(d, code)                                                      # records the step as used
            rec = [secrets.token_hex(5) for _ in range(8)]
            d["recovery"] = [_sha(r) for r in rec]
            d["enabled"] = True
            self._write(d)
            return {"enabled": True, "recovery_codes": [f"{r[:5]}-{r[5:]}" for r in rec]}   # shown once

    def verify(self, code) -> bool:
        """Check a six-digit code (or a recovery code) for a login; a good one is used up. Raises TotpError when locked."""
        with self._lock:
            d = self._read()
            if not d["enabled"]:
                return True
            if self._locked():
                raise TotpError("too many wrong codes: wait a minute", 429)
            c = code.replace("-", "") if isinstance(code, str) else code
            ok = self._check(d, c)
            if ok:
                self._write(d)
            else:
                self._fails.append(self.clock())
            return ok

    def disable(self, code) -> dict:
        if not self.verify(code):
            raise TotpError("a current code (or a recovery code) is needed to turn this off", 403)
        try:
            os.remove(self.path)
        except OSError:
            pass
        return {"enabled": False}
