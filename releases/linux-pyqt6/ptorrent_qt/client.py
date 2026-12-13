"""The daemon client: JSON-RPC over HTTP and the server-sent event stream. No Qt widget code, nothing here runs on the GUI thread.

Contract (releases/web/ptorrentd/app.py): ``POST /api/rpc`` JSON-RPC 2.0; ``GET /api/events?since=N&named=0`` SSE; every call
carries ``X-PTorrent-Token``. The page's own sequence (one ``snapshot``, then events folded in by ``seq``) is kept: this face
asks for a fresh snapshot when events arrive (at most one per ``MIN_GAP`` seconds) and on the daemon's regular STATE beat.
"""
import json
import os
import time
import urllib.error
import urllib.request

from .qt import QThread, pyqtSignal, QObject

DEFAULT_BASE = "http://127.0.0.1:8801"
DEFAULT_TOKEN_FILE = "~/.config/ptorrent/ptorrentd.token"
UA = "Mozilla/5.0 (X11; Linux x86_64) PTorrent-Qt/0.1"
MIN_GAP = 0.3


def _detail(ex):
    """The daemon's own words for an HTTP error (its JSON ``detail``), else the status line."""
    try:
        return str(json.load(ex).get("detail", ex.reason))
    except Exception:
        return f"HTTP {ex.code}: {ex.reason}"


class RpcError(Exception):
    def __init__(self, message, code=None, data=None):
        super().__init__(message)
        self.code, self.data = code, data


class Daemon:
    """Where the daemon is and the token to present. ``base`` is loopback; the token is read from its 0600 file at each call
    (the daemon may have been restarted with a new one)."""

    def __init__(self, base=None, token_file=None, token=None):
        self.base = (base or os.environ.get("PTORRENT_DAEMON") or DEFAULT_BASE).rstrip("/")
        self.token_file = os.path.expanduser(token_file or os.environ.get("PTORRENT_TOKEN_FILE") or DEFAULT_TOKEN_FILE)
        self._token = token
        self._id = 0

    @property
    def token(self):
        if self._token:
            return self._token
        try:
            with open(self.token_file, encoding="ascii") as f:
                return f.read(200).strip()
        except OSError:
            return ""

    def _req(self, path, body=None, timeout=15, method=None, raw=None, ctype=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        r = urllib.request.Request(self.base + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                   headers={"X-PTorrent-Token": self.token, "Content-Type": ctype or "application/json", "User-Agent": UA})
        return urllib.request.urlopen(r, timeout=timeout)

    def rpc(self, method, **params):
        """Call one engine verb; return its result or raise :class:`RpcError`."""
        self._id += 1
        try:
            with self._req("/api/rpc", {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}) as resp:
                out = json.load(resp)
        except urllib.error.HTTPError as ex:
            raise RpcError(f"HTTP {ex.code}: {ex.reason}", code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {ex}") from ex
        if "error" in out:
            e = out["error"]
            raise RpcError(e.get("message", "error"), e.get("code"), e.get("data"))
        return out.get("result")

    def get(self, path, timeout=15):
        """GET a JSON ``/api/...`` address (for example ``/api/downloads_status``)."""
        try:
            with self._req(path, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as ex:
            raise RpcError(_detail(ex), code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {ex}") from ex

    def post(self, path, body, timeout=30):
        try:
            with self._req(path, body, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as ex:
            raise RpcError(_detail(ex), code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {ex}") from ex

    def delete(self, path, timeout=30):
        try:
            with self._req(path, timeout=timeout, method="DELETE") as resp:
                return json.load(resp)
        except urllib.error.HTTPError as ex:
            raise RpcError(f"HTTP {ex.code}: {ex.reason}", code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {ex}") from ex

    def put_raw(self, path, data, ctype="application/octet-stream", timeout=60):
        """POST raw bytes (the avatar picture)."""
        try:
            with self._req(path, timeout=timeout, raw=data, ctype=ctype, method="POST") as resp:
                return json.load(resp)
        except urllib.error.HTTPError as ex:
            raise RpcError(f"HTTP {ex.code}: {ex.reason}", code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {ex}") from ex

    def alive(self):
        try:
            self.rpc("snapshot")
            return True
        except RpcError:
            return False


class EventThread(QThread):
    """Keeps the picture current: snapshot, then wait on the event stream and fetch a fresh snapshot when something happened.

    PGui contract: ``quit()`` (called when the Pharos window is minimized) stops this thread within about a second and
    ``start()`` (restore) begins again, so a minimized face does no network work.
    """
    snapshot = pyqtSignal(dict)
    event = pyqtSignal(dict)
    downloads = pyqtSignal(dict)
    connected = pyqtSignal(bool, str)

    def __init__(self, daemon, parent=None, downloads_every=30.0):
        super().__init__(parent)
        self.daemon, self.downloads_every = daemon, downloads_every
        self._stop = False
        self._wake = False

    def quit(self):  # noqa: A003 - QThread.quit, extended: this thread has no Qt event loop to quit
        """Ask the reader to stop; it notices within about a second (its sockets time out after 1 s). ``wait()`` after it."""
        self._stop = True
        self.requestInterruption()
        super().quit()

    def stop_and_wait(self, timeout_ms=12000):
        """Stop and wait until the OS thread has really ended. True if it did."""
        self.quit()
        return self.wait(timeout_ms)

    def refresh(self):
        """Ask for a fresh snapshot now (after the user's own action)."""
        self._wake = True

    def run(self):
        self._stop = False
        seq, last_snap, last_dl, ok = 0, 0.0, 0.0, None
        pending = True
        while not self._stop:
            try:
                resp = self.daemon._req(f"/api/events?since={seq}&named=0", timeout=1)      # a 1 s socket timeout: a stop request is noticed within about a second
            except RpcError:
                resp = None
            except (urllib.error.URLError, OSError) as ex:
                resp = None
                if ok is not False:
                    ok = False
                    self.connected.emit(False, f"daemon not reachable at {self.daemon.base}: {ex}")
                self._sleep(2.0)
                continue
            try:
                with resp:
                    while not self._stop:
                        now = time.monotonic()
                        if pending and now - last_snap >= MIN_GAP or self._wake:
                            self._wake = pending = False
                            last_snap = now
                            snap = self.daemon.rpc("snapshot")
                            seq = max(seq, int(snap.get("events_seq", seq)))
                            self.snapshot.emit(snap)
                            if ok is not True:
                                ok = True
                                self.connected.emit(True, self.daemon.base)
                        if now - last_dl >= self.downloads_every:
                            last_dl = now
                            self.downloads.emit(self.daemon.get("/api/downloads_status"))
                        try:
                            line = resp.readline()
                        except (TimeoutError, OSError):
                            continue                                 # idle: loop to look at the stop flag
                        if not line:
                            break                                    # stream closed: reconnect
                        if line.startswith(b"data:"):
                            try:
                                ev = json.loads(line[5:])
                            except ValueError:
                                continue
                            seq = max(seq, int(ev.get("seq", seq) or seq))
                            pending = True
                            self.event.emit(ev)
            except (RpcError, urllib.error.URLError, OSError, ValueError) as ex:
                if ok is not False:
                    ok = False
                    self.connected.emit(False, str(ex))
                self._sleep(2.0)

    def _sleep(self, s):
        end = time.monotonic() + s
        while not self._stop and time.monotonic() < end:
            time.sleep(0.1)


class CallGroup:
    """The calls one window has in flight. A window owns one; closing it refuses that window's new calls and ``drain`` waits for its running ones, and no other
    window is touched (PtolemyDesktop runs several faces in one process)."""

    def __init__(self):
        self.live = set()
        self.closed = False

    def close(self):
        self.closed = True

    def reopen(self):
        self.closed = False

    def in_flight(self):
        return [c for c in list(self.live) if c._t is not None and c._t.isRunning()]

    def drain(self, timeout_ms=15000):
        """Wait until every call in this group has really ended. True if all did within ``timeout_ms``."""
        import time
        end = time.monotonic() + timeout_ms / 1000
        for c in list(self.live):
            left = int(max(0, end - time.monotonic()) * 1000)
            if c._t is not None and not c._t.wait(left):
                return False
            self.live.discard(c)
        return True


class Call(QObject):
    """Run one blocking daemon call off the GUI thread; deliver ``ok(result)`` or ``err(message)`` on it.

    Lifecycle (a QThread must never be destroyed while it is still running: Qt aborts the whole process if it is):
    * ``finished`` is emitted while the OS thread is still unwinding, so the Call is released only after ``wait()`` has seen the thread really end;
    * its ``group`` (one per window) can ``drain`` to wait for every call in flight and ``close`` to refuse new ones while the window goes down.
    """
    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    default_group = CallGroup()          # for a call made outside any window
    errors = []                          # tracebacks of callbacks that raised: kept, never swallowed (Prime Directive #2); the test suite fails on any
    discarded = 0                        # answers that arrived after the widget that asked had been deleted: counted, not an error

    @staticmethod
    def _guard(fn):
        """Run a callback so that it can never take the process down. PyQt6 aborts on ANY uncaught exception in a slot, and an answer can arrive after the card, dialog or
        window that asked has been closed and deleted. That case is a discard; any other exception is recorded with its traceback and printed."""
        def run(*args):
            try:
                fn(*args)
            except RuntimeError as ex:
                if "has been deleted" in str(ex) or "already deleted" in str(ex):
                    Call.discarded += 1
                    return
                Call._record()
            except Exception:
                Call._record()
        return run

    @staticmethod
    def _record():
        import sys
        import traceback
        tb = traceback.format_exc()
        Call.errors.append(tb)
        print("ptorrent_qt: a call's callback raised (kept in Call.errors):\n" + tb, file=sys.stderr)

    def __init__(self, fn, ok=None, err=None, group=None):
        super().__init__()
        self._fn = fn
        self._t = None
        self.group = group or Call.default_group
        if self.group.closed:
            return                                        # refused: its window is shutting down
        if ok:
            self.done.connect(self._guard(ok))
        if err:
            self.failed.connect(self._guard(err))
        self._t = _CallThread(self)
        self.group.live.add(self)
        self._t.finished.connect(self._cleanup)
        self._t.start()

    def _cleanup(self):
        if self._t is not None:
            self._t.wait()                                # finished() fires before the OS thread has fully ended: wait for it
        self.group.live.discard(self)


class _CallThread(QThread):
    def __init__(self, call):
        super().__init__()
        self.call = call

    def run(self):
        try:
            r = self.call._fn()
        except Exception as ex:                           # reported to the user, never swallowed
            self.call.failed.emit(f"{type(ex).__name__}: {ex}")
        else:
            self.call.done.emit(r)
