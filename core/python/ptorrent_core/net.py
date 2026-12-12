"""The I/O layer libptorrent deliberately parks: robots.txt gate, a per-host
queue with one delay clock, an HTTP client with gzip + conditional GET + Range
resume, and the whole-internet network gate.

Nothing here is bypassable from a downloaded .ptorrent: `respect_robots:false`
is refused for inbox-origin jobs by crawl.py; this module always consults
`RobotsCache.can_fetch` before a request.
"""
from __future__ import annotations

import gzip
import os
import json
import random
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass, field

from . import useragent
from ._util import now_iso, sha256_bytes

_PROBE_HOSTS = [("8.8.8.8", 53), ("1.1.1.1", 53)]


def internet_up(timeout: float = 3.0) -> bool:
    for host, port in _PROBE_HOSTS:
        try:
            s = socket.create_connection((host, port), timeout=timeout)
            s.close()
            return True
        except OSError:
            continue
    return False


class NetworkGate:
    """Blocks the caller while the whole internet is unreachable. Never aborts."""

    def __init__(self, on_state=None, check_interval: float = 10.0):
        self._on_state = on_state or (lambda up: None)
        self._interval = check_interval
        self._down_since: float | None = None

    def wait(self, cancel=None) -> None:
        first = True
        while not (cancel and cancel.is_set()):
            if internet_up():
                if self._down_since is not None:
                    self._on_state(True)
                    self._down_since = None
                return
            if first:
                self._down_since = time.time()
                self._on_state(False)
                first = False
            time.sleep(self._interval)


# ── robots.txt ─────────────────────────────────────────────────────────────

@dataclass
class RobotsInfo:
    parser: urllib.robotparser.RobotFileParser | None
    fetched_at: float
    reachable: bool
    crawl_delay: float | None = None
    sitemaps: list = field(default_factory=list)


class RobotsCache:
    TTL = 24 * 3600

    def __init__(self, ua: str, timeout: float = 8.0):
        self.ua = ua
        self.timeout = timeout
        self._cache: dict[str, RobotsInfo] = {}
        self._lock = threading.Lock()

    def _host_key(self, url: str) -> str:
        p = urllib.parse.urlparse(url)
        return f"{p.scheme}://{p.netloc}"

    def _fetch(self, host_key: str) -> RobotsInfo:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(host_key + "/robots.txt")
        reachable = True
        try:
            req = urllib.request.Request(iri_to_uri(host_key) + "/robots.txt",
                                         headers={"User-Agent": self.ua})
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read(512_000).decode("utf-8", "replace")
            rp.parse(body.splitlines())
            sitemaps = [ln.split(":", 1)[1].strip()
                        for ln in body.splitlines()
                        if ln.lower().startswith("sitemap:")]
        except Exception:
            reachable = False
            sitemaps = []
            rp = None
        delay = None
        if rp is not None:
            try:
                d = rp.crawl_delay(self.ua)
                delay = float(d) if d is not None else None
            except Exception:
                delay = None
        return RobotsInfo(rp, time.time(), reachable, delay, sitemaps)

    def info(self, url: str) -> RobotsInfo:
        hk = self._host_key(url)
        with self._lock:
            got = self._cache.get(hk)
            if got and (time.time() - got.fetched_at) < self.TTL:
                return got
            got = self._fetch(hk)
            self._cache[hk] = got
            return got

    def can_fetch(self, robots_ua: str, url: str, on_unreachable: str = "allow") -> tuple[bool, str]:
        """Returns (allowed, robots_state). robots_ua is the bare product token."""
        inf = self.info(url)
        if not inf.reachable or inf.parser is None:
            allowed = on_unreachable == "allow"
            return allowed, ("unreachable_allowed" if allowed else "unreachable_denied")
        try:
            ok = inf.parser.can_fetch(robots_ua, url)
        except Exception:
            ok = on_unreachable == "allow"
            return ok, ("unreachable_allowed" if ok else "unreachable_denied")
        return ok, ("allowed" if ok else "denied")


# ── per-host scheduler ─────────────────────────────────────────────────────

_SHARED_SEM: dict = {}
_SHARED_NEXT_OK: dict = {}
_SHARED_DELAY: dict = {}
_SHARED_ROBOTS: dict = {}          # robots.txt Crawl-delay per host: a machine's own rate never goes under it

HOST_RATES_FILE = "host_rates.json"


def load_host_rates(base_dir: str) -> dict:
    """THIS MACHINE's own pace for named hosts: ``<engine>/host_rates.json``, {"host": {"delay_s": 1.0, "why": "..."}}.  It is never part of a .ptorrent (a shared file must not
    carry one person's rate class).  It replaces the job's delay for exactly that host, never going under that host's robots.txt Crawl-delay.  Damaged or absent: no overrides."""
    try:
        with open(os.path.join(os.path.expanduser(base_dir), HOST_RATES_FILE), encoding="utf-8") as f:
            d = json.load(f)
        return {h.lower(): float(v["delay_s"]) for h, v in d.items() if float(v["delay_s"]) > 0}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}

_SHARED_LOCK = threading.Lock()


def reset_shared_host_state() -> None:
    """Forget every host's pacing (for tests; a running daemon never needs this)."""
    with _SHARED_LOCK:
        _SHARED_SEM.clear(); _SHARED_NEXT_OK.clear(); _SHARED_DELAY.clear(); _SHARED_ROBOTS.clear()


class HostQueue:
    """One delay clock per host + a per-host concurrency semaphore + a global cap.

    Usage:
        with sched.slot(url):
            ... do the request ...
        sched.penalise(url, seconds)   # after a 429/503/Retry-After
    """

    def __init__(self, default_delay_s: float = 1.0, max_delay_s: float = 30.0,
                 per_host: int = 1, global_concurrency: int = 8, jitter: bool = True, host_rates: dict | None = None):
        self.host_rates = host_rates or {}
        self.default_delay = default_delay_s
        self.max_delay = max_delay_s
        self.per_host = max(1, per_host)
        self.jitter = jitter
        self._global = threading.BoundedSemaphore(max(1, global_concurrency))
        # Host pacing is PROCESS-WIDE: every HostQueue (one per crawl job) shares one clock, one slot and one delay per host, so N jobs aimed at the same host together keep the host's
        # delay (5 s means one request every 5 s to that host, not one per job). Before 2026-11-30 each job had its own and four jobs hit one host four times as often.
        self._host_sem = _SHARED_SEM
        self._next_ok = _SHARED_NEXT_OK
        self._host_delay = _SHARED_DELAY
        self._lock = _SHARED_LOCK

    def _host(self, url: str) -> str:
        return urllib.parse.urlparse(url).netloc.lower()

    def set_host_delay(self, url: str, crawl_delay: float | None) -> None:
        h = self._host(url)
        d = self.default_delay if not crawl_delay else min(float(crawl_delay), self.max_delay)
        with self._lock:
            if crawl_delay:
                _SHARED_ROBOTS[h] = min(float(crawl_delay), self.max_delay)
            self._host_delay[h] = max(d, self._host_delay.get(h, 0.0))               # the slowest wish of any job on this host wins

    def penalise(self, url: str, seconds: float) -> None:
        h = self._host(url)
        with self._lock:
            self._next_ok[h] = max(self._next_ok.get(h, 0.0), time.time() + seconds)

    class _Slot:
        def __init__(self, q, url):
            self.q, self.url = q, url

        def __enter__(self):
            self.q._acquire(self.url)
            return self

        def __exit__(self, *exc):
            self.q._release(self.url)

    def slot(self, url: str) -> "_Slot":
        return HostQueue._Slot(self, url)

    def _acquire(self, url: str, cancel=None):
        h = self._host(url)
        with self._lock:
            sem = self._host_sem.setdefault(h, threading.BoundedSemaphore(self.per_host))
            delay = max(self._host_delay.get(h, 0.0), self.default_delay)
            if h in self.host_rates:                        # this machine's own pace for this host
                delay = max(self.host_rates[h], _SHARED_ROBOTS.get(h, 0.0))
        self._global.acquire()
        sem.acquire()
        while True:
            with self._lock:
                wait = self._next_ok.get(h, 0.0) - time.time()
            if wait <= 0:
                break
            if cancel and cancel.is_set():
                break
            time.sleep(min(wait, 1.0))
        with self._lock:
            j = random.uniform(0, delay * 0.25) if self.jitter else 0.0
            self._next_ok[h] = time.time() + delay + j

    def _release(self, url: str):
        h = self._host(url)
        with self._lock:
            sem = self._host_sem.get(h)
        if sem is not None:
            try:
                sem.release()
            except ValueError:
                pass
        try:
            self._global.release()
        except ValueError:
            pass


# ── HTTP client ────────────────────────────────────────────────────────────

def iri_to_uri(url: str) -> str:
    """The ASCII form of a web address, as HTTP requires. A page title such as ``Wacław_Sierpiński`` is a legal address for a person and for a browser, but ``urllib`` writes the request line
    in ASCII and raised UnicodeEncodeError on the "ł" (2026-12-01, Prime Directive III part 4). Non-ASCII characters in the path, query and fragment are percent-encoded (UTF-8); anything
    already percent-encoded is left alone; a non-ASCII host name becomes IDNA (punycode). An address that is already ASCII is returned unchanged."""
    if url.isascii():
        return url
    u = urllib.parse.urlsplit(url)
    host = u.hostname or ""
    try:
        host_ascii = host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        host_ascii = host
    netloc = u.netloc.replace(host, host_ascii, 1) if host else u.netloc
    q = lambda part: urllib.parse.quote(part, safe="%/:@!$&'()*+,;=-._~")
    return urllib.parse.urlunsplit((u.scheme, netloc, q(u.path), urllib.parse.quote(u.query, safe="%/:@!$&'()*+,;=?-._~"), q(u.fragment)))


@dataclass
class HttpResponse:
    url: str
    status: int
    headers: dict
    body: bytes
    from_cache: bool = False       # True on a 304 unchanged
    sha256: str = ""


class HttpClient:
    def __init__(self, ua: str, accept_language: str = "en",
                 timeout: float = 15.0, max_bytes: int = 64_000_000,
                 from_header: str | None = None, etag_store=None, login=None):
        self.login = login          # wikimedia_login.WikimediaLogin or None: Bearer header / session cookies, for Wikipedia hosts only and only when switched on
        self.ua = ua
        self.accept_language = accept_language
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.from_header = from_header
        self.etag = etag_store   # db.DB or None

    def _headers(self, url: str, accept: list[str], extra: dict | None) -> dict:
        h = {
            "User-Agent": useragent.for_url(url, self.ua),     # Wikipedia gets the Wikipedia User-Agent Protocol string
            "Accept": ",".join(accept) if accept else "*/*",
            "Accept-Language": self.accept_language,
            "Accept-Encoding": "gzip, deflate",
        }
        if self.from_header:
            h["From"] = self.from_header
        if self.etag is not None:
            row = self.etag.query_one(
                "SELECT etag,last_modified FROM etag_cache WHERE url=?", (url,))
            if row:
                if row["etag"]:
                    h["If-None-Match"] = row["etag"]
                if row["last_modified"]:
                    h["If-Modified-Since"] = row["last_modified"]
        if self.login is not None:
            h.update(self.login.headers_for(url))
        if extra:
            h.update(extra)
        return h

    @staticmethod
    def _decompress(data: bytes, enc: str, limit: int) -> bytes:
        """Unzip completely or raise.  Raw compressed bytes are never handed on as the page."""
        enc = (enc or "").lower()
        if enc not in ("gzip", "x-gzip", "deflate"):
            return data
        out, rest = b"", data
        try:
            while True:
                wbits = 31 if enc != "deflate" else (15 if rest[:1] == b"x" else -zlib.MAX_WBITS)
                d = zlib.decompressobj(wbits)
                out += d.decompress(rest, limit + 1 - len(out))
                if len(out) > limit:
                    raise TooLarge(f"page is larger than max_bytes_per_page ({limit:,}) once unzipped")
                if not d.eof:
                    raise NetError("compressed answer is cut short")
                rest = d.unused_data
                if enc == "deflate" or rest[:2] != b"\x1f\x8b":
                    return out
        except zlib.error as e:
            raise NetError(f"answer could not be unzipped: {e}") from None

    def get(self, url: str, accept: list[str] | None = None,
            extra_headers: dict | None = None) -> HttpResponse:
        headers = self._headers(url, accept or [], extra_headers)
        req = urllib.request.Request(iri_to_uri(url), headers=headers)
        try:
            op = self.login.opener_for(url) if self.login is not None else None
            with (op.open(req, timeout=self.timeout) if op else urllib.request.urlopen(req, timeout=self.timeout)) as r:
                raw = r.read(self.max_bytes + 1)
                if len(raw) > self.max_bytes:              # never keep the first part of a page and call it the page
                    raise TooLarge(f"page is larger than max_bytes_per_page ({self.max_bytes:,})")
                length = r.headers.get("Content-Length")
                if length and length.isdigit() and len(raw) < int(length):
                    raise NetError(f"answer cut short: {len(raw):,} of {int(length):,} bytes")
                enc = r.headers.get("Content-Encoding", "")
                body = self._decompress(raw, enc, self.max_bytes)
                resp = HttpResponse(url, r.status, dict(r.headers), body)
        except urllib.error.HTTPError as e:
            if e.code == 304:
                row = self.etag.query_one(
                    "SELECT sha256 FROM etag_cache WHERE url=?", (url,)) if self.etag else None
                return HttpResponse(url, 304, dict(e.headers or {}), b"",
                                    from_cache=True, sha256=(row["sha256"] if row else ""))
            return HttpResponse(url, e.code, dict(e.headers or {}), b"")
        except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
            raise NetError(str(e)) from None

        resp.sha256 = sha256_bytes(resp.body)
        if self.etag is not None and resp.status == 200:
            self.etag.execute(
                "INSERT INTO etag_cache(url,etag,last_modified,sha256,resolved_via,fetched_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
                "etag=excluded.etag,last_modified=excluded.last_modified,"
                "sha256=excluded.sha256,fetched_at=excluded.fetched_at",
                (url, resp.headers.get("ETag"), resp.headers.get("Last-Modified"),
                 resp.sha256, None, now_iso()))
        return resp


class NetError(Exception):
    pass


class TooLarge(ValueError):
    """The same every time: the crawler marks the item ERROR without retrying."""
