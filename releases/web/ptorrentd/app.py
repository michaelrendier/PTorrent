"""The CherryPy application: JSON-RPC over the Engine, server-sent events, artifact files, the page self-check.

Conventions follow the HTML skill, section 8 (Carbon Claude's tested recipe, 2026-11-28): one app serves the pages and
``/api`` on one port bound to 127.0.0.1, JSON in and out, JSON error pages, streamed responses for long work, and
``cherrypy.lib.static.serve_file`` for data so ``Range`` works.
"""
import inspect
import json
import os
import threading
import time
from importlib import resources

import cherrypy
from cherrypy.lib import static

from ptorrent_core import Engine
from ptorrent_core import sigma as _sigma
from ptorrent_core.errors import PtError

from . import auth
from . import qr as _qr
from .devices import DeviceError, Devices, detect_public_ip, lan_address
from .totp import Totp, TotpError
from . import wizard as _wiz
from .downloads import Downloads, DownloadsError, EvalError, Evaluation
from .seedcrypt import SeedCrypt, SeedCryptError
from .seedmove import SeedMover, SeedMoveError
from .emailverify import EmailVerify, EmailVerifyError
from .peers import Peers, PeerError
from .presence import Presence, PresenceError
from .settings import Settings, SettingsError
from .introductions import IntroError, Introductions
from .phonebook_refresh import PhonebookRefresher
from .library import Library, LibraryError
from .orcid_login import OrcidError, OrcidLogin
from .google_login import GoogleError, GoogleLogin
from .profile import Profile, ProfileError

HERE = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.join(os.path.dirname(HERE), "site")          # releases/web/site: the browser face
SSE_POLL_S = 0.5                                                 # the core never calls back; progress is polled
SSE_HEARTBEAT_S = 15.0
STATE_EVERY_S = 5.0                                              # the daemon tells every open page to redraw at least this often
REDACT_KEYS = {"secret"}                                         # never put a grant secret on the event stream

# JSON-RPC 2.0 error codes (https://www.jsonrpc.org/specification#error_object)
RPC_PARSE, RPC_INVALID, RPC_NO_METHOD, RPC_BAD_PARAMS, RPC_INTERNAL = -32700, -32600, -32601, -32602, -32603
RPC_CORE = -32000                                               # a PtError from the core; data carries its E_* name and code


def load_schema() -> dict:
    """Return the co-equal API contract shipped with the core (``ptorrent_core/schema/v1.json``)."""
    return json.loads(resources.files("ptorrent_core").joinpath("schema/v1.json").read_text())


def _jsonable(x):
    return json.loads(json.dumps(x, default=str))


def _redact(x):
    if isinstance(x, dict):
        return {k: ("<redacted>" if k in REDACT_KEYS else _redact(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [_redact(v) for v in x]
    return x


class Dispatcher:
    """Map JSON-RPC requests onto Engine verbs, using the schema's ``x-methods`` as the allowlist.

    :param engine: the :class:`ptorrent_core.Engine` this daemon owns
    :param schema: the parsed ``schema/v1.json``
    """

    def __init__(self, engine, schema: dict):
        self.engine = engine
        self.methods = {k: v for k, v in schema["x-methods"].items() if not k.startswith("_")}
        self.sigs = {m: inspect.signature(getattr(engine, m)) for m in self.methods}

    def call(self, req) -> dict | None:
        """Answer one JSON-RPC request object; return ``None`` for a notification (no ``id``).

        :param req: a decoded JSON-RPC request
        :returns: a JSON-RPC response object
        """
        rid = req.get("id") if isinstance(req, dict) else None
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return self._err(rid, RPC_INVALID, "not a JSON-RPC 2.0 request")
        m, params = req["method"], req.get("params", {})
        if m not in self.methods:
            return self._err(rid, RPC_NO_METHOD, f"no method {m!r} in schema v1")
        if isinstance(params, list):
            args, kwargs = params, {}
        elif isinstance(params, dict):
            args, kwargs = [], params
        else:
            return self._err(rid, RPC_BAD_PARAMS, "params must be an object or an array")
        try:
            self.sigs[m].bind(*args, **kwargs)                   # reject bad params BEFORE the core runs
        except TypeError as ex:
            return self._err(rid, RPC_BAD_PARAMS, str(ex))
        try:
            result = getattr(self.engine, m)(*args, **kwargs)
        except PtError as ex:
            return self._err(rid, RPC_CORE, str(ex), ex.to_dict() if hasattr(ex, "to_dict") else {"error": ex.code.name})
        except Exception as ex:                                  # reported, not hidden: type and message go to the page
            return self._err(rid, RPC_INTERNAL, f"{type(ex).__name__}: {ex}")
        if "id" not in req:
            return None
        return {"jsonrpc": "2.0", "id": rid, "result": _jsonable(result)}

    @staticmethod
    def _err(rid, code, message, data=None):
        e = {"code": code, "message": message}
        if data is not None:
            e["data"] = data
        return {"jsonrpc": "2.0", "id": rid, "error": e}


def _json_error_page(status, message, traceback, version):
    cherrypy.response.headers["Content-Type"] = "application/json"
    return json.dumps({"error": status, "detail": message})


class Api:
    """``/api``: guarded by the session token and the Origin allowlist (see :func:`guard`)."""

    def __init__(self, engine, dispatcher: Dispatcher, profile=None, orcid=None, library=None, downloads=None, devices=None, totp=None, wizard=None, evaluation=None, seedcrypt=None, settings=None, intros=None, refresher=None, seedmove=None, presence=None, peers=None, emailv=None):
        self.engine = engine
        self.presence, self.peers, self.emailv = presence, peers, emailv
        self.seedmove = seedmove
        self.refresher = refresher
        self.intros = intros
        self.settings = settings
        if settings is not None:
            try:
                engine.auto_seed = settings.get().get("auto_seed") is True      # the saved choice is in force from the first minute (default: manual seeding)
            except Exception:
                engine.auto_seed = False
        self.seedcrypt = seedcrypt
        self.library = library
        self.downloads = downloads
        self.devices = devices
        self.totp = totp
        self.wizard = wizard
        self.evaluation = evaluation
        self._public = None                                  # (address, time) of the last explicit detection
        self.dispatcher = dispatcher
        self.store = profile
        self.orcid = orcid

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def rpc(self):
        """JSON-RPC 2.0 endpoint: one request object, or a batch (array)."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST a JSON-RPC 2.0 request")
        raw = cherrypy.request.body.read()
        try:
            req = json.loads(raw or b"null")
        except ValueError as ex:
            return Dispatcher._err(None, RPC_PARSE, f"parse error: {ex}")
        if isinstance(req, list):
            if not req:
                return Dispatcher._err(None, RPC_INVALID, "empty batch")
            out = [r for r in (self.dispatcher.call(x) for x in req) if r is not None]
            return out or None
        return self.dispatcher.call(req)

    @cherrypy.expose
    def events(self, since=None, once=None, named="1", **_):
        """Server-sent events from the engine's event log, starting after ``since`` (or the ``Last-Event-ID`` header).

        ``once=1`` sends what is already there and closes (for tests and for a page that only wants a catch-up).
        ``named=0`` omits the ``event:`` line, so a browser ``EventSource.onmessage`` receives EVERY kind (a named event
        reaches only a listener registered for that exact name; a page cannot know every kind in advance). The kind is
        always inside ``data`` as well.
        """
        hdr = cherrypy.request.headers.get("Last-Event-ID")
        seq = int(hdr if hdr is not None else since or 0)
        cherrypy.response.headers["Content-Type"] = "text/event-stream"
        cherrypy.response.headers["Cache-Control"] = "no-cache"
        engine, single, with_name = self.engine, bool(once), named != "0"

        def jobs_now():                                   # what the page draws: every job's status, progress and error
            with engine._lock:
                return tuple((j.id, j.status, j.error, repr(j.progress)) for j in engine._jobs.values())

        def gen():
            nonlocal seq
            last_beat = time.monotonic()
            seen, told, looked = None, 0.0, 0.0           # the daemon's own regular update (Cody 2026-12-04): STATE when anything changed, and at least every STATE_EVERY_S
            yield "retry: 2000\n\n"
            while True:
                batch = engine.events(since_seq=seq, limit=500)
                for ev in batch:
                    seq = ev["seq"]
                    name = f"event: {ev.get('kind', 'message')}\n" if with_name else ""
                    yield f"id: {seq}\n{name}data: {json.dumps(_redact(_jsonable(ev)))}\n\n"
                if single and len(batch) < 500:
                    return
                if time.monotonic() - last_beat > SSE_HEARTBEAT_S:
                    last_beat = time.monotonic()
                    yield ": heartbeat\n\n"
                now = time.monotonic()
                if not single and now - looked >= 1.0:
                    looked, cur = now, jobs_now()
                    if cur != seen or now - told >= STATE_EVERY_S:
                        seen, told = cur, now
                        yield ("event: STATE\n" if with_name else "") + 'data: {"kind": "STATE"}\n\n'      # no id: Last-Event-ID stays on the event log
                if not batch:
                    time.sleep(SSE_POLL_S)
        return gen()
    events._cp_config = {"response.stream": True}

    @cherrypy.expose
    def files(self, file_hash):
        """Serve an artifact's bytes (``Range`` answered with 206 by ``serve_file``)."""
        art = self.engine.artifacts.get(file_hash)
        if art is None:
            raise cherrypy.HTTPError(404, "no such artifact")
        ext = os.path.splitext(art.file_name)[1] or ".bin"
        path = self.engine.artifacts._path(art.job_id, file_hash, ext)   # private; propose a public path_for() on main
        if not os.path.exists(path):
            raise cherrypy.HTTPError(410, "artifact not retained on this device")
        return static.serve_file(path, "application/octet-stream", "attachment", art.file_name)

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def profile(self):
        """``GET`` this device's profile; ``POST`` a JSON profile to save it (validated; the avatar is separate)."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.store.load()
            if m == "POST":
                try:
                    doc = json.loads(cherrypy.request.body.read() or b"null")
                except ValueError as ex:
                    raise ProfileError(f"not JSON: {ex}")
                return self.store.save(doc)
        except ProfileError as ex:
            raise cherrypy.HTTPError(400, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def profile_public(self):
        """The part of the profile the owner shares with peers (what a seeding node serves)."""
        return self.store.public_view()

    @cherrypy.expose
    def avatar(self):
        """``GET`` the avatar image; ``POST`` raw image bytes to replace it."""
        m = cherrypy.request.method
        if m == "POST":
            try:
                self.store.set_avatar(cherrypy.request.body.read())
            except ProfileError as ex:
                raise cherrypy.HTTPError(400, str(ex))
            cherrypy.response.headers["Content-Type"] = "application/json"
            return b'{"ok": true}'
        got = self.store.avatar() if m == "GET" else None
        if not got:
            raise cherrypy.HTTPError(404, "no avatar")
        cherrypy.response.headers["Content-Type"] = got[1]
        cherrypy.response.headers["X-Content-Type-Options"] = "nosniff"
        cherrypy.response.headers["Cache-Control"] = "no-cache"
        return got[0]

    # ── ORCID sign-in (authorization-code flow, the researcher's own ORCID client; see orcid_login.py) ─────────────
    def _json_body(self):
        try:
            return json.loads(cherrypy.request.body.read() or b"null")
        except ValueError as ex:
            raise cherrypy.HTTPError(400, f"not JSON: {ex}")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def orcid_settings(self):
        """``GET`` the client id, redirect URI and whether a secret is set (the secret is never returned); ``POST`` to save them."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.orcid.settings_view()
            if m == "POST":
                return self.orcid.save_settings(self._json_body())
            if m == "DELETE":
                self.orcid.forget_settings()
                return self.orcid.settings_view()
        except OrcidError as ex:
            raise cherrypy.HTTPError(400, str(ex))
        raise cherrypy.HTTPError(405, "GET, POST or DELETE")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def wikimedia_login(self):
        """Settings ▸ Wikimedia login (OAuth 2 preferred, bot password fallback; off by default).  ``GET`` the view (secrets only as set / not set, plus the explanation text);
        ``POST`` to save; ``DELETE`` to forget them.  (``wikimedia_login_test`` tries the saved credentials for real.)"""
        from ptorrent_core.wikimedia_login import LoginError
        lg, m = self.engine.wikimedia, cherrypy.request.method
        try:
            if m == "GET":
                return lg.view()
            if m == "POST":
                return lg.save(self._json_body())
            if m == "DELETE":
                lg.forget()
                return lg.view()
        except LoginError as ex:
            raise cherrypy.HTTPError(400, str(ex))
        raise cherrypy.HTTPError(405, "GET, POST or DELETE")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def wikimedia_login_test(self):
        """``POST``: log in with the saved Wikimedia credentials once and say whether Wikimedia accepted them (never returns a secret)."""
        from ptorrent_core.wikimedia_login import LoginError
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        try:
            return self.engine.wikimedia.test()
        except LoginError as ex:
            raise cherrypy.HTTPError(400, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def orcid_status(self):
        """The verified identity (``state`` NONE or VERIFIED) and whether it matches the iD typed into the profile."""
        return self.orcid.identity(self.store.load().get("orcid", ""))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def orcid_begin(self):
        """``POST``: start a sign-in; returns the ORCID authorize URL the page then navigates to."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        try:
            return self.orcid.begin()
        except OrcidError as ex:
            raise cherrypy.HTTPError(400, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def orcid_complete(self):
        """``POST {"code", "state"}``: finish a sign-in (the page read both from the address ORCID returned the browser to)."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        body = self._json_body()
        if not isinstance(body, dict):
            raise cherrypy.HTTPError(400, "an object {code, state} expected")
        try:
            ident = self.orcid.complete(body.get("code"), body.get("state"))
            p = self.orcid.official_proof()                # the core checks ORCID's signature itself before it unlocks anything
            self.engine.identity.accept_official(p["id_token"], self.orcid.jwks, client_id=p["client_id"], nonce=p["nonce"], name=ident["name"])
        except (OrcidError, PtError) as ex:
            raise cherrypy.HTTPError(400, str(ex))
        return self.orcid.identity(self.store.load().get("orcid", "")) | {"name": ident["name"]}

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def orcid_forget(self):
        """``POST``: drop the verified identity (the profile's typed iD is untouched)."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        self.orcid.clear_identity()
        cur = self.engine.identity.current()
        if cur.is_verified:
            self.engine.identity.set_orcid(cur.orcid)      # back to CLAIMED
        return self.orcid.identity(self.store.load().get("orcid", ""))

    # ── the .ptorrent library: open, modify and save files that already exist (library.py) ──────────────────────────────────────
    # ── devices: one account, many devices (devices.py) ──
    @cherrypy.expose
    @cherrypy.tools.json_out()
    def devices_api(self, **_):
        """``GET``: the daemon id, the advertised address and every device. ``POST {action}``: ``invite {base, name}`` (a QR code), ``approve``/``deny``/``revoke {id}``,
        ``rename {id, name}``, ``advertise {url}``, ``host_name {name}``. The acting device is the one whose credential made the request."""
        m, me = cherrypy.request.method, getattr(cherrypy.request, "ptorrent_device", "host")
        try:
            if m == "GET":
                return {**self.devices.listing(), "you": me}
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise DeviceError("an object is required")
                a = b.get("action")
                if a == "invite":
                    r = self.devices.invite(me, base=b.get("base") or "", name_hint=b.get("name") or "")
                    r["png"] = _qr.data_uri(_qr.qr_png(r["url"]))                    # the QR with the Ptolemy mark in the middle; "svg" stays the plain one
                    self.engine._emit("DEVICE_INVITE", {"issued_by": me}, None)
                    return r
                if a in ("approve", "deny", "revoke"):
                    r = getattr(self.devices, a)(b.get("id"), me)
                    self.engine._emit("DEVICE_" + a.upper(), {"device": b.get("id"), "by": me}, None)
                    return {**r, "you": me}
                if a == "primary":
                    r = self.devices.set_primary(b.get("id") or "", me)
                    self.engine._emit("DEVICE_PRIMARY", {"device": b.get("id") or "", "by": me}, None)
                    return {**r, "you": me}
                if a == "rename":
                    return {**self.devices.rename(b.get("id"), b.get("name"), me), "you": me}
                if a == "advertise":
                    return {**self.devices.set_advertise(b.get("url")), "you": me}
                if a == "host_name":
                    return {**self.devices.set_host_name(b.get("name")), "you": me}
                raise DeviceError("unknown action")
        except DeviceError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def device_enroll(self, **_):
        """No session token: the one-time invite code in the body is the credential for this step. ``{code, name, kind}`` -> a pending device and its credential (shown once)."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        try:
            b = self._json_body()
            if not isinstance(b, dict):
                raise DeviceError("an object is required")
            if self.totp is not None and self.totp.enabled and not self.totp.verify(b.get("otp")):
                raise DeviceError("the six-digit authenticator code is missing or not right", 403)
            r = self.devices.enroll(b.get("code"), b.get("name"), b.get("kind") or "browser", ip=cherrypy.request.remote.ip)
            self.engine._emit("DEVICE_ENROLL_REQUEST", {"device": r["device_id"]}, None)
            return r
        except DeviceError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def wizard_api(self, **_):
        """The setup wizard. ``GET``: this machine (OS, host name), Tailscale (installed? running? this machine's tailnet address and name, the other devices), and whether the wizard was finished.
        ``POST {action}``: ``ping {target}`` (tailscale ping), ``probe {address}`` (does a PTorrent page answer at the primary machine's address), ``listen {enable}`` (answer on this machine's Tailscale address too; takes effect when the daemon restarts), ``finish {role, primary_address, skipped}``, ``reset``."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return {"system": _wiz.system_info(), "tailscale": _wiz.tailscale_status(), "state": self.wizard.read(),
                        "engine_dir": self.engine.roots.base, "devices": len(self.devices.listing()["devices"]) if self.devices else 0,
                        "network": {**_wiz.NetworkSettings(self.engine.roots.base).read(), "listening": list(_wiz.LISTENING)}}
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise _wiz.WizardError("an object is required")
                a = b.get("action")
                if a == "ping":
                    return _wiz.tailscale_ping(b.get("target"))
                if a == "probe":
                    return _wiz.probe(b.get("address"))
                if a == "finish":
                    return self.wizard.finish(b.get("role"), b.get("primary_address") or "", skipped=b.get("skipped") is True)
                if a == "listen":
                    on = b.get("enable") is True
                    r = _wiz.NetworkSettings(self.engine.roots.base).set_listen(on)
                    return {**r, "listening": list(_wiz.LISTENING), "restart_needed": r["listen_tailscale"] != bool(_wiz.LISTENING)}
                if a == "reset":
                    self.wizard.reset()
                    return self.wizard.read()
                raise _wiz.WizardError("unknown action")
        except _wiz.WizardError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def totp_api(self, **_):
        """Six-digit authenticator codes. ``GET``: status. ``POST {action}``: ``begin`` (the secret, the otpauth link and a QR picture with the Ptolemy mark to add to Google Authenticator),
        ``confirm {code}`` (turns it on, returns the one-time recovery codes), ``disable {code}``."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.totp.status()
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise TotpError("an object is required")
                a = b.get("action")
                if a == "begin":
                    name = (self.devices.listing()["devices"][0]["name"] if self.devices else "device")
                    r = self.totp.begin(name)
                    return {**r, "png": _qr.data_uri(_qr.qr_png(r["uri"]))}
                if a == "confirm":
                    r = self.totp.confirm(b.get("code"))
                    self.engine._emit("TOTP_ENABLED", {}, None)
                    return r
                if a == "disable":
                    r = self.totp.disable(b.get("code"))
                    self.engine._emit("TOTP_DISABLED", {}, None)
                    return r
                raise TotpError("unknown action")
        except TotpError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def qr_decode(self, **_):
        """``POST`` the bytes of a picture: the text of the QR code in it (zxing-cpp). For a device with no camera: the picture came by a messenger, the network or a USB stick."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        try:
            return {"text": _qr.decode(cherrypy.request.body.read(_qr.MAX_IMAGE_BYTES + 1))}
        except _qr.QrError as ex:
            raise cherrypy.HTTPError(422, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def device_enroll_status(self, **_):
        """No session token: the device presents its own credential to learn whether it has been approved."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        try:
            b = self._json_body()
            if not isinstance(b, dict):
                raise DeviceError("an object is required")
            return self.devices.enroll_status(b.get("id"), b.get("token"))
        except DeviceError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def network_status(self, **_):
        """``GET``: this machine's LAN address and the last detected public address. ``POST {detect: true}``: ask a public what-is-my-address service once (explicit; never automatic)."""
        try:
            if cherrypy.request.method == "POST":
                b = self._json_body()
                if isinstance(b, dict) and b.get("detect") is True:
                    self._public = (detect_public_ip(), time.time())
            lan, pub = lan_address(), self._public
            sugg = [f"https://{x}/PTorrent/" for x in ([pub[0]] if pub else []) + ([lan] if lan else [])]
            return {"lan": lan, "public": pub[0] if pub else "", "public_checked": pub[1] if pub else 0, "suggestions": sugg}
        except DeviceError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def handoff_info(self, **_):
        """For the .ptorrent creation page: the Python code that pipes the stream to other programs (added to whatever the author writes), the run-another-file template, and the spec's name."""
        from ptorrent_core import modules as _mod
        return _mod.handoff_info()

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def evaluate_api(self, job=None, **_):
        """The evaluator engines. ``GET ?job=``: the modules the job declares, its data state (DOWNLOADED, EVALUATING, USED, FAILED), and the module runs. ``POST {job, which}``:
        ``local`` (over the job's files in their folder; the data is kept; USED when every run finishes) or ``in_situ`` (fetch each crawl seed, use it, discard it); both run in the background."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.evaluation.status(job)
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise EvalError("an object is required")
                return self.evaluation.start(b.get("job"), b.get("which"))
        except EvalError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def downloads_status(self, **_):
        """``GET``: the default download folder and, per job, where its files are expected and whether they are there. ``POST`` one of
        ``{default, create}`` (the .ptorrent folder), ``{seeds, create}`` (the seeds folder), ``{job, location, create}`` (set one job's folder), ``{adopt: true, folder?}`` (add the folder's .ptorrents as jobs)."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.downloads.status()
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise DownloadsError("an object is required")
                if b.get("adopt") is True:
                    return {**self.downloads.adopt(b.get("folder")), "status": self.downloads.status()}
                if "job" in b:
                    return self.downloads.set_location(b.get("job"), b.get("location"), create=b.get("create") is True)
                if "default" in b:
                    return self.downloads.set_default(b.get("default"), create=b.get("create") is True)
                if "ignore" in b:
                    return self.downloads.ignore(b.get("ignore"))
                if "remove" in b:
                    return self.downloads.remove_job(b.get("remove"))
                if "seeds" in b:
                    return self.downloads.set_seeds(b.get("seeds"), create=b.get("create") is True)
                raise DownloadsError("nothing to do")
        except DownloadsError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def phonebook_schedule(self, **_):
        """``GET`` the regular phonebook re-verification the daemon runs (interval, batch, max age, entries due now, last run). ``POST {run_now: true}`` run one pass now (in the background)."""
        m = cherrypy.request.method
        if m == "GET":
            return self.refresher.status()
        if m == "POST":
            b = self._json_body()
            if isinstance(b, dict) and b.get("run_now") is True:
                if not self.refresher.interval > 0:
                    raise cherrypy.HTTPError(409, "the schedule is switched off (--phonebook-interval 0)")
                threading.Thread(target=self.refresher.tick, name="pt-phonebook-refresh", daemon=True).start()
                return {"started": True}
            raise cherrypy.HTTPError(400, "{run_now: true} is required")
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def introductions_api(self, **_):
        """BEHIND ORCID (Cody 2026-11-30): the outbox holds other researchers' email addresses and sending mail speaks for this node's owner, so both need this node's ORCID to be VERIFIED
        (Users & identity). ``GET`` the mailer's readiness always, and the introductions (queued, sent, skipped with the reason) only when verified; ``POST {send: id}`` send a queued one through
        PHP's mail() (403 unless verified; the sender's ORCID is recorded on the message). Introductions are queued by the node when a seed is downloaded from another researcher, never by a page."""
        ident = self.engine.identity.current()
        m = cherrypy.request.method
        try:
            if m == "GET":
                out = self.intros.listing()
                if not ident.is_verified:
                    out = {"mail": out["mail"], "introductions": [], "orcid_required": True}
                return out
            if m == "POST":
                if not ident.is_verified:
                    raise cherrypy.HTTPError(403, "a verified ORCID is required to send introductions (Users & identity)")
                b = self._json_body()
                if isinstance(b, dict) and isinstance(b.get("send"), str):
                    return self.intros.send(b["send"], sent_by=ident.orcid)
                raise IntroError("{send: id} is required")
        except IntroError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def settings_file(self, **_):
        """``GET`` the user's settings (``<engine>/ptorrent.settings``; a missing or damaged file is restored from ``ptorrent.settings.default``). ``POST {theme: …}`` change some;
        ``POST {reset: true}`` go back to the default copy (the old file is kept aside)."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return {**self.settings.get(), "themes": list(__import__("ptorrentd.settings", fromlist=["THEMES"]).THEMES)}
            if m == "POST":
                b = self._json_body()
                if isinstance(b, dict) and b.get("reset") is True:
                    out = self.settings.reset()
                else:
                    out = self.settings.patch(b)
                self.engine.auto_seed = out.get("auto_seed") is True            # the engine reads it when a job finishes
                return out
        except SettingsError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    # ── presence, friends, chat, verified email (Cody 2026-12-01) ──
    def _peer_call(self, fn):
        try:
            return fn()
        except (PeerError, PresenceError, EmailVerifyError) as ex:
            raise cherrypy.HTTPError(getattr(ex, "status", 400), str(ex))

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def presence_api(self, **_):
        """The light at the top right. ``GET`` the state {state: online|passive|offline, label, color, mode: auto|manual}. ``POST {action}``: ``heartbeat`` {focused, idle_s} (the page sends one
        every 30 s and on every focus change), ``cycle`` (a click on the light: red, yellow, green, automatic), ``set`` {mode: online|passive|offline|null}."""
        def go():
            if cherrypy.request.method == "GET":
                return self.presence.status()
            if cherrypy.request.method != "POST":
                raise cherrypy.HTTPError(405, "GET or POST")
            b = self._json_body()
            b = b if isinstance(b, dict) else {}
            a = b.get("action")
            if a == "heartbeat":
                return self.presence.heartbeat(b.get("focused"), b.get("idle_s", 0))
            if a == "cycle":
                return self.presence.cycle()
            if a == "set":
                return self.presence.set_manual(b.get("mode"))
            raise cherrypy.HTTPError(400, "action: heartbeat, cycle or set")
        return self._peer_call(go)

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def friends_api(self, **_):
        """``GET`` the friend list ({me, friends[]}; each friend has state outgoing|incoming|friends|declined|removed, share, safety_code, unread, presence).
        ``POST {action}``: ``add`` {email, orcid?, name?, address}, ``resend`` {id}, ``approve`` {id}, ``decline`` {id}, ``remove`` {id}, ``share`` {id, share}, ``contact`` {id} (what that friend lets
        me see), ``presence`` {force?} (ask every friend's daemon now)."""
        def go():
            if cherrypy.request.method == "GET":
                return self.peers.listing()
            if cherrypy.request.method != "POST":
                raise cherrypy.HTTPError(405, "GET or POST")
            b = self._json_body()
            if not isinstance(b, dict):
                raise cherrypy.HTTPError(400, "an object is required")
            a, i, P = b.get("action"), b.get("id"), self.peers
            if a == "add":
                return P.add(b.get("email"), b.get("orcid") or "", b.get("name") or "", b.get("address") or "")
            if a == "presence":
                return {"presence": P.poll_presence(force=b.get("force") is True), **P.listing()}
            if a in ("resend", "approve", "decline", "remove", "share", "contact") and isinstance(i, str):
                if a == "share":
                    return P.set_share(i, b.get("share"))
                return getattr(P, a)(i)
            raise cherrypy.HTTPError(400, "action: add, resend, approve, decline, remove, share, contact or presence")
        return self._peer_call(go)

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def chat_api(self, friend=None, since=0, read=None, **_):
        """``GET ?friend=ID&since=N[&read=1]`` the messages after the first N (``read=1`` marks the incoming ones read). ``POST {friend, text}`` sends one (sealed end to end; queued if they are unreachable)."""
        def go():
            if cherrypy.request.method == "GET":
                try:
                    n = int(since)
                except ValueError:
                    n = 0
                return self.peers.messages(friend or "", n, mark_read=read == "1")
            if cherrypy.request.method == "POST":
                b = self._json_body()
                if isinstance(b, dict):
                    return self.peers.send(b.get("friend") or "", b.get("text"))
            raise cherrypy.HTTPError(405, "GET or POST")
        return self._peer_call(go)

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def email_api(self, **_):
        """``GET`` each profile email with its blue check (verified) and whether it is also on the ORCID record. ``POST {action: start, email, base?}`` mails a one-time link to that address;
        ``{action: recheck}`` asks ORCID again. The link is never returned here: only the mailbox owner has it."""
        def go():
            if cherrypy.request.method == "GET":
                return self.emailv.status()
            if cherrypy.request.method == "POST":
                b = self._json_body()
                b = b if isinstance(b, dict) else {}
                if b.get("action") == "start":
                    base = b.get("base") or (self.settings.get().get("my_address") if self.settings else "") or cherrypy.request.base
                    return self.emailv.start(b.get("email"), base)
                if b.get("action") == "recheck":
                    return self.emailv.recheck()
            raise cherrypy.HTTPError(400, "action: start or recheck")
        return self._peer_call(go)

    # ── verify an email with Google (google_login.py) ──
    @cherrypy.expose
    @cherrypy.tools.json_out()
    def google_settings(self):
        """``GET`` the client id and whether a secret is set; ``POST`` to save them (or Google's downloaded client JSON)."""
        try:
            if cherrypy.request.method == "GET":
                return self.google.settings_view()
            if cherrypy.request.method == "POST":
                return self.google.save_settings(self._json_body())
        except GoogleError as ex:
            raise cherrypy.HTTPError(400, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def google_begin(self):
        """``POST {email?}``: the Google sign-in address for the browser on this machine."""
        if cherrypy.request.method != "POST":
            raise cherrypy.HTTPError(405, "POST")
        body = self._json_body()
        try:
            return self.google.begin(str((body or {}).get("email") or "")[:320] if isinstance(body, dict) else "")
        except GoogleError as ex:
            raise cherrypy.HTTPError(400, str(ex))

    @cherrypy.expose
    def google_return(self, code=None, state=None, error=None, **_):
        """Where Google sends the browser. No session token: the single-use ``state`` this daemon made is the credential."""
        try:
            if error:
                raise GoogleError(f"Google: {str(error)[:60]}")
            e = self.emailv.accept_provider(self.google.complete(code, state), "google")
            msg, status = f"&#10003; {_html_escape(e)} is verified by Google. You can close this tab and reload PTorrent.", 200
        except (GoogleError, EmailVerifyError) as ex:
            msg, status = _html_escape(str(ex)), getattr(ex, "status", 400)
        return self._plain_page(msg, status)

    def _plain_page(self, msg, status):
        h = cherrypy.response.headers
        h["Content-Type"], h["Cache-Control"], h["Referrer-Policy"] = "text/html; charset=utf-8", "no-store", "no-referrer"
        cherrypy.response.status = status
        return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PTorrent email</title>'
                f'<body style="font:18px system-ui;background:#000080;color:#fff;display:grid;place-items:center;height:100vh;margin:0"><p style="max-width:30em;padding:1em">{msg}</p>').encode()

    @cherrypy.expose
    def email_confirm(self, token=None, **_):
        """The one-time link in the verification email. No session token: the link's own token is the credential."""
        cherrypy.response.headers["Content-Type"] = "text/html; charset=utf-8"
        cherrypy.response.headers["Cache-Control"] = "no-store"
        cherrypy.response.headers["Referrer-Policy"] = "no-referrer"
        try:
            e = self.emailv.confirm(token)
            msg, status = f"&#10003; {_html_escape(e)} is now a verified email in PTorrent. You can close this tab.", 200
        except EmailVerifyError as ex:
            msg, status = _html_escape(str(ex)), ex.status
        cherrypy.response.status = status
        return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PTorrent email</title>'
                f'<body style="font:18px system-ui;background:#000080;color:#fff;display:grid;place-items:center;height:100vh;margin:0"><p style="max-width:30em;padding:1em">{msg}</p>').encode()

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def seed_move(self, job=None, **_):
        """Tools ▸ Move Seed. ``GET ?job=`` the progress of this job's move (``idle`` if none). ``POST {job, dest, create?}`` start moving the job's seed files to the folder ``dest`` in the
        background and point the job at it (nothing is overwritten; another drive: copied, sha256-verified, then the original removed). 409 while the job runs."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.seedmove.status(job)
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise SeedMoveError("an object {job, dest, create} is required")
                return self.seedmove.start(b.get("job"), b.get("dest"), create=b.get("create") is True)
        except SeedMoveError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def seed_crypt(self, job=None, **_):
        """``GET ?job=`` which of the job's seed files are plain / encrypted. ``POST {job, action: "encrypt", passphrase, remove_plain?}`` seal each present seed file as ``<name>.ptenc``
        (AES-256-GCM, per-seed data key wrapped by scrypt(passphrase); the plain file is removed only if ``remove_plain`` is true and the round trip matched);
        ``POST {job, action: "decrypt", passphrase}`` restore them. The passphrase is never stored or logged."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.seedcrypt.status(job)
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise SeedCryptError("an object is required")
                if b.get("action") == "encrypt":
                    return self.seedcrypt.encrypt(b.get("job"), b.get("passphrase"), remove_plain=b.get("remove_plain") is True)
                if b.get("action") == "decrypt":
                    return self.seedcrypt.decrypt(b.get("job"), b.get("passphrase"))
                raise SeedCryptError("action must be encrypt or decrypt")
        except SeedCryptError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def library_list(self):
        """The files in the library directory and the files behind the engine's jobs, each with what the core says about it (valid or not)."""
        return {"directory": self.library.dir, "files": self.library.files(), "jobs": self.library.jobs()}

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def library_file(self, name=None, job=None, **_):
        """``GET ?name=`` or ``?job=`` one document; ``POST {name, doc, overwrite}`` save it (the core must accept it; the previous version is kept)."""
        m = cherrypy.request.method
        try:
            if m == "GET":
                return self.library.read(name=name, job=job)
            if m == "POST":
                b = self._json_body()
                if not isinstance(b, dict):
                    raise LibraryError("an object {name, doc, overwrite} is required")
                return self.library.save(b.get("name"), b.get("doc"), overwrite=b.get("overwrite") is True)
        except LibraryError as ex:
            raise cherrypy.HTTPError(ex.status, str(ex))
        raise cherrypy.HTTPError(405, "GET or POST")

    @cherrypy.expose
    @cherrypy.tools.json_in()
    @cherrypy.tools.json_out()
    def selfcheck(self):
        """Compare a value the page computed with the core's: ``{"kind": "sigma", "j": 0.5, "face": "half"}``."""
        body = cherrypy.request.json
        if body.get("kind") == "sigma":
            core = _sigma.classify(body.get("j")).value
            return {"kind": "sigma", "j": body.get("j"), "page": body.get("face"), "core": core, "agree": body.get("face") == core}
        raise cherrypy.HTTPError(400, "unknown selfcheck kind")


def _html_escape(t) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


class PeerApi:
    """``/peer/<call>``: what another researcher's daemon may ask this one. No session token (it is not the owner calling); every call except a friend request and its answer is signed with a key
    pinned at approval (see peers.py). No CORS headers are ever sent: a web page cannot call this."""

    def __init__(self, peers):
        self.peers = peers

    @cherrypy.expose
    def default(self, name=None, *rest):
        r = cherrypy.response
        r.headers["Content-Type"] = "application/json"
        r.headers["Cache-Control"] = "no-store"
        if cherrypy.request.method != "POST" or rest or not name:
            r.status = 405
            return b'{"detail": "POST /peer/<call>"}'
        raw = cherrypy.request.body.read(65537)
        status, doc = self.peers.serve(name, dict(cherrypy.request.headers), raw)
        r.status = status
        return json.dumps(doc).encode()


DEVICE_OPEN = ('/device_enroll', '/device_enroll_status')          # no session token: gated by their own credential (invite code / device credential)


def guard(token: str, own_origin: str, allowed=auth.DEFAULT_ALLOWED_ORIGINS, devices=None):
    """Return a CherryPy before_handler that enforces Origin + token on ``/api`` and answers CORS preflights."""

    def _guard():
        req, resp = cherrypy.request, cherrypy.response
        origin = req.headers.get("Origin")
        if not auth.origin_ok(origin, own_origin, allowed):
            raise cherrypy.HTTPError(403, "origin not allowed")
        if origin and origin != own_origin:                     # a cross-origin caller from the allowlist
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Vary"] = "Origin"
        if req.method == "OPTIONS":                               # preflight: no token needed, nothing executed
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = f"Content-Type, {auth.TOKEN_HEADER}, Last-Event-ID"
            resp.headers["Access-Control-Allow-Private-Network"] = "true"   # Chrome Private Network Access (UNTESTED)
            resp.status = 204
            req.handler = None
            return
        if req.path_info.rstrip("/").endswith("/google_return") and req.method == "GET":     # Google sends the browser here; the single-use state is the credential
            return
        if req.path_info.rstrip("/").endswith("/email_confirm") and req.method == "GET":     # the link in the mail: ITS ?token= is a one-time email token, not the session token (checked before the pop below)
            return
        given = req.headers.get(auth.TOKEN_HEADER) or req.params.get("token")   # EventSource cannot send headers
        req.params.pop("token", None)
        if req.path_info.rstrip("/").endswith(DEVICE_OPEN) and req.method == "POST":
            return
        if auth.token_ok(given, token):
            req.ptorrent_device = "host"
            return
        dev = devices.verify(given, ip=req.remote.ip) if devices is not None else None
        if not dev:
            raise cherrypy.HTTPError(401, "missing or wrong session token")
        req.ptorrent_device = dev["id"]
    return _guard


class Root:
    """``/``: the static browser face, plus ``/api``."""

    def __init__(self, api: Api, peer=None):
        self.api = api
        self.peer = peer


def build_app(engine_dir: str, port: int, token: str, site_dir: str = SITE_DIR, allowed=auth.DEFAULT_ALLOWED_ORIGINS,
              orcid_redirect: str = "", ptorrent_dir: str = "", download_dir: str = "",
              phonebook_interval: int = 900, phonebook_batch: int = 20, phonebook_max_age_days: int = 7):
    """Create the Engine and mount the app on the CherryPy tree (the caller starts the engine bus).

    :param engine_dir: the Engine's base directory (the host injects every filesystem root)
    :param port: the TCP port on 127.0.0.1
    :param token: the session token every ``/api`` request must present
    :param ptorrent_dir: the .ptorrent library directory (default ``<engine>/ptorrents``); overwritten files are kept in ``<engine>/ptorrent-history``
    :param download_dir: the default folder for a job's files (the "save where" default); each job remembers its own
    :param phonebook_interval: seconds between regular phonebook re-verification passes (0 = off); ``phonebook_batch`` entries per pass, an entry is due after ``phonebook_max_age_days`` days
    :param orcid_redirect: the default ORCID redirect URI (https, exactly as registered at ORCID); Settings can override it
    :returns: ``(engine, app)``
    """
    engine = Engine(os.path.expanduser(engine_dir))
    library = Library(ptorrent_dir or os.path.join(os.path.expanduser(engine_dir), "ptorrents"), os.path.join(os.path.expanduser(engine_dir), "ptorrent-history"), engine)
    downloads = Downloads(engine_dir, engine, download_dir)
    if downloads._read()["default"] or download_dir:                 # the .ptorrent folder is the stored setting, else --download-dir, else --ptorrent-dir
        library._dir_fn = downloads.default_dir
    devices = Devices(engine_dir)
    totp = Totp(engine_dir)
    wizard = _wiz.WizardState(engine_dir)
    evaluation = Evaluation(engine, downloads)
    def _every_30s():                                                   # the automatic evaluation trigger and the "data set deleted -> back to QUEUED" check
        evaluation.autorun_once()
        downloads.publish()                                             # finished files appear in the job's folder
        downloads.reconcile()
    task = cherrypy.process.plugins.BackgroundTask(30, _every_30s)
    cherrypy.engine.subscribe("start", task.start)
    cherrypy.engine.subscribe("stop", task.cancel)
    refresher = PhonebookRefresher(engine, interval=phonebook_interval, batch=phonebook_batch, max_age_days=phonebook_max_age_days)
    if refresher.interval > 0:                                      # the regular phonebook update: a background task in the daemon, one pass every `interval` seconds
        ptask = cherrypy.process.plugins.BackgroundTask(refresher.interval, refresher.tick)
        cherrypy.engine.subscribe("start", ptask.start)
        cherrypy.engine.subscribe("stop", ptask.cancel)
    profile, orcid, settings, intros = Profile(engine_dir), OrcidLogin(engine_dir, orcid_redirect), Settings(engine_dir), Introductions(engine_dir)
    presence = Presence(settings)
    emailv = EmailVerify(engine_dir, profile, intros, orcid)
    google = GoogleLogin(engine_dir, port)
    peers = Peers(engine_dir, profile, presence, settings, verified_emails=lambda: [r["email"] for r in emailv.status()["emails"] if r["verified"]])
    peers_task = cherrypy.process.plugins.BackgroundTask(30, peers.tick)         # retry queued chat messages and unanswered approvals; expire what waited 14 days
    cherrypy.engine.subscribe("start", peers_task.start)
    cherrypy.engine.subscribe("stop", peers_task.cancel)
    api = Api(engine, Dispatcher(engine, load_schema()), profile, orcid, library, downloads, devices, totp, wizard, evaluation, SeedCrypt(downloads, engine), settings, intros, refresher, SeedMover(downloads, engine, busy=lambda jid: bool(evaluation._running.get(jid))), presence=presence, peers=peers, emailv=emailv)
    api.google = google
    own = f"http://127.0.0.1:{port}"
    cherrypy.tools.ptorrent_guard = cherrypy.Tool("before_handler", guard(token, own, allowed, devices), priority=20)
    conf = {
        "/": {"tools.staticdir.on": os.path.isdir(site_dir), "tools.staticdir.dir": site_dir,
              "tools.staticdir.index": "index.html", "error_page.default": _json_error_page,
              "tools.response_headers.on": True, "tools.response_headers.headers": [("Cache-Control", "no-cache")]},   # the browser revalidates the page and scripts: a changed site is seen at once
        "/api": {"tools.staticdir.on": False, "tools.ptorrent_guard.on": True},
    }
    app = cherrypy.tree.mount(Root(api, PeerApi(peers)), "/", conf)
    return engine, app


def configure_server(port: int, threads: int = 8):
    """Bind 127.0.0.1 only; no autoreload, no screen or access log (the token can appear in an SSE query string)."""
    cherrypy.config.update({"server.socket_host": "127.0.0.1", "server.socket_port": port, "server.thread_pool": threads,
                            "engine.autoreload.on": False, "log.screen": False, "log.access_file": "",
                            "checker.on": False})


