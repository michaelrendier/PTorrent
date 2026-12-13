"""People windows: Access requests, Friends (+ chat), Users & identity, Profile. The MAP is the web page (``app.js``: PAGES.requests, .friends / ``people.js``, .users, .profile)
and the daemon's API behind them (``requests``, ``jurisdiction_*`` verbs; ``friends_api``, ``chat_api``, ``orcid_*``, ``identity_*``, ``devices_api``, ``profile``, ``email_api``).
"""
from __future__ import annotations

import json

from .common import theme
from .forms import Field, FormScreen, section
from .ui import LoadedList, Screen, TextScreen
from .win_library import fmt_ts, kv_lines

DEC = {"allow": "ALLOW", "conditional": "CONDITIONAL", "hold": "HOLD", "refuse": "REFUSE"}


def decision_lines(d) -> list[str]:
    if not d:
        return ["no jurisdiction decision"]
    out = [f"{DEC.get(d.get('decision'), d.get('decision'))}   {d.get('from') or 'unknown'} → {d.get('to') or 'unknown'}" + (f"   {', '.join(d['classes'])}" if d.get("classes") else "")
           + ("   (rules not yet reviewed)" if d.get("unreviewed") else "")]
    for x in d.get("reasons") or []:
        out.append(f"  {x.get('side')} · {x.get('rule')} · {str(x.get('effect', '')).upper()}{'' if x.get('status') == 'reviewed' else ' · unreviewed'}  {x.get('text', '')}")
    if d.get("conditions"):
        out.append("Conditions: " + "; ".join(d["conditions"]))
    out.append(f"rules pack {d.get('pack_version')}. A refusal cannot be overridden; a hold or condition needs a recorded acknowledgement. Not legal advice.")
    return out


# ── Access requests ──
class RequestsWindow(LoadedList):
    title = "Access requests"
    columns = [("Request", 14), ("State", 9), ("Target", 16), ("From", 20), ("Country", 8), ("Jurisdiction", 12), ("Message", 0)]
    empty_text = "No requests."
    help_text = ["request → clarify ↔ respond → grant / deny. A grant delivers its secret only to you, over this live connection; the chain records sha256(secret).",
                 "i switches between incoming (people asking you) and outgoing (what you asked). Enter opens a request: grant, deny, acknowledge the jurisdiction decision, or answer a question."]

    def __init__(self, app):
        super().__init__(app)
        self.direction = "incoming"

    def fetch(self, d):
        return d.rpc("requests", direction=self.direction)

    def key_of(self, r):
        return r.get("id") or r.get("request_id")

    def cells(self, r) -> list[str]:
        j = r.get("jurisdiction")
        msg = r.get("message") or ((r.get("thread") or [{}])[0].get("text", "") if r.get("thread") else "")
        return [str(self.key_of(r)), r.get("state", ""), (r.get("target") or "")[:16], r.get("requester_orcid") or r.get("owner_orcid") or "", r.get("requester_country") or "–",
                DEC.get((j or {}).get("decision"), "–"), msg]

    def hint(self) -> str:
        return f"{self.direction}: {len(self._rows)} request(s)   (i switches to {'outgoing' if self.direction == 'incoming' else 'incoming'})"

    def commands(self) -> dict:
        c = dict(super().commands())
        c["i"] = ("in/out", self.flip)
        return c

    def flip(self) -> None:
        self.direction = "outgoing" if self.direction == "incoming" else "incoming"
        self.loaded, self.data = False, []
        self.nav.cur = 0
        self.reload()

    def open_row(self, r) -> None:
        self.app.push(RequestCard(self.app, r, self.direction, self))


class RequestCard(TextScreen):
    def __init__(self, app, r, direction, owner):
        self.r, self.direction, self.owner = r, direction, owner
        super().__init__(app, f"request {r.get('id') or r.get('request_id')}", [], live=self._lines)

    def _lines(self) -> list[str]:
        r = self.r
        out = [f"Request {r.get('id') or r.get('request_id')}  ·  {r.get('state')}  ·  from {r.get('requester_orcid')}  ·  country {r.get('requester_country') or 'not stated'}",
               f"target {r.get('target')}", ""] + decision_lines(r.get("jurisdiction")) + [""]
        for m in r.get("thread") or []:
            out.append(f"  {m.get('from', m.get('who', ''))}: {m.get('text', '')}")
        if r.get("message"):
            out.append(f"  message: {r['message']}")
        return out

    def commands(self) -> dict:
        r = self.r
        open_ = r.get("state") in ("OPEN", "CLARIFY")
        d = r.get("jurisdiction")
        c = {}
        if self.direction == "incoming" and open_:
            if d and d.get("needs_ack"):
                c["a"] = ("acknowledge", self.ack)
            if not d or d.get("can_grant"):
                c["G"] = ("grant", self.grant)
            c["D"] = ("deny", self.deny)
            c["c"] = ("ask", self.clarify)
        if self.direction == "outgoing" and open_:
            c["m"] = ("respond", self.respond)
        return c

    def _rid(self):
        return self.r.get("id") or self.r.get("request_id")

    def _done(self, _r=None) -> None:
        self.owner.stale = True

    def ack(self) -> None:
        d = self.r.get("jurisdiction") or {}
        note = self.app.prompt((f"Conditions: {'; '.join(d['conditions'])}. " if d.get("conditions") else "") + "Note (what you did): ", "")
        if note is not None:
            self.app.store.act("acknowledge", lambda dm: dm.rpc("jurisdiction_ack", request_id=self._rid(), note=note), "jurisdiction decision acknowledged", then=self._done)

    def grant(self) -> None:
        sec = self.app.prompt("The key or secret to deliver to the requester (passed personally): ", mask=True)
        if sec:
            self.app.store.act("grant", lambda dm: dm.rpc("grant_access", request_id=self._rid(), secret=sec), "granted", then=self._done)

    def deny(self) -> None:
        why = self.app.prompt("Reason: ")
        if why is not None:
            self.app.store.act("deny", lambda dm: dm.rpc("deny_access", request_id=self._rid(), reason=why), "denied", then=self._done)

    def clarify(self) -> None:
        m = self.app.prompt("Your question to the requester: ")
        if m:
            self.app.store.act("clarify", lambda dm: dm.rpc("request_clarify", request_id=self._rid(), message=m), "question sent", then=self._done)

    def respond(self) -> None:
        m = self.app.prompt("Your answer: ")
        if m:
            self.app.store.act("respond", lambda dm: dm.rpc("request_respond", request_id=self._rid(), message=m), "answer sent", then=self._done)


# ── Friends ──
class FriendsWindow(LoadedList):
    title = "Friends"
    columns = [("Name", 0), ("Email", 28), ("State", 9), ("Share", 6), ("Unread", 7), ("Presence", 9)]
    empty_text = "No friends yet. A adds one by email and the address of their daemon; they must approve."
    help_text = ["Researchers you know. A adds one (email, optional ORCID and name, and the address of their daemon: ip:port or a Tailscale address); they must approve.",
                 "Enter on a friend opens the chat (text only, sealed end to end between the two daemons). a approves, d declines, x removes, r resends, s toggles whether they can read your contact details, c shows what they let you see.",
                 "M sets My address: where your friends' daemons reach yours. P asks every friend's daemon for presence now."]
    me = {}

    def fetch(self, d):
        r = d.get("/api/friends_api")
        self.me = r.get("me") or {}
        return r.get("friends", [])

    def key_of(self, f):
        return f.get("id")

    def cells(self, f) -> list[str]:
        return [f.get("name") or "(no name)", f.get("email", ""), f.get("state", ""), "yes" if f.get("share") else "no", str(f.get("unread") or ""), str(f.get("presence") or "")]

    def hint(self) -> str:
        m = self.me or {}
        return (m.get("problem") or f"my address: {m.get('address') or '(not set: M)'}") + f"  ·  safety code of the one under the cursor: {(self.row or {}).get('safety_code', '–')}"

    def commands(self) -> dict:
        c = dict(super().commands())
        c.update({"A": ("add", self.add), "a": ("approve", lambda: self.do("approve", "approved")), "d": ("decline", lambda: self.do("decline", "declined")),
                  "x": ("remove", self.remove), "r": ("reload", self.reload), "R": ("resend", lambda: self.do("resend", "resent")), "s": ("share", self.share),
                  "c": ("contact", self.contact), "M": ("my address", self.my_address), "P": ("presence", self.presence)})
        return c

    def open_row(self, f) -> None:
        if f.get("state") != "friends":
            self.app.flash(f"{f.get('name') or f.get('email')} is {f.get('state')}: chat opens once you are friends", bad=False)
            return
        self.app.push(ChatCard(self.app, f))

    def _post(self, body, ok, label="friends"):
        self.app.store.act(label, lambda d: d.post("/api/friends_api", body), ok, then=lambda _r: setattr(self, "stale", True))

    def do(self, action, ok) -> None:
        f = self.row
        if f:
            self._post({"action": action, "id": f["id"]}, f"{ok}: {f.get('name') or f.get('email')}", action)

    def add(self) -> None:
        email = self.app.prompt("Friend's email: ")
        if not email:
            return
        orcid = self.app.prompt("ORCID (optional): ") or ""
        name = self.app.prompt("Name (optional): ") or ""
        addr = self.app.prompt("Their daemon's address (ip:port or Tailscale address): ") or ""
        self._post({"action": "add", "email": email.strip(), "orcid": orcid.strip(), "name": name.strip(), "address": addr.strip()}, f"friend request sent to {email.strip()}", "add")

    def remove(self) -> None:
        f = self.row
        if f and self.app.ask(f"Remove {f.get('name') or f.get('email')}?", default=False):
            self.do("remove", "removed")

    def share(self) -> None:
        f = self.row
        if f:
            self._post({"action": "share", "id": f["id"], "share": not f.get("share")},
                       f"{f.get('name') or f.get('email')} {'can no longer read' if f.get('share') else 'can now read'} your contact details", "share")

    def contact(self) -> None:
        f = self.row
        if not f:
            return
        self.app.store.act("contact", lambda d: d.post("/api/friends_api", {"action": "contact", "id": f["id"]}),
                           then=lambda r: self.app.push(TextScreen(self.app, f"{f.get('name') or f.get('email')}: what they share", kv_lines(r if isinstance(r, dict) else {"result": r}))))

    def my_address(self) -> None:
        a = self.app.prompt("My address (where friends' daemons reach mine; empty clears): ", (self.me or {}).get("address", ""))
        if a is not None:
            self.app.store.act("address", lambda d: d.post("/api/settings_file", {"my_address": a.strip()}),
                               "address saved: friends' daemons will use it to reach yours" if a.strip() else "address cleared", then=lambda _r: setattr(self, "stale", True))

    def presence(self) -> None:
        self._post({"action": "presence", "force": True}, "asked every friend's daemon", "presence")


class ChatCard(TextScreen):
    """One friend's chat. It asks for new messages every few seconds while it is on top (``tick``); n writes a message."""

    def __init__(self, app, friend: dict):
        self.friend = friend
        self.msgs: list = []
        self.next = 0
        self.busy = False
        super().__init__(app, f"chat: {friend.get('name') or friend.get('email')}"[:40], [], commands={"m": ("write", self.write), "r": ("refresh", self.pull)}, live=self._lines)
        self.pull()

    def _lines(self) -> list[str]:
        if not self.msgs:
            return ["No messages yet. m writes one. Text only; sealed end to end between the two daemons."]
        out = []
        for m in self.msgs:
            who = "me" if m.get("dir") == "out" else (self.friend.get("name") or "them")
            st = f" [{m['state']}]" if m.get("dir") == "out" and m.get("state") not in (None, "sent", "delivered") else ""
            out.append(f"{fmt_ts(m.get('ts') or m.get('time'))[11:16]} {who}: {m.get('text', '')}{st}")
        return out

    def tick(self) -> None:
        self.pull()

    def pull(self) -> None:
        if self.busy:
            return
        self.busy = True

        def go(d):
            try:
                return d.get(f"/api/chat_api?friend={self.friend['id']}&since={self.next}&read=1")
            finally:
                self.busy = False

        def got(r):
            new = r.get("messages") or []
            if new:
                self.msgs += new
                self.next = r.get("next", self.next + len(new))
                self.app.dirty = True
        self.app.store.act("chat", go, then=got)

    def write(self) -> None:
        t = self.app.prompt("Message: ")
        if t:
            self.app.store.act("send", lambda d: d.post("/api/chat_api", {"friend": self.friend["id"], "text": t}), then=lambda _r: self.pull())

    def refresh(self) -> None:
        super().refresh()
        n = self.nav
        if n.cur >= n.n - 2:
            n.end()


# ── Users & identity ──
class UsersWindow(FormScreen):
    title = "Users & identity"
    help_text = ["ORCID is a free, permanent researcher ID (orcid.org). Signing in with it makes your actions attributable and unlocks the verified-only features: voting, requesting access, granting, introductions.",
                 "The sign-in itself completes in a browser (ORCID redirects there): the entry below prints the address to open. Typing an ORCID here is a CLAIM; only the sign-in proves control of the iD."]

    def fetch(self, d):
        def g(path):
            try:
                return d.get(path)
            except Exception:  # noqa: BLE001
                return {}
        return {"orcid": g("/api/orcid_status"), "settings": g("/api/orcid_settings"), "devices": g("/api/devices_api"), "identity": (self.app.store.identity or {})}

    def fields(self) -> list[Field]:
        D = self.data or {}
        o, s, dv = D.get("orcid") or {}, D.get("settings") or {}, D.get("devices") or {}
        idn = self.app.store.identity or {}
        ready = bool(s.get("client_id") and s.get("secret_set") and s.get("redirect_uri"))
        fs = [section("Sign in with ORCID"),
              Field("Status", "ro", lambda: f"VERIFIED by ORCID on {o.get('verified_at')}" if o.get("state") == "VERIFIED" else "not signed in"),
              Field("ORCID iD", "ro", lambda: o.get("orcid")), Field("Name at ORCID", "ro", lambda: o.get("name")),
              Field("Profile iD", "ro", lambda: (o.get("profile_orcid") or "") + (" (matches)" if o.get("matches_profile") else "  DIFFERENT from the verified iD" if o.get("state") == "VERIFIED" and o.get("profile_orcid") else "")),
              Field("Sign in with ORCID…" if ready else "Sign in (not ready: Settings ▸ ORCID)", "action", set=self.signin if ready else None, help="shows the orcid.org address to open in a browser")]
        if o.get("state") == "VERIFIED":
            fs.append(Field("Remove the verified identity", "action", set=self.forget))
        fs += [section("This engine's identity"), Field("State", "ro", lambda: idn.get("state")), Field("ORCID", "text", lambda: idn.get("orcid"), self.set_orcid, help="typed iD: ISO 7064 checked by the core; a claim until you sign in"),
               Field("Name", "ro", lambda: idn.get("name")), Field("Verified at", "ro", lambda: idn.get("verified_at")), Field("Method", "ro", lambda: idn.get("method")),
               Field("Clear the identity", "action", set=self.clear),
               section("Devices")]
        for x in dv.get("devices") or []:
            fs.append(Field(f"{x.get('name')}", "ro", lambda x=x: f"{x.get('kind')} · {x.get('status')} · last seen {x.get('last_seen')}" + ("  (primary)" if dv.get("primary") == x.get("id") else "")))
        fs += [section("Votes and requests"), Field("Note", "ro", lambda: "Votes need a VERIFIED identity (no self-votes; a down vote needs a reason); access requests and grants are ORCID-attributed.")]
        return fs

    def _later(self, _r=None) -> None:
        self.stale = True

    def set_orcid(self, v) -> None:
        self.app.store.act("identity", lambda d: d.rpc("identity_set", orcid=v.strip()), "ORCID set (ISO 7064 checked by the core)", then=self._later)

    def clear(self, _v=None) -> None:
        if self.app.ask("Clear the identity?", default=False):
            self.app.store.act("identity", lambda d: d.rpc("identity_clear"), "identity cleared", then=self._later)

    def forget(self, _v=None) -> None:
        if self.app.ask("Remove the verified identity from this device?", default=False):
            self.app.store.act("orcid", lambda d: d.post("/api/orcid_forget", {}), "verified identity removed from this device", then=self._later)

    def signin(self, _v=None) -> None:
        def got(r):
            self.app.popup("Sign in with ORCID", ["Open this address in a browser, sign in at orcid.org and approve:", "", str((r or {}).get("authorize_url", r)), "",
                                                  "ORCID returns to the redirect address you registered (Settings ▸ ORCID), where the PTorrent web face finishes the sign-in."])
        self.app.store.act("orcid", lambda d: d.post("/api/orcid_begin", {}), then=got)


# ── Profile ──
PROFILE_FIELDS = [("name", "Name", "text"), ("institution", "Institution", "text"), ("country", "Country (ISO code)", "text"), ("discipline", "Discipline(s)", "lines"), ("orcid", "ORCID", "text"),
                  ("emails", "Email(s)", "lines"), ("school_emails", "School / institute mailbox(es)", "lines"), ("phones", "Phone(s)", "lines"), ("social", "Social / links", "lines"), ("bio", "About", "area")]


class ProfileWindow(FormScreen):
    title = "Profile"
    help_text = ["Who you are to other researchers. It lives only on this computer (~/.ptorrent/profile.settings). Only an email is required.",
                 "Each field has a 'shared' switch below it: shared fields are what peers see (emails, school mailboxes and phones are never public: a researcher with a verified ORCID sees them only if you ticked share)."]

    def fetch(self, d):
        r = {"profile": d.get("/api/profile")}
        try:
            r["emails"] = d.get("/api/email_api")
        except Exception:  # noqa: BLE001
            r["emails"] = {}
        return r

    def fields(self) -> list[Field]:
        p = (self.data or {}).get("profile") or {}
        em = {e.get("email"): e.get("verified") for e in ((self.data or {}).get("emails") or {}).get("emails", [])}
        pub = p.get("public") or {}
        fs = []
        for k, label, kind in PROFILE_FIELDS:
            fs.append(Field(label, kind, (lambda k=k: p.get(k)), (lambda v, k=k: self.save(k, v))))
            fs.append(Field(f"  {label}: shared", "bool", (lambda k=k: bool(pub.get(k))), (lambda v, k=k: self.share(k, v))))
        fs.append(Field("Introductions", "bool", lambda: p.get("introduce"), lambda v: self.save("introduce", v), help="one email introducing you when you download from each other"))
        fs.append(section("Emails confirmed by a one-time link"))
        for e, v in em.items():
            fs.append(Field(e, "ro", lambda v=v: "✔ confirmed" if v else "not confirmed"))
        fs.append(Field("Last saved", "ro", lambda: p.get("updated") or "not saved yet"))
        fs.append(Field("What peers see", "action", set=self.peers_view))
        return fs

    def _doc(self) -> dict:
        p = dict((self.data or {}).get("profile") or {})
        for k in ("avatar", "country_flag", "missing_required", "updated"):
            p.pop(k, None)
        return p

    def _post(self, doc, ok) -> None:
        def go(d):
            return d.post("/api/profile", doc)

        def done(r):
            if isinstance(r, dict):
                self.data["profile"] = r
            self.stale = True
        self.app.store.act("profile", go, ok, then=done)

    def save(self, k, v) -> None:
        doc = self._doc()
        doc[k] = v
        self._post(doc, f"saved: {k}")

    def share(self, k, v) -> None:
        doc = self._doc()
        doc["public"] = dict(doc.get("public") or {}, **{k: bool(v)})
        self._post(doc, f"{k}: {'shared' if v else 'not shared'}")

    def peers_view(self, _v=None) -> None:
        self.app.store.act("profile", lambda d: d.get("/api/profile_public"), then=lambda r: self.app.push(TextScreen(self.app, "what peers see", kv_lines(r if isinstance(r, dict) else {"result": r}))))
