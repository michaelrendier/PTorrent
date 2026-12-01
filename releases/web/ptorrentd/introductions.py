"""Introductions: when a researcher downloads a seed from another researcher, both get ONE email that introduces them to each other (Cody 2026-11-30: to encourage collaboration).

Rules (nothing here is guessed):
  * both people must have a **verified ORCID**, **at least one email**, and ``introduce`` not switched off in their profile (the profile page says what it does);
  * only each person's FIRST email is used (never the school mailbox or phone: those are shared only by ``Profile.verified_view`` when ticked);
  * one introduction per pair per seed hash (a repeat download does not send another); a person cannot be introduced to themselves;
  * the message is written to the **outbox** first (``<engine>/outbox/intro-<id>.json``, kept after sending: nothing is deleted); it is SENT only when the mailer is ready:
    PHP is installed, the system ``sendmail`` exists, and ``PTOL_MAIL_FROM`` is set (Cody 2026-11-30: "use sendmail() for notifications ... php will need to be present").
    Sending runs ``mail/send_outbox.php`` on the command line, which calls PHP's ``mail()``; otherwise the message stays ``queued`` and :meth:`mail_status` says what is missing;
  * one message addressed to both, so each sees the other's address (that is the introduction); the text names the seed and how to stop introductions.
The trigger (a completed peer-to-peer download) is node-to-node serving, which is not built yet; until then this is called with the two people's profile views.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time

MAILER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mail", "send_outbox.php")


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
    def __init__(self, engine_dir: str, env=None, run=None):
        self.dir = os.path.join(os.path.expanduser(engine_dir), "outbox")
        self.env = env if env is not None else os.environ
        self.run = run or subprocess.run                          # injectable so tests need no PHP and no sendmail

    def _php(self):
        return shutil.which(self.env.get("PTOL_PHP") or "php")

    def _sendmail_path(self, php):
        """The program PHP's mail() will call: PTOL_SENDMAIL (a path, for tests or a relay wrapper) or php.ini's ``sendmail_path`` (first word)."""
        if self.env.get("PTOL_SENDMAIL"):
            return self.env["PTOL_SENDMAIL"]
        try:
            r = self.run([php, "-r", 'echo ini_get("sendmail_path");'], capture_output=True, text=True, timeout=10)
            return (r.stdout or "").split()[0] if (r.stdout or "").split() else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def mail_status(self) -> dict:
        """What stands between a queued introduction and an email: PHP, the mailer script, the system sendmail, and the From address."""
        problems, php = [], self._php()
        if not php:
            problems.append("PHP is not installed (sudo apt install php-cli)")
        if not os.path.isfile(MAILER):
            problems.append("mail/send_outbox.php is missing")
        sm = self._sendmail_path(php) if php else ""
        if php and not (sm and os.path.isfile(sm) and os.access(sm, os.X_OK)):
            problems.append(f"sendmail is not installed or not executable ({sm or 'php.ini sendmail_path is empty'}): install an MTA that provides it (postfix, or msmtp-mta / nullmailer to relay through an account)")
        if not self.env.get("PTOL_MAIL_FROM"):
            problems.append("PTOL_MAIL_FROM is not set (the From address; bounces return to it)")
        return {"php": php or "", "sendmail": sm, "from_set": bool(self.env.get("PTOL_MAIL_FROM")), "ready": not problems, "problems": problems}

    def _path(self, iid):
        return os.path.join(self.dir, iid + ".json")

    def _write(self, doc):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self._path(doc["id"]))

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
        if not iid.startswith(("intro-", "verify-")) or "/" in iid or ".." in iid:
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
        return {"mail": self.mail_status(), "introductions": rows}

    def send(self, iid, sent_by: str = "") -> dict:
        """Send a queued message through PHP's mail() (``mail/send_outbox.php``). ``sent`` means sendmail ACCEPTED it; a bounce returns to PTOL_MAIL_FROM."""
        doc = self.read(iid)
        if doc.get("state") != "queued":
            raise IntroError(f"this introduction is {doc.get('state')}, not queued")
        st = self.mail_status()
        if not st["ready"]:
            raise IntroError("the mailer is not ready: " + "; ".join(st["problems"]) + ". The introduction stays queued")
        cmd = [st["php"]] + (["-d", f"sendmail_path={st['sendmail']} -t -i"] if self.env.get("PTOL_SENDMAIL") else []) + [MAILER, self.dir, iid]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PTOL_MAIL_FROM": self.env["PTOL_MAIL_FROM"]}        # nothing else (no keys, no tokens) reaches the child
        try:
            r = self.run(cmd, capture_output=True, text=True, timeout=60, env=env)
            line = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else ""
            res = json.loads(line) if line else {"ok": False, "error": (r.stderr or "no output from the mailer").strip()[:300]}
        except (OSError, subprocess.SubprocessError, ValueError) as ex:
            res = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
        if not res.get("ok"):
            doc.update(last_error=str(res.get("error"))[:300])
            self._write(doc)
            raise IntroError(f"sending failed: {res.get('error')}; the introduction stays queued")
        doc.update(state="sent", sent=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), via="php mail() -> sendmail", sent_by=sent_by, last_error=None)
        self._write(doc)
        return doc
