"""The seeder's profile: kept on THIS device, shown to peers while this node is online and seeding.

No account, no login, no credentials: the profile is a small JSON file (and an optional avatar image) in the Engine
directory, ``<engine>/profile.settings``. Each field carries a ``public`` flag; :meth:`Profile.public_view` returns only what the
owner chose to share, which is what a peer fetches from a node that is online and seeding (node-to-node serving is not
built yet; this is the document it will serve). Everything is validated here, because it is untrusted input to the file
system and, later, to other people's pages: text is length-capped and stripped of control characters, links must be
http(s), the ORCID must pass the ISO 7064 mod 11-2 check, and the avatar must be a real PNG, JPEG, GIF or WebP.
"""
import json
import os
import re
import tempfile
import time

from ptorrent_core import countries

FIELDS = ("name", "discipline", "institution", "country", "orcid", "emails", "school_emails", "phones", "social", "bio")
CONTACT = ("emails", "school_emails", "phones")        # never shown to the public: only to a verified ORCID holder, and only when the owner ticked "share" (see Profile.verified_view)
REQUIRED = ("emails",)                                 # the only required field (Cody 2026-11-30): at least one email, so a collaborator can reach you
DEFAULT_PUBLIC = {"name": True, "discipline": True, "institution": True, "country": True, "orcid": True, "emails": False, "school_emails": False, "phones": False,
                  "social": True, "bio": True}
MAX_TEXT, MAX_BIO, MAX_LIST, MAX_AVATAR = 200, 1000, 12, 1_000_000
_EMAIL = re.compile(r"^[^@\s,;<>]{1,64}@[^@\s,;<>]{1,255}\.[^@\s,;<>]{2,}$")
_PHONE = re.compile(r"^\+?[0-9][0-9 ()./-]{4,24}[0-9]$")
_ORCID = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


class ProfileError(ValueError):
    """The submitted profile or image is not acceptable; the message says which field and why."""


def orcid_ok(v: str) -> bool:
    """ISO 7064 mod 11-2 check of a bare ORCID iD (``0000-0002-1825-0097``)."""
    if not _ORCID.match(v):
        return False
    digits = v.replace("-", "")
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    return digits[-1] == ("X" if check == 10 else str(check))


def _text(v, field, cap=MAX_TEXT) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ProfileError(f"{field}: text expected")
    v = _CTRL.sub("", v).strip()
    if len(v) > cap:
        raise ProfileError(f"{field}: at most {cap} characters")
    return v


def _list(v, field, check) -> list:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_LIST:
        raise ProfileError(f"{field}: a list of at most {MAX_LIST}")
    out = []
    for item in v:
        s = _text(item, field)
        if s:
            check(s)
            out.append(s)
    return out


def _check_email(s):
    if not _EMAIL.match(s):
        raise ProfileError(f"emails: {s!r} is not an email address")


def _check_phone(s):
    if not _PHONE.match(s):
        raise ProfileError(f"phones: {s!r} is not a phone number (digits, spaces, + ( ) - . / only)")


def _check_link(s):
    if not re.match(r"^https?://[^\s<>\"']+$", s, re.I):
        raise ProfileError(f"social: {s!r} must be an http:// or https:// link")


def _sniff(data: bytes):
    for magic, mime in _MAGIC:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def clean(doc: dict) -> dict:
    """Validate a submitted profile and return the stored form (unknown keys are dropped, not kept)."""
    if not isinstance(doc, dict):
        raise ProfileError("profile: an object expected")
    orcid = _text(doc.get("orcid"), "orcid").upper()
    if orcid and not orcid_ok(orcid):
        raise ProfileError("orcid: fails the ISO 7064 checksum (format 0000-0002-1825-0097)")
    country = _text(doc.get("country"), "country")
    if country and not countries.valid(country):
        raise ProfileError("country: not an ISO 3166-1 alpha-2 code (two capital letters, e.g. DE)")
    pub = doc.get("public") or {}
    return {
        "name": _text(doc.get("name"), "name"),
        "country": country,
        "discipline": _list(doc.get("discipline"), "discipline", lambda s: None),
        "institution": _text(doc.get("institution"), "institution"),
        "orcid": orcid,
        "emails": _list(doc.get("emails"), "emails", _check_email),
        "school_emails": _list(doc.get("school_emails"), "school_emails", _check_email),
        "phones": _list(doc.get("phones"), "phones", _check_phone),
        "introduce": doc.get("introduce", True) is not False,
        "social": _list(doc.get("social"), "social", _check_link),
        "bio": _text(doc.get("bio"), "bio", MAX_BIO),
        "public": {k: bool(pub.get(k, DEFAULT_PUBLIC[k])) for k in FIELDS},
    }


class Profile:
    """One profile per Engine directory (``~/.ptorrent``): the file ``profile.settings`` (JSON) and the uploaded picture ``avatar.<ext>`` beside it (Cody 2026-11-29).

    Earlier versions kept them in ``<engine>/profile/profile.json``; the first start copies those to the new place and leaves the old files where they are.
    Credentials (ORCID client, identity, devices) stay in ``<engine>/profile/``, apart from the profile the owner shares.
    """

    def __init__(self, engine_dir: str):
        self.dir = os.path.expanduser(engine_dir)
        self.path = os.path.join(self.dir, "profile.settings")
        self._migrate(os.path.join(self.dir, "profile"))

    def _migrate(self, old_dir: str):
        old = os.path.join(old_dir, "profile.json")
        if os.path.exists(self.path) or not os.path.isfile(old) or os.path.islink(old):
            return
        try:
            with open(old, encoding="utf-8") as f:
                d = json.load(f)
            av = d.get("avatar") if isinstance(d, dict) else None
            if isinstance(av, str) and re.fullmatch(r"avatar\.(png|jpg|gif|webp)", av) and os.path.isfile(os.path.join(old_dir, av)):
                with open(os.path.join(old_dir, av), "rb") as f:
                    data = f.read()
                os.makedirs(self.dir, mode=0o700, exist_ok=True)
                with open(os.path.join(self.dir, av), "wb") as f:
                    f.write(data)
            self._write({k: v for k, v in d.items() if k not in ("country_flag", "missing_required")} if isinstance(d, dict) else {})
        except (OSError, ValueError):
            pass                                              # an unreadable old profile is left alone; a fresh one starts empty

    def _empty(self):
        d = clean({})
        d.update(updated=None, avatar=None)
        return d

    def load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            out = clean(d)
            out.update(updated=d.get("updated"), avatar=d.get("avatar"))
            return self._with_flag(out)
        except (OSError, ValueError):
            return self._with_flag(self._empty())

    @staticmethod
    def _with_flag(d: dict) -> dict:
        """The Unicode flag is DERIVED from the country code each time it is shown and never stored, so it cannot disagree with the code."""
        return {**d, "country_flag": countries.flag(d.get("country", "")), "missing_required": Profile.missing_required(d)}

    def _write(self, d: dict):
        d = {k: v for k, v in d.items() if k not in ("country_flag", "missing_required")}
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(d, indent=2, ensure_ascii=False).encode("utf-8"))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)                      # atomic: a crash never leaves half a profile

    def save(self, doc: dict) -> dict:
        cur = self.load()
        d = clean(doc)
        d.update(updated=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), avatar=cur.get("avatar"))
        self._write(d)
        return self._with_flag(d)

    def set_avatar(self, data: bytes) -> dict:
        if not data or len(data) > MAX_AVATAR:
            raise ProfileError(f"avatar: between 1 byte and {MAX_AVATAR // 1000} kB (the page shrinks it to 256 px before sending)")
        mime = _sniff(data)
        if not mime:
            raise ProfileError("avatar: not a PNG, JPEG, GIF or WebP image")
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}[mime]
        for old in os.listdir(self.dir):
            if old.startswith("avatar."):
                os.remove(os.path.join(self.dir, old))
        with open(os.path.join(self.dir, f"avatar.{ext}"), "wb") as f:
            f.write(data)
        d = self.load()
        d["avatar"] = f"avatar.{ext}"
        d["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._write(d)
        return d

    def avatar(self):
        """``(bytes, mime)`` or ``None``."""
        name = self.load().get("avatar")
        if not name or "/" in name:
            return None
        try:
            with open(os.path.join(self.dir, name), "rb") as f:
                data = f.read()
        except OSError:
            return None
        mime = _sniff(data)
        return (data, mime) if mime else None

    @staticmethod
    def missing_required(d: dict) -> list:
        return [k for k in REQUIRED if not d.get(k)]

    def verified_view(self) -> dict:
        """What a peer holding a VERIFIED ORCID may see: the public view plus the contact fields (emails, school mailboxes, phones) the owner ticked "share" on.
        The caller (the access layer) is responsible for having checked the viewer's ORCID is verified; an anonymous viewer gets :meth:`public_view`."""
        d = self.load()
        out = self.public_view()
        out.update({k: d[k] for k in CONTACT if d["public"].get(k) and d.get(k)})
        return out

    def public_view(self) -> dict:
        """What anyone may see: the fields the owner marked public, never the contact fields (those need a verified ORCID: :meth:`verified_view`)."""
        d = self.load()
        out = {k: d[k] for k in FIELDS if d["public"].get(k) and k not in CONTACT}
        if "country" in out:
            out["country_flag"] = d["country_flag"]
        out["has_avatar"] = bool(d.get("avatar"))
        out["updated"] = d.get("updated")
        return out
