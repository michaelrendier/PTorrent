"""Introductions: when a researcher downloads a seed from another researcher, both get ONE email that introduces them to each other (Cody 2026-11-30: to encourage collaboration).

Rules (nothing here is guessed):
  * both people must have a **verified ORCID**, **at least one email**, and ``introduce`` not switched off in their profile (the profile page says what it does);
  * only each person's FIRST email is used (never the school mailbox or phone: those are shared only by ``Profile.verified_view`` when ticked);
  * one introduction per pair per seed hash (a repeat download does not send another); a person cannot be introduced to themselves;
  * the message is written to the **outbox** first (``<engine>/outbox/intro-<id>.json``, kept after sending: nothing is deleted); it is SENT only if SMTP is configured
    (``PTOL_SMTP_HOST``, ``PTOL_SMTP_PORT``, ``PTOL_SMTP_USER``, ``PTOL_SMTP_FROM``, ``PTOL_SMTP_PASS``); otherwise it stays ``queued`` and the page shows it;
  * one message addressed to both, so each sees the other's address (that is the introduction); the text names the seed and how to stop introductions.
The trigger (a completed peer-to-peer download) is node-to-node serving, which is not built yet; until then this is called with the two people's profile views.
"""
import hashlib
import json
import os
import smtplib
import tempfile
import time
from email.message import EmailMessage


class IntroError(ValueError):
    status = 400


def _eligible(p: dict, who: str):
    if not isinstance(p, dict):
        raise IntroError(f"{who}: a profile is required")
    if not p.get("orcid") or not p.get("verified"):
        return f"{who} has no verified ORCID"
    if p.get("introduce") is False:
        return f"{who} has switched introductions off"
    if not (p.get("emails") or []):
        return f"{who} has no email address"
    return None


def pair_id(a_orcid: str, b_orcid: str, seed_hash: str) -> str:
    x, y = sorted((a_orcid, b_orcid))
    return "intro-" + hashlib.sha256(f"{x}|{y}|{seed_hash}".encode()).hexdigest()[:16]


class Introductions:
    def __init__(self, engine_dir: str, env=None, smtp_factory=None):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "outbox")
        self.env = env if env is not None else os.environ
        self.smtp_factory = smtp_factory or smtplib.SMTP

    def _path(self, iid):
        return os.path.join(self.dir, iid + ".json")

    def _write(self, doc):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self._path(doc["id"]))

    def smtp_configured(self) -> bool:
        return all(self.env.get(k) for k in ("PTOL_SMTP_HOST", "PTOL_SMTP_USER", "PTOL_SMTP_FROM", "PTOL_SMTP_PASS"))

    def queue(self, downloader: dict, owner: dict, seed_name: str, seed_hash: str) -> dict:
        """Queue the introduction of ``downloader`` and ``owner`` (each ``{name, orcid, verified, institution, emails, introduce}``). Returns the outbox record
        (``state`` queued | skipped); a repeat returns the existing record."""
        why = _eligible(downloader, "the downloader") or _eligible(owner, "the seed owner")
        if not seed_hash or not isinstance(seed_hash, str):
            raise IntroError("a seed hash is required")
        if downloader.get("orcid") == owner.get("orcid"):
            why = why or "a person is not introduced to themselves"
        iid = pair_id(str(downloader.get("orcid")), str(owner.get("orcid")), seed_hash)
        if os.path.exists(self._path(iid)):
            return self.read(iid)
        doc = {"id": iid, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seed": {"name": seed_name, "sha256": seed_hash}}
        if why:
            doc.update(state="skipped", reason=why)
        else:
            doc.update(state="queued", to=[owner["emails"][0], downloader["emails"][0]], subject=f"PTorrent introduction: {downloader.get('name') or downloader['orcid']} and {owner.get('name') or owner['orcid']}",
                       body=self._body(downloader, owner, seed_name, seed_hash))
        self._write(doc)
        return doc

    @staticmethod
    def _body(d, o, seed_name, seed_hash):
        def card(p):
            return "\n".join(x for x in (f"  {p.get('name') or '(no name given)'}", f"  ORCID https://orcid.org/{p['orcid']}", p.get("institution") and f"  {p['institution']}", f"  {p['emails'][0]}") if x)
        return (f"Hello,\n\nA seed was just downloaded through PTorrent, and you both work with it, so here is an introduction.\n\n"
                f"Seed: {seed_name}\nsha256: {seed_hash}\n\nOwner of the seed:\n{card(o)}\n\nResearcher who downloaded it:\n{card(d)}\n\n"
                f"Reply-all to say hello. If you do not want introductions like this, switch off “Introductions” in your PTorrent profile (Edit profile).\n")

    def read(self, iid):
        if not iid.startswith("intro-") or "/" in iid or ".." in iid:
            raise IntroError("no such introduction")
        try:
            with open(self._path(iid), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            raise IntroError("no such introduction")

    def listing(self) -> dict:
        rows = []
        if os.path.isdir(self.dir):
            for n in sorted(os.listdir(self.dir)):
                if n.startswith("intro-") and n.endswith(".json"):
                    try:
                        rows.append(self.read(n[:-5]))
                    except IntroError:
                        pass
        return {"smtp_configured": self.smtp_configured(), "introductions": rows}

    def send(self, iid) -> dict:
        doc = self.read(iid)
        if doc.get("state") != "queued":
            raise IntroError(f"this introduction is {doc.get('state')}, not queued")
        if not self.smtp_configured():
            raise IntroError("SMTP is not configured (PTOL_SMTP_HOST, PTOL_SMTP_USER, PTOL_SMTP_FROM, PTOL_SMTP_PASS); the introduction stays queued")
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.env["PTOL_SMTP_FROM"], ", ".join(doc["to"]), doc["subject"]
        m.set_content(doc["body"])
        try:
            with self.smtp_factory(self.env["PTOL_SMTP_HOST"], int(self.env.get("PTOL_SMTP_PORT") or 587), timeout=30) as s:
                s.starttls(); s.login(self.env["PTOL_SMTP_USER"], self.env["PTOL_SMTP_PASS"]); s.send_message(m)
        except (OSError, smtplib.SMTPException) as ex:
            doc.update(last_error=f"{type(ex).__name__}: {ex}")
            self._write(doc)
            raise IntroError(f"sending failed ({type(ex).__name__}); the introduction stays queued")
        doc.update(state="sent", sent=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), last_error=None)
        self._write(doc)
        return doc
