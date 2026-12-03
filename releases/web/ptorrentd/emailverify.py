"""Verified email (Cody 2026-12-01): "a one time link that the daemon receives as 'verified email' and a blue check next to the email in the profile ... email for PTorrent and ORCID should be
able to be double checked; this is going to be researchers mainly and they always have a work email to share."

The check, in two steps that are kept apart:
  1. CONTROL of the mailbox. ``start`` mails a link with a random one-time token to the address (through the same PHP mail() → sendmail path as introductions). Opening the link makes THIS daemon
     record the address as verified (blue check). The token is 32 random bytes; only its sha256 is stored; it works once and expires after 24 hours. The link is never shown to the page that asked
     for it: only the mailbox owner can have it. The address must already be in the profile (email or school mailbox).
  2. The same address on the ORCID RECORD. When the researcher is signed in with ORCID, the daemon asks ORCID's public API for the public emails of that iD; an address that is also listed there gets a
     second mark ("also on your ORCID record"). ORCID lists an email only if its owner made it public, so "not listed" means exactly that and no more.
State: ``<engine>/profile/email_verified.json`` (mode 600). Nothing is deleted: a consumed or expired token is only removed from "pending" once it is used or replaced.
"""
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
import urllib.request

from .introductions import IntroError

TTL_S = 24 * 3600
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 email-check"


class EmailVerifyError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def norm(email) -> str:
    e = email.strip().lower() if isinstance(email, str) else ""
    if not _EMAIL.match(e):
        raise EmailVerifyError(f"{email!r} is not an email address")
    return e


def orcid_public_emails(orcid: str, timeout=15) -> list:
    """The PUBLIC emails on an ORCID record (pub.orcid.org). Tests replace this; nothing else calls the network."""
    req = urllib.request.Request(f"https://pub.orcid.org/v3.0/{orcid}/email", headers={"Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        doc = json.loads(r.read(200_000))
    return [norm(x["email"]) for x in (doc.get("email") or []) if isinstance(x, dict) and x.get("email")]


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class EmailVerify:
    def __init__(self, engine_dir, profile, intros, orcid, fetch_orcid_emails=None, clock=time.time):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "profile")
        self.path = os.path.join(self.dir, "email_verified.json")
        self.profile, self.intros, self.orcid = profile, intros, orcid
        self.fetch = fetch_orcid_emails or orcid_public_emails
        self.clock = clock

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return {"verified": d.get("verified") or {}, "pending": d.get("pending") or {}}
        except (OSError, ValueError):
            pass
        return {"verified": {}, "pending": {}}

    def _write(self, d):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".email-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, sort_keys=True)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def _my_emails(self):
        p = self.profile.load()
        return [norm(e) for e in (p.get("emails") or []) + (p.get("school_emails") or [])]

    def _verified_orcid(self) -> str:
        try:
            idn = self.orcid.identity(self.profile.load().get("orcid", ""))
            return idn.get("orcid", "") if idn.get("state") == "VERIFIED" else ""
        except Exception:
            return ""

    def _cross_check(self, email, orcid):
        """(listed, checked_at): is ``email`` among the PUBLIC emails on the ORCID record? ``listed`` is None when ORCID could not be asked."""
        if not orcid:
            return None, None
        try:
            return email in self.fetch(orcid), _iso(self.clock())
        except Exception:
            return None, None

    # ── step 1: control of the mailbox ──
    def start(self, email, link_base) -> dict:
        e = norm(email)
        if e not in self._my_emails():
            raise EmailVerifyError("that address is not in your profile: add it under Edit profile and save, then verify it", 409)
        if not isinstance(link_base, str) or not link_base.startswith(("http://", "https://")):
            raise EmailVerifyError("the daemon's address for the link is required (set “My address” in Friends, or open the app through the daemon)")
        token, now = secrets.token_urlsafe(32), self.clock()
        d = self._read()
        d["pending"] = {k: v for k, v in d["pending"].items() if v["exp"] > now and v["email"] != e}       # one live link per address; expired ones go
        d["pending"][hashlib.sha256(token.encode()).hexdigest()] = {"email": e, "exp": now + TTL_S, "created": _iso(now)}
        self._write(d)
        link = f"{link_base.rstrip('/')}/api/email_confirm?token={token}"
        iid = "verify-" + secrets.token_hex(8)
        doc = {"id": iid, "kind": "verify", "created": _iso(now), "state": "queued", "to": [e], "no_reply_to": True,
               "subject": "Confirm your email address for PTorrent",
               "body": (f"Hello,\n\nSomeone using PTorrent asked to confirm that {e} is theirs. If that was you, open this link on the computer where PTorrent runs "
                        f"(or any device that can reach it):\n\n  {link}\n\nIt works once and stops working after 24 hours. If it was not you, ignore this message: nothing happens.\n")}
        self.intros._write(doc)
        res = {"email": e, "state": "queued", "id": iid, "problems": []}
        st = self.intros.mail_status()
        if not st["ready"]:
            res["problems"] = st["problems"]
            return res
        try:
            self.intros.send(iid, sent_by="email verification")
            res["state"] = "sent"
        except IntroError as ex:
            res["problems"] = [str(ex)]
        return res

    def confirm(self, token) -> str:
        if not isinstance(token, str) or not 20 <= len(token) <= 100:
            raise EmailVerifyError("this link is not valid", 400)
        h, now, d = hashlib.sha256(token.encode()).hexdigest(), self.clock(), self._read()
        rec = d["pending"].pop(h, None)
        if rec is None or rec["exp"] <= now:
            if rec is not None:
                self._write(d)
            raise EmailVerifyError("this link was already used or has expired: ask for a new one in your profile", 410)
        listed, at = self._cross_check(rec["email"], self._verified_orcid())
        d["verified"][rec["email"]] = {"at": _iso(now), "orcid_listed": listed, "orcid_checked": at}
        self._write(d)
        return rec["email"]

    # ── or: a provider's signed token says the address is verified (google_login.py); no mail is sent ──
    def accept_provider(self, email, method) -> str:
        e = norm(email)
        if e not in self._my_emails():
            raise EmailVerifyError(f"{e} is not in your profile: add it under Edit profile and save, then verify again", 409)
        now, d = self.clock(), self._read()
        listed, at = self._cross_check(e, self._verified_orcid())
        d["verified"][e] = {"at": _iso(now), "method": method, "orcid_listed": listed, "orcid_checked": at}
        d["pending"] = {k: v for k, v in d["pending"].items() if v["email"] != e}
        self._write(d)
        return e

    # ── step 2: the same address on the ORCID record ──
    def recheck(self) -> dict:
        orcid = self._verified_orcid()
        if not orcid:
            raise EmailVerifyError("sign in with ORCID first (Users & identity): the cross-check needs a verified iD", 409)
        d = self._read()
        for e, rec in d["verified"].items():
            rec["orcid_listed"], rec["orcid_checked"] = self._cross_check(e, orcid)
        self._write(d)
        return self.status()

    def status(self) -> dict:
        d = self._read()
        mine = self._my_emails()
        rows = [{"email": e, "verified": e in d["verified"], **({k: d["verified"][e].get(k) for k in ("at", "method", "orcid_listed", "orcid_checked")} if e in d["verified"] else {})} for e in mine]
        return {"emails": rows, "mail": self.intros.mail_status(), "orcid_verified": bool(self._verified_orcid()),
                "google_ready": os.path.isfile(os.path.join(self.dir, "google_client.json"))}
