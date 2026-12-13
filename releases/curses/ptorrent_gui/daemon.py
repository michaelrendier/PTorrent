"""The curses face's connection to ``ptorrentd``: standard library only.

* :class:`Daemon`: JSON-RPC at ``/api/rpc``, plain JSON at ``/api/<name>``, raw bytes, with the token in ``X-PTorrent-Token`` and a Mozilla user agent.
* :class:`EventStream`: a thread reading ``/api/events`` (server-sent events). It stops gracefully: a stop flag, a socket timeout of one second, the socket closed
  from the stopping thread, and a join: no thread outlives :meth:`Store.stop`.
* :class:`Store`: the one picture of the daemon the UI reads (snapshot, downloads status, link state, event log, messages). The UI never touches the network:
  it asks the store, and user actions run on worker threads (:meth:`Store.act`) that answer as messages.

Face rule (Cody, 2026-12-12): threads stop gracefully; nothing calls back into a screen that has gone.
"""
from __future__ import annotations

import collections
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) PTorrent-curses/0.5"
DEFAULT_BASE = "http://127.0.0.1:8801"
DEFAULT_TOKEN_FILE = "~/.config/ptorrent/ptorrentd.token"
LOG_KEEP = 5000


class RpcError(Exception):
    def __init__(self, message, code=None, data=None):
        super().__init__(message)
        self.code, self.data = code, data


def _detail(ex) -> str:
    try:
        return str(json.load(ex).get("detail", ex.reason))
    except Exception:  # noqa: BLE001
        return f"HTTP {getattr(ex, 'code', '?')}: {getattr(ex, 'reason', ex)}"


class Daemon:
    """Where the daemon is and the token to present. The token is read from its 0600 file at each call (the daemon may have restarted with a new one)."""

    def __init__(self, base=None, token=None, token_file=None):
        self.base = (base or os.environ.get("PTORRENT_DAEMON") or DEFAULT_BASE).rstrip("/")
        if "://" not in self.base:
            self.base = "http://" + self.base
        self._token = token or os.environ.get("PTORRENT_TOKEN")
        self.token_file = os.path.expanduser(token_file or os.environ.get("PTORRENT_TOKEN_FILE") or DEFAULT_TOKEN_FILE)
        self._id = 0
        self._lock = threading.Lock()

    @property
    def token(self) -> str:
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

    def _call(self, path, **kw):
        try:
            with self._req(path, **kw) as resp:
                return resp.read()
        except urllib.error.HTTPError as ex:
            raise RpcError(_detail(ex), code=ex.code) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise RpcError(f"daemon not reachable at {self.base}: {getattr(ex, 'reason', ex)}") from ex

    def rpc(self, method, **params):
        with self._lock:
            self._id += 1
            rid = self._id
        out = json.loads(self._call("/api/rpc", body={"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) or b"null")
        if isinstance(out, dict) and "error" in out:
            e = out["error"]
            raise RpcError(e.get("message", "error"), e.get("code"), e.get("data"))
        return (out or {}).get("result")

    def get(self, path, timeout=15):
        return json.loads(self._call(path, timeout=timeout) or b"null")

    def post(self, path, body, timeout=30):
        return json.loads(self._call(path, body=body, timeout=timeout) or b"{}")

    def delete(self, path, timeout=30):
        return json.loads(self._call(path, method="DELETE", timeout=timeout) or b"{}")

    def get_bytes(self, path, timeout=30):
        return self._call(path, timeout=timeout)

    def put_raw(self, path, data, ctype="application/octet-stream", timeout=60):
        return json.loads(self._call(path, raw=data, ctype=ctype, method="POST", timeout=timeout) or b"{}")

    def alive(self) -> bool:
        try:
            self.rpc("snapshot")
            return True
        except RpcError:
            return False

    def probe(self) -> str:
        """'ok', 'unauthorized' (a daemon answered but refuses this token) or 'down' (nothing answers)."""
        try:
            self.rpc("snapshot")
            return "ok"
        except RpcError as ex:
            return "unauthorized" if ex.code in (401, 403) else "down"


class EventStream(threading.Thread):
    """Reads ``/api/events`` and calls ``on_event(dict)`` for each event; ``on_state(ok, text)`` when the link changes.

    Stopping: :meth:`stop` sets the flag and closes the response from the calling thread, so a blocked read ends at once; the socket timeout (1 s) is the backstop;
    ``join`` after it returns only when the thread has really ended. Reconnects with a short pause until stopped."""

    def __init__(self, daemon: Daemon, on_event, on_state, since: int = 0):
        super().__init__(name="ptorrent-events", daemon=True)
        self.d, self.on_event, self.on_state, self.since = daemon, on_event, on_state, since
        self._halt = threading.Event()
        self._resp = None
        self._rlock = threading.Lock()

    def stop(self, timeout: float = 5.0) -> bool:
        self._halt.set()
        with self._rlock:
            r = self._resp
        if r is not None:
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass
        if self.is_alive():
            self.join(timeout)
        return not self.is_alive()

    def run(self):
        up = None
        while not self._halt.is_set():
            try:
                resp = self.d._req(f"/api/events?since={self.since}&named=0", timeout=1)
            except urllib.error.HTTPError as ex:
                self._state(False, _detail(ex), up); up = False
                self._pause(2.0)
                continue
            except (urllib.error.URLError, OSError) as ex:
                self._state(False, f"daemon not reachable at {self.d.base}: {getattr(ex, 'reason', ex)}", up); up = False
                self._pause(2.0)
                continue
            with self._rlock:
                self._resp = resp
            try:
                self._state(True, self.d.base, up); up = True
                while not self._halt.is_set():
                    try:
                        line = resp.readline()
                    except (TimeoutError, socket.timeout):
                        continue                                # a quiet stream: loop to look at the stop flag
                    except Exception:  # noqa: BLE001  stop() closed the response under us (http.client then raises AttributeError/ValueError), or the link broke
                        if self._halt.is_set():
                            break                               # a requested stop is a clean exit, not an error
                        break                                   # a broken link: leave the loop, reconnect
                    if not line:
                        break                                   # closed: reconnect
                    if line.startswith(b"data:"):
                        try:
                            ev = json.loads(line[5:])
                        except ValueError:
                            continue
                        seq = ev.get("seq")
                        if isinstance(seq, int):
                            self.since = max(self.since, seq)
                        self.on_event(ev)
            finally:
                with self._rlock:
                    self._resp = None
                try:
                    resp.close()
                except Exception:  # noqa: BLE001
                    pass
            self._pause(0.3)

    def _state(self, ok, text, was):
        if was is not ok:
            self.on_state(ok, text)

    def _pause(self, s):
        self._halt.wait(s)


class Store:
    """What the UI reads. ``version`` increments on every change so a draw loop can redraw only when something happened."""

    MIN_GAP = 0.3

    def __init__(self, daemon: Daemon, heartbeat_s: float = 30.0, downloads_s: float = 30.0):
        self.d = daemon
        self.lock = threading.RLock()
        self.version = 0
        self.snap: dict = {}
        self.jobs: list = []
        self.identity: dict = {}
        self.downloads: dict = {}
        self.presence: dict = {}
        self.link_ok: bool | None = None
        self.link_text = "connecting…"
        self.log: collections.deque = collections.deque(maxlen=LOG_KEEP)
        self.messages: collections.deque = collections.deque(maxlen=200)
        self.heartbeat_s, self.downloads_s = heartbeat_s, downloads_s
        self.last_input = time.monotonic()
        self._stream: EventStream | None = None
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._dirty = threading.Event()
        self._closed = False
        self._tlock = threading.Lock()

    # ── life cycle ──
    def start(self):
        self._stop.clear()
        self._stream = EventStream(self.d, self._on_event, self._on_state)
        self._stream.start()
        t = threading.Thread(target=self._pump, name="ptorrent-store", daemon=True)
        t.start()
        self._threads.append(t)

    def stop(self, timeout: float = 5.0) -> bool:
        """Stop everything this store started and wait for it. True if every thread really ended. After this, :meth:`act` refuses."""
        self._closed = True
        self._stop.set()
        self._dirty.set()
        ok = True
        if self._stream is not None:
            ok = self._stream.stop(timeout) and ok
        end = time.monotonic() + timeout
        with self._tlock:
            threads = list(self._threads)
        for t in threads:
            if t is not threading.current_thread():
                t.join(max(0.0, end - time.monotonic()))
                ok = (not t.is_alive()) and ok
        return ok

    def alive_threads(self) -> list[str]:
        with self._tlock:
            return [t.name for t in self._threads if t.is_alive()] + ([self._stream.name] if self._stream is not None and self._stream.is_alive() else [])

    # ── the pump: snapshot when events say so, downloads and presence on their clocks ──
    def _pump(self):
        last_dl = last_hb = 0.0
        last_snap = 0.0
        self._dirty.set()
        while not self._stop.is_set():
            self._dirty.wait(0.5)
            now = time.monotonic()
            try:
                if self._dirty.is_set() and now - last_snap >= self.MIN_GAP:
                    self._dirty.clear()
                    last_snap = now
                    self.refresh_snapshot()
                if now - last_dl >= self.downloads_s:
                    last_dl = now
                    self._set("downloads", self.d.get("/api/downloads_status"))
                if now - last_hb >= self.heartbeat_s:
                    last_hb = now
                    idle = int(time.monotonic() - self.last_input)
                    self._set("presence", self.d.post("/api/presence_api", {"action": "heartbeat", "focused": True, "idle_s": idle}))
            except RpcError as ex:
                self._on_state(False, str(ex))
            except Exception as ex:  # noqa: BLE001
                self.say(f"store: {type(ex).__name__}: {ex}", bad=True)

    def refresh_snapshot(self):
        s = self.d.rpc("snapshot")
        with self.lock:
            self.snap = s or {}
            self.jobs = list(self.snap.get("jobs", []))
            self.identity = self.snap.get("identity") or {}
            self.version += 1

    def bump(self):
        """Something a window shows changed: let the draw loop re-read it."""
        with self.lock:
            self.version += 1

    def refresh_now(self):
        self._dirty.set()

    def _set(self, name, value):
        with self.lock:
            setattr(self, name, value)
            self.version += 1

    def _on_event(self, ev):
        with self.lock:
            if "seq" in ev:
                self.log.append(ev)
            self.version += 1
        self._dirty.set()

    def _on_state(self, ok, text):
        with self.lock:
            self.link_ok, self.link_text = ok, text
            self.version += 1
        if ok:
            self._dirty.set()

    # ── messages and actions ──
    def say(self, text: str, bad: bool = False):
        with self.lock:
            self.messages.append((time.monotonic(), text, bad))
            self.version += 1

    def pop_message(self):
        with self.lock:
            return self.messages.popleft() if self.messages else None

    def touch(self):
        self.last_input = time.monotonic()

    def act(self, label: str, fn, ok_msg: str = "", then=None):
        """Run ``fn(daemon)`` on a worker thread; its result or error comes back as a message, never into a screen. ``then(result)`` runs on the worker."""
        if self._closed:
            return None

        def run():
            try:
                r = fn(self.d)
                if ok_msg:
                    self.say(ok_msg)
                if then:
                    then(r)
                self.refresh_now()
            except RpcError as ex:
                self.say(f"{label}: {ex}", bad=True)
            except Exception as ex:  # noqa: BLE001
                self.say(f"{label}: {type(ex).__name__}: {ex}", bad=True)
        t = threading.Thread(target=run, name=f"ptorrent-act-{label}", daemon=True)
        with self._tlock:
            self._threads = [x for x in self._threads if x.is_alive()] + [t]
        t.start()
        return t

    def call(self, fn, default=None):
        """A short read on the calling thread (a window filling itself): ``fn(daemon)`` or ``default`` plus a message on failure."""
        try:
            return fn(self.d)
        except RpcError as ex:
            self.say(str(ex), bad=True)
        except Exception as ex:  # noqa: BLE001
            self.say(f"{type(ex).__name__}: {ex}", bad=True)
        return default
