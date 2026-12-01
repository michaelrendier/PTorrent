"""Friends and encrypted chat between researchers' daemons (Cody 2026-12-01).

The design as the researcher specified it:
  * Direct daemon-to-daemon messaging. A friend is reached at the address in THEIR profile: a public ``ip:port``, or a Tailscale address (Tailscale is the hole punch out of any network).
    No relay and no server in the middle.
  * Email is the unique identifier of a friend; the ORCID iD is optional and, when given, is shown as a CLAIM (the other daemon cannot prove it).
  * A friend request must be APPROVED by the other researcher. Each friend entry has a Share box (off by default): ticked, that friend may read this researcher's contact fields
    (emails, school mailboxes, phones, social, bio); unticked, they see only the public view. Sharing can be switched off at any time.
  * Presence (ONLINE / PASSIVE / OFFLINE, ``presence.py``) is what a friend's daemon answers when asked; an unreachable daemon shows as offline.
  * Chat is text only, end-to-end encrypted, one conversation per friend. A message for a friend whose daemon is unreachable waits in the sender's queue for up to 14 days, then is marked
    EXPIRED (the sender is told; it is never silently dropped).

Cryptography (the ``cryptography`` package; nothing home-made):
  * Each daemon owns an Ed25519 signing key and an X25519 key-agreement key (``profile/peer_keys.json``, mode 600), created on first use.
  * A request carries the sender's two PUBLIC keys and a secret request id. The answer (accept / decline) must repeat that id, which only the intended address received; the keys
    are then PINNED (trust on first use). The two researchers can compare the short SAFETY CODE shown beside each friend to rule out a swapped key; a pinned key is never replaced silently.
  * Every later call is signed: ``POST /peer/<name>`` with ``X-PT-Key`` (sender's signing key), ``X-PT-Ts``, ``X-PT-Nonce`` and ``X-PT-Sig`` over method, path, time, nonce and the sha256 of the body.
    Calls older than 5 minutes or with a repeated nonce are refused. An unknown key is refused.
  * A chat message is sealed with AES-256-GCM under HKDF-SHA256(X25519 shared secret), with the message id and both key fingerprints as authenticated data. Honest limit: the keys are long-lived,
    so there is no forward secrecy (a later theft of a private key would open recorded traffic); and each daemon keeps its own plain-text chat log (``profile/chats/``, mode 600).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .emailverify import EmailVerifyError, norm as norm_email
from .netaddr import AddressError, normalize_address
from .profile import orcid_ok

UA = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 peer"
SKEW_S, MSG_TTL_S, MAX_TEXT, MAX_BODY, INCOMING_CAP, PRESENCE_TTL_S = 300, 14 * 86400, 4000, 65536, 100, 20
_B64 = re.compile(r"^[A-Za-z0-9_-]{43}$")                 # 32 bytes, URL-safe base64, no padding
_RID = re.compile(r"^[A-Za-z0-9_-]{16,80}$")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class PeerError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def fingerprint(sign_pub: str) -> str:
    return hashlib.sha256(unb64u(sign_pub)).hexdigest()[:32]


def safety_code(a: dict, b: dict) -> str:
    """The same short code on both sides, for the two researchers to compare by voice or in person: derived from both pairs of public keys."""
    parts = sorted([a["sign_pub"] + a["dh_pub"], b["sign_pub"] + b["dh_pub"]])
    h = hashlib.sha256("|".join(parts).encode()).hexdigest()[:20]
    return " ".join(h[i:i + 4] for i in range(0, 20, 4))


def _canon(doc: dict) -> bytes:
    return json.dumps({k: v for k, v in doc.items() if k != "sig"}, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _signing_string(name, ts, nonce, body: bytes) -> bytes:
    return f"POST\n/peer/{name}\n{ts}\n{nonce}\n{hashlib.sha256(body).hexdigest()}".encode()


class PeerKeys:
    """This daemon's own key pairs, made on first use and kept in ``profile/peer_keys.json`` (mode 600)."""

    def __init__(self, path):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.sign = ed25519.Ed25519PrivateKey.from_private_bytes(unb64u(d["sign"]))
            self.dh = x25519.X25519PrivateKey.from_private_bytes(unb64u(d["dh"]))
        except (OSError, ValueError, KeyError):
            if os.path.exists(path):
                raise PeerError(f"{path} exists but cannot be read; it is NOT replaced (that would change this daemon's identity). Move it aside yourself if you mean to start over.", 500)
            self.sign, self.dh = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
            raw = serialization.PrivateFormat.Raw, serialization.NoEncryption()
            doc = {"sign": b64u(self.sign.private_bytes(serialization.Encoding.Raw, *raw)), "dh": b64u(self.dh.private_bytes(serialization.Encoding.Raw, *raw)), "created": _iso(time.time())}
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(doc, f)
        pub = serialization.Encoding.Raw, serialization.PublicFormat.Raw
        self.sign_pub = b64u(self.sign.public_key().public_bytes(*pub))
        self.dh_pub = b64u(self.dh.public_key().public_bytes(*pub))
        self.fp = fingerprint(self.sign_pub)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http_transport(url, headers, body, timeout):
    """POST ``body`` to ``url``; returns (status, bytes). Redirects are NOT followed. Network failures raise OSError. Tests replace this."""
    req = urllib.request.Request(url, data=body, method="POST", headers={**headers, "Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            return r.status, r.read(1_000_000)
    except urllib.error.HTTPError as e:
        return e.code, e.read(100_000)


def _text(v, cap, field):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise PeerError(f"{field}: text expected")
    return _CTRL.sub("", v).strip()[:cap]


class Peers:
    def __init__(self, engine_dir, profile, presence, settings, transport=None, clock=time.time, verified_emails=None):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "profile")
        self.fpath, self.chatdir = os.path.join(self.dir, "friends.json"), os.path.join(self.dir, "chats")
        self.profile, self.presence, self.settings = profile, presence, settings
        self.transport, self.clock = transport or http_transport, clock
        self.verified_emails = verified_emails or (lambda: [])
        self.keys = PeerKeys(os.path.join(self.dir, "peer_keys.json"))
        self.lock = threading.RLock()
        self._seen, self._pres, self._req_times = {}, {}, []

    # ── storage ──
    def _load(self) -> dict:
        try:
            with open(self.fpath, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
        except (OSError, ValueError):
            pass
        return {}

    def _save(self, d: dict):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".friends-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, sort_keys=True)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.fpath)

    def _chat_path(self, fid):
        return os.path.join(self.chatdir, fid + ".json")

    def _chat_load(self, fid) -> list:
        try:
            with open(self._chat_path(fid), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, list) else []
        except (OSError, ValueError):
            return []

    def _chat_save(self, fid, msgs):
        os.makedirs(self.chatdir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.chatdir, prefix=".chat-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(msgs, f, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self._chat_path(fid))

    @staticmethod
    def fid_for(email) -> str:
        return "f-" + hashlib.sha256(email.encode()).hexdigest()[:16]

    # ── who I am ──
    def my_card(self) -> dict:
        p = self.profile.load()
        emails = p.get("emails") or []
        if not emails:
            raise PeerError("add an email to your profile first (Edit profile): it is how friends know you", 409)
        addr = self.settings.get().get("my_address") or ""
        if not addr:
            raise PeerError("set “My address” first (Friends page): it is where your friend's daemon reaches yours (ip:port, or your Tailscale address)", 409)
        return {"email": norm_email(emails[0]), "name": _text(p.get("name"), 200, "name"), "orcid": p.get("orcid") or "", "address": addr}

    def _my_emails(self):
        p = self.profile.load()
        return {norm_email(e) for e in (p.get("emails") or []) + (p.get("school_emails") or [])}

    # ── what a researcher sees ──
    def _view(self, rec, pres=None) -> dict:
        v = {k: rec.get(k) for k in ("id", "email", "orcid", "name", "address", "state", "share", "created", "updated", "last_error", "accept_pending")}
        if rec["state"] == "friends":
            v["safety_code"] = safety_code({"sign_pub": self.keys.sign_pub, "dh_pub": self.keys.dh_pub}, rec)
            msgs = self._chat_load(rec["id"])
            v["unread"] = sum(1 for m in msgs if m["dir"] == "in" and not m.get("read"))
            v["queued"] = sum(1 for m in msgs if m["dir"] == "out" and m["state"] == "queued")
            v["presence"] = pres or self._pres.get(rec["id"], (0, None))[1]
        return v

    def listing(self) -> dict:
        with self.lock:
            d = self._load()
            me = {"fingerprint": self.keys.fp, "address": self.settings.get().get("my_address") or ""}
            try:
                me["email"] = self.my_card()["email"]
            except PeerError as ex:
                me["problem"] = str(ex)
            return {"me": me, "friends": [self._view(r) for r in sorted(d.values(), key=lambda r: (r.get("name") or r["email"]).lower())]}

    # ── sending ──
    def _post(self, address, name, doc, signed=True, timeout=6):
        body = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
        headers = {}
        if signed:
            ts, nonce = str(int(self.clock())), secrets.token_urlsafe(12)
            headers = {"X-PT-Key": self.keys.sign_pub, "X-PT-Ts": ts, "X-PT-Nonce": nonce,
                       "X-PT-Sig": b64u(self.keys.sign.sign(_signing_string(name, ts, nonce, body)))}
        try:
            status, raw = self.transport(f"{address}/peer/{name}", headers, body, timeout)
        except (OSError, ValueError) as ex:
            raise PeerError(f"could not reach {address}: {ex}", 502)
        try:
            out = json.loads(raw or b"{}")
        except ValueError:
            out = {}
        if status != 200:
            raise PeerError(f"{address} answered {status}: {(out.get('detail') or out.get('error') or '')[:200] if isinstance(out, dict) else ''}", 502)
        return out if isinstance(out, dict) else {}

    def _sign_doc(self, doc: dict) -> dict:
        doc = dict(doc)
        doc["sig"] = b64u(self.keys.sign.sign(_canon(doc)))
        return doc

    # ── friend requests ──
    def add(self, email, orcid="", name="", address="") -> dict:
        try:
            e, addr = norm_email(email), normalize_address(address)
        except (EmailVerifyError, AddressError) as ex:
            raise PeerError(str(ex))
        orcid = _text(orcid, 19, "orcid")
        if orcid and not orcid_ok(orcid):
            raise PeerError(f"{orcid!r} is not a valid ORCID iD (the check digit does not match)")
        me = self.my_card()
        if e in self._my_emails():
            raise PeerError("that is your own address", 409)
        with self.lock:
            d, fid = self._load(), self.fid_for(e)
            rec = d.get(fid)
            if rec and rec["state"] == "friends":
                raise PeerError("already friends", 409)
            if rec and rec["state"] == "incoming":
                raise PeerError("they have already asked to be your friend: approve their request instead", 409)
            now = self.clock()
            rec = {**(rec or {}), "id": fid, "email": e, "orcid": orcid, "name": _text(name, 200, "name"), "address": addr, "state": "outgoing", "rid_out": secrets.token_urlsafe(24),
                   "sign_pub": "", "dh_pub": "", "share": False, "created": (rec or {}).get("created") or _iso(now), "updated": _iso(now), "last_error": None}
            d[fid] = rec
            self._save(d)
        return self._send_request(fid, me)

    def resend(self, fid) -> dict:
        with self.lock:
            rec = self._load().get(fid)
        if not rec or rec["state"] != "outgoing":
            raise PeerError("there is no outstanding request to this person", 404)
        return self._send_request(fid, self.my_card())

    def _send_request(self, fid, me) -> dict:
        with self.lock:
            d = self._load()
            rec = d[fid]
        body = self._sign_doc({"v": 1, "rid": rec["rid_out"], "email": me["email"], "name": me["name"], "orcid": me["orcid"], "address": me["address"],
                               "sign_pub": self.keys.sign_pub, "dh_pub": self.keys.dh_pub})
        err = None
        try:
            self._post(rec["address"], "request", body, signed=False)
        except PeerError as ex:
            err = str(ex)
        with self.lock:
            d = self._load()
            d[fid]["last_error"], d[fid]["updated"] = err, _iso(self.clock())
            self._save(d)
            return {"friend": self._view(d[fid]), "delivered": err is None, "error": err}

    def approve(self, fid) -> dict:
        with self.lock:
            d = self._load()
            rec = d.get(fid)
            if not rec or rec["state"] != "incoming":
                raise PeerError("there is no request from this person waiting for approval", 404)
            rec.update(state="friends", accept_pending=True, updated=_iso(self.clock()))
            self._save(d)
        self._send_accept(fid)
        with self.lock:
            return self._view(self._load()[fid])

    def _send_accept(self, fid):
        with self.lock:
            rec = self._load()[fid]
        me = self.my_card()
        body = self._sign_doc({"v": 1, "rid": rec["rid_in"], "email": me["email"], "name": me["name"], "orcid": me["orcid"], "address": me["address"],
                               "sign_pub": self.keys.sign_pub, "dh_pub": self.keys.dh_pub})
        try:
            self._post(rec["address"], "accept", body, signed=False)
        except PeerError as ex:
            with self.lock:
                d = self._load()
                d[fid]["last_error"] = str(ex)
                self._save(d)
            return False
        with self.lock:
            d = self._load()
            d[fid]["accept_pending"], d[fid]["last_error"] = False, None
            self._save(d)
        return True

    def decline(self, fid) -> dict:
        with self.lock:
            d = self._load()
            rec = d.get(fid)
            if not rec or rec["state"] != "incoming":
                raise PeerError("there is no request from this person waiting for approval", 404)
            rec.update(state="declined", updated=_iso(self.clock()))
            self._save(d)
            rid, addr = rec["rid_in"], rec["address"]
        try:
            self._post(addr, "accept", {"v": 1, "rid": rid, "declined": True}, signed=False)
        except PeerError:
            pass                                                           # best effort: they simply never hear back
        return self._view(rec)

    def remove(self, fid) -> dict:
        with self.lock:
            d = self._load()
            rec = d.get(fid)
            if not rec or rec["state"] not in ("friends", "outgoing", "incoming", "declined"):
                raise PeerError("no such friend", 404)
            was, addr = rec["state"], rec["address"]
            rec.update(state="removed", share=False, updated=_iso(self.clock()))
            self._save(d)
        if was == "friends":
            try:
                self._post(addr, "unfriend", {})
            except PeerError:
                pass
        return self._view(rec)

    def set_share(self, fid, on) -> dict:
        if not isinstance(on, bool):
            raise PeerError("share must be true or false")
        with self.lock:
            d = self._load()
            rec = d.get(fid)
            if not rec or rec["state"] != "friends":
                raise PeerError("share can be set only for a friend", 404)
            rec["share"], rec["updated"] = on, _iso(self.clock())
            self._save(d)
            return self._view(rec)

    # ── asking a friend ──
    def _friend(self, fid):
        rec = self._load().get(fid)
        if not rec or rec["state"] != "friends" or not rec.get("sign_pub"):
            raise PeerError("no such friend", 404)
        return rec

    def poll_presence(self, force=False) -> dict:
        """Ask every friend's daemon for its presence (4 s each, in parallel); an unreachable one is OFFLINE (red). Answers are cached for 20 s."""
        with self.lock:
            friends = [r for r in self._load().values() if r["state"] == "friends"]
        now = self.clock()

        def ask(rec):
            hit = self._pres.get(rec["id"])
            if hit and not force and now - hit[0] < PRESENCE_TTL_S:
                return rec["id"], hit[1]
            try:
                a = self._post(rec["address"], "presence", {}, timeout=4)
                st = {"state": a["state"], "label": a["label"], "color": a["color"], "reachable": True}
            except (PeerError, KeyError):
                st = {"state": "offline", "label": "OFFLINE", "color": "red", "reachable": False}
            self._pres[rec["id"]] = (now, st)
            return rec["id"], st
        if not friends:
            return {}
        with ThreadPoolExecutor(max_workers=min(8, len(friends))) as ex:
            return dict(ex.map(ask, friends))

    def contact(self, fid) -> dict:
        """What this friend lets me see: their contact fields if they ticked Share for me, otherwise their public view."""
        return self._post(self._friend(fid)["address"], "contact", {})

    # ── chat ──
    def _chat_key(self, rec) -> bytes:
        shared = self.keys.dh.exchange(x25519.X25519PublicKey.from_public_bytes(unb64u(rec["dh_pub"])))
        info = b"|".join(sorted([self.keys.fp.encode(), fingerprint(rec["sign_pub"]).encode()]))
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"ptorrent-chat-v1", info=info).derive(shared)

    def _aad(self, mid, sender_fp, recipient_fp) -> bytes:
        return f"{mid}|{sender_fp}|{recipient_fp}".encode()

    def send(self, fid, text) -> dict:
        text = _CTRL.sub("", text).strip() if isinstance(text, str) else ""
        if not text:
            raise PeerError("a message is required")
        if len(text) > MAX_TEXT:
            raise PeerError(f"a message is at most {MAX_TEXT} characters")
        with self.lock:
            rec = self._friend(fid)
            msgs = self._chat_load(fid)
            msg = {"id": secrets.token_hex(12), "dir": "out", "ts": _iso(self.clock()), "t": self.clock(), "text": text, "state": "queued"}
            msgs.append(msg)
            self._chat_save(fid, msgs)
        delivered = self._deliver(rec, msg)
        return {"message": self._public_msg(self._find(fid, msg["id"])), "delivered": delivered}

    def _find(self, fid, mid):
        return next(m for m in self._chat_load(fid) if m["id"] == mid)

    def _deliver(self, rec, msg) -> bool:
        nonce = secrets.token_bytes(12)
        ct = AESGCM(self._chat_key(rec)).encrypt(nonce, msg["text"].encode(), self._aad(msg["id"], self.keys.fp, fingerprint(rec["sign_pub"])))
        try:
            self._post(rec["address"], "message", {"id": msg["id"], "ts": msg["ts"], "nonce": b64u(nonce), "ct": b64u(ct)})
        except PeerError as ex:
            with self.lock:
                msgs = self._chat_load(rec["id"])
                for m in msgs:
                    if m["id"] == msg["id"]:
                        m["last_error"] = str(ex)
                self._chat_save(rec["id"], msgs)
            return False
        with self.lock:
            msgs = self._chat_load(rec["id"])
            for m in msgs:
                if m["id"] == msg["id"]:
                    m["state"], m["last_error"] = "delivered", None
            self._chat_save(rec["id"], msgs)
        return True

    @staticmethod
    def _public_msg(m) -> dict:
        return {k: m.get(k) for k in ("id", "dir", "ts", "text", "state", "last_error")}

    def messages(self, fid, since=0, mark_read=False) -> dict:
        with self.lock:
            self._friend(fid)
            msgs = self._chat_load(fid)
            if mark_read and any(m["dir"] == "in" and not m.get("read") for m in msgs):
                for m in msgs:
                    if m["dir"] == "in":
                        m["read"] = True
                self._chat_save(fid, msgs)
            since = since if isinstance(since, int) and since >= 0 else 0
            return {"messages": [{"seq": i + 1, **self._public_msg(m)} for i, m in enumerate(msgs) if i >= since], "next": len(msgs)}

    def tick(self):
        """Every 30 s: retry accepts that did not get through, retry queued messages (one failure per friend ends that friend's pass), expire what waited 14 days."""
        with self.lock:
            friends = [r for r in self._load().values() if r["state"] == "friends"]
        for rec in friends:
            if rec.get("accept_pending"):
                self._send_accept(rec["id"])
            with self.lock:
                msgs = self._chat_load(rec["id"])
                changed = False
                for m in msgs:
                    if m["dir"] == "out" and m["state"] == "queued" and self.clock() - m.get("t", 0) > MSG_TTL_S:
                        m["state"], changed = "expired", True
                if changed:
                    self._chat_save(rec["id"], msgs)
                queued = [m for m in msgs if m["dir"] == "out" and m["state"] == "queued"]
            for m in queued:
                if not self._deliver(rec, m):
                    break

    # ── receiving (the public /peer/* endpoints) ──
    def _verify_signed(self, name, headers, raw):
        low = {str(k).lower(): v for k, v in headers.items()}            # HTTP header names are case-insensitive (CherryPy hands them over as X-Pt-Key)
        key, ts, nonce, sig = (low.get(k) or "" for k in ("x-pt-key", "x-pt-ts", "x-pt-nonce", "x-pt-sig"))
        if not (_B64.match(key) and ts.isdigit() and 8 <= len(nonce) <= 64 and sig):
            raise PeerError("unsigned", 401)
        if abs(self.clock() - int(ts)) > SKEW_S:
            raise PeerError("stale or future-dated request", 401)
        with self.lock:
            rec = next((r for r in self._load().values() if r.get("sign_pub") == key and r["state"] in ("friends", "removed")), None)
            if rec is None:
                raise PeerError("unknown key", 401)
            try:
                ed25519.Ed25519PublicKey.from_public_bytes(unb64u(key)).verify(unb64u(sig), _signing_string(name, ts, nonce, raw))
            except (InvalidSignature, ValueError):
                raise PeerError("bad signature", 401)
            for k in [k for k, t in self._seen.items() if t < self.clock() - 2 * SKEW_S]:
                del self._seen[k]
            if (key, nonce) in self._seen:
                raise PeerError("replayed request", 401)
            self._seen[(key, nonce)] = self.clock()
            return rec

    def serve(self, name, headers, raw) -> tuple:
        """The body of ``POST /peer/<name>``: returns (status, dict). Never raises."""
        try:
            if len(raw) > MAX_BODY:
                return 413, {"detail": "too large"}
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return 400, {"detail": "not JSON"}
            if not isinstance(body, dict):
                return 400, {"detail": "an object is required"}
            if name in ("request", "accept"):
                return 200, (self._on_request if name == "request" else self._on_accept)(body)
            if name not in ("presence", "contact", "message", "unfriend"):
                return 404, {"detail": "no such call"}
            rec = self._verify_signed(name, headers, raw)
            if name == "unfriend":
                with self.lock:
                    d = self._load()
                    if d[rec["id"]]["state"] == "friends":
                        d[rec["id"]].update(state="removed", share=False, updated=_iso(self.clock()))
                        self._save(d)
                return 200, {"ok": True}
            if rec["state"] != "friends":
                return 403, {"detail": "not friends"}
            if name == "presence":
                s = self.presence.status()
                return 200, {k: s[k] for k in ("state", "label", "color")}
            if name == "contact":
                return 200, self._contact_for(rec)
            return 200, self._on_message(rec, body)
        except PeerError as ex:
            return ex.status, {"detail": str(ex)}
        except Exception as ex:                                            # a malformed call from outside must never become a server fault with a trace
            return 400, {"detail": f"bad request ({type(ex).__name__})"}

    def _check_sig(self, body):
        if not (_B64.match(body.get("sign_pub") or "") and _B64.match(body.get("dh_pub") or "")):
            raise PeerError("both public keys are required")
        try:
            ed25519.Ed25519PublicKey.from_public_bytes(unb64u(body["sign_pub"])).verify(unb64u(body.get("sig") or ""), _canon(body))
        except (InvalidSignature, ValueError):
            raise PeerError("bad signature", 401)

    def _on_request(self, b) -> dict:
        now = self.clock()
        self._req_times = [t for t in self._req_times if now - t < 600]
        if len(self._req_times) >= 30:
            raise PeerError("too many requests; try again later", 429)
        self._req_times.append(now)
        if b.get("v") != 1 or not _RID.match(b.get("rid") or ""):
            raise PeerError("a version 1 request with a request id is required")
        self._check_sig(b)
        try:
            e, addr = norm_email(b.get("email")), normalize_address(b.get("address"))
        except (EmailVerifyError, AddressError) as ex:
            raise PeerError(str(ex))
        orcid = _text(b.get("orcid"), 19, "orcid")
        if e in self._my_emails():
            raise PeerError("that is my own address", 409)
        with self.lock:
            d, fid = self._load(), self.fid_for(e)
            rec = d.get(fid)
            if rec and rec["state"] == "declined":
                return {"ok": True}                                        # a declined sender is never told, and never reaches the list again
            if rec and rec["state"] == "friends":
                if rec["sign_pub"] != b["sign_pub"] or rec["dh_pub"] != b["dh_pub"]:
                    raise PeerError("already friends under a different key: ask them to be removed first", 409)
                return {"ok": True}
            if sum(1 for r in d.values() if r["state"] == "incoming") >= INCOMING_CAP and not (rec and rec["state"] == "incoming"):
                raise PeerError("too many requests are waiting", 429)
            d[fid] = {**(rec or {}), "id": fid, "email": e, "orcid": orcid, "name": _text(b.get("name"), 200, "name"), "address": addr, "state": "incoming",
                      "rid_in": b["rid"], "sign_pub": b["sign_pub"], "dh_pub": b["dh_pub"], "share": False, "created": (rec or {}).get("created") or _iso(now), "updated": _iso(now), "last_error": None}
            self._save(d)
        return {"ok": True}

    def _on_accept(self, b) -> dict:
        rid = b.get("rid") or ""
        if not _RID.match(rid):
            raise PeerError("a request id is required")
        with self.lock:
            d = self._load()
            rec = next((r for r in d.values() if r["state"] == "outgoing" and hmac.compare_digest(r.get("rid_out", ""), rid)), None)
            if rec is None:
                raise PeerError("no outstanding request with that id", 404)
            if b.get("declined") is True:
                rec.update(state="declined", updated=_iso(self.clock()))
                self._save(d)
                return {"ok": True}
            self._check_sig(b)
            rec.update(state="friends", sign_pub=b["sign_pub"], dh_pub=b["dh_pub"], updated=_iso(self.clock()), last_error=None)
            if _text(b.get("name"), 200, "name") and not rec.get("name"):
                rec["name"] = _text(b.get("name"), 200, "name")
            self._save(d)
        return {"ok": True}

    def _contact_for(self, rec) -> dict:
        if not rec.get("share"):
            return {"shared": False, "profile": self.profile.public_view()}
        p = self.profile.load()
        keep = ("name", "discipline", "institution", "country", "orcid", "emails", "school_emails", "phones", "social", "bio")
        return {"shared": True, "profile": {k: p.get(k) for k in keep if p.get(k)}, "verified_emails": sorted(set(self.verified_emails()) & self._my_emails())}

    def _on_message(self, rec, b) -> dict:
        mid = b.get("id") or ""
        if not re.match(r"^[0-9a-f]{24}$", mid) or not isinstance(b.get("ct"), str):
            raise PeerError("a message id and ciphertext are required")
        try:
            pt = AESGCM(self._chat_key(rec)).decrypt(unb64u(b["nonce"]), unb64u(b["ct"]), self._aad(mid, fingerprint(rec["sign_pub"]), self.keys.fp)).decode()
        except (InvalidTag, ValueError, KeyError):
            raise PeerError("the message could not be decrypted (wrong key or altered)", 400)
        if len(pt) > MAX_TEXT:
            raise PeerError("too long")
        with self.lock:
            msgs = self._chat_load(rec["id"])
            if not any(m["id"] == mid for m in msgs):
                msgs.append({"id": mid, "dir": "in", "ts": _iso(self.clock()), "t": self.clock(), "text": _CTRL.sub("", pt), "state": "received", "read": False})
                self._chat_save(rec["id"], msgs)
        return {"ok": True}
