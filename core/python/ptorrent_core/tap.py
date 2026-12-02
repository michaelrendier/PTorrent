"""The ``tap_adql`` source adapter: read rows from an IVOA TAP service with an ADQL query, one row at a time, for in-situ evaluation (Cody 2026-12-01).

In situ means the answer never materialises here: rows are parsed as they arrive, handed to the evaluator one by one and dropped; memory does not grow with the size of the answer.

TWO WAYS TO ASK (``source.tap_mode``: "sync", "async" or "auto"; default "auto" = async when ``max_rows`` > 100 000, else sync)
  sync   ``POST <endpoint>/sync``: the query runs and the answer comes back on the SAME connection. Simple, but the connection must stay open while the service computes and while
         the rows arrive, and services cut sync queries short (typically 1 to 2 minutes) or cap their rows.
  async  The IVOA Universal Worker Service pattern: ``POST <endpoint>/async`` creates a JOB on the service (we get its address), ``PHASE=RUN`` starts it, and we poll ``<job>/phase``
         (PENDING, QUEUED, EXECUTING, COMPLETED / ERROR / ABORTED). No connection is held while the service works, so a closed laptop does not matter. When COMPLETED the answer is a FIXED
         result at ``<job>/results/result`` that can be read again; when we are done the job is deleted from the service.

FAULT TOLERANCE (what happens when something breaks)
  * Connecting (both modes): 3 tries with back-off; 429/5xx honour Retry-After.
  * async, stream breaks (network drop, laptop sleep): the SAME fixed result is read again and the rows already evaluated are skipped exactly, up to 8 times with growing waits (5 s to 5 min).
  * async, daemon restart or crash: ``<engine>/tmp/<job>.tap.json`` holds the remote job address and, every 20 000 rows, the rows evaluated so far and the evaluator's tally; started again, the job
    re-attaches to the same remote job (it does not ask the service to compute again) and carries on from the checkpoint. The checkpoint is tied to the query: a changed query starts fresh.
  * async, the service has deleted the job (they expire): nothing can be continued exactly, so the checkpoint is dropped and the job says so; starting again runs the query again.
  * sync, stream breaks: the answer to a repeated, capped query is not reproducible (seen at IRSA), so rows cannot be skipped. The WHOLE evaluation restarts from zero (the partial tally is
    thrown away: nothing is recorded until the end, so nothing is counted twice), up to 3 attempts. That is the reason to prefer async for anything big.
  * Abort: the remote job is deleted and the checkpoint dropped. Pause holds the stream between rows (or between polls).

WHAT IT REPORTS, HONESTLY (``report()``, written into the result as ``source``): rows read, the query, the mode, how many times it retried or restarted, whether it resumed from a checkpoint, and
whether the answer was TRUNCATED (the service's OVERFLOW flag, or the row count reached ``max_rows``): a capped answer is a subset in the service's own order, not a random sample.

SAFETY: SELECT only; http(s) without credentials; ``max_rows`` 1 to 10 000 000; a job that did not originate here (``trusted`` false) may not target loopback, private or link-local addresses;
the service may redirect only within its own host and may not point us at another address for the job; every request carries a Mozilla user agent.
"""
from __future__ import annotations

import csv
import hashlib
import http.client
import io
import ipaddress
import json
import math
import os
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Iterator

from ._util import now_iso
from .errors import PtErr, PtError

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 tap-adql"
DEFAULT_MAX_ROWS, HARD_MAX_ROWS, ASYNC_ABOVE = 10_000, 10_000_000, 100_000
STREAM_RETRY_WAITS = (5, 10, 20, 40, 80, 160, 300, 300)            # async: waits (s) before each re-read of the result after a break
DEFAULT_WAIT_S = 6 * 3600
_NUMERIC = {"double", "float"}
_INTEGER = {"int", "short", "long", "unsignedByte"}
_FINISHED = ("COMPLETED", "ERROR", "ABORTED", "ARCHIVED")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _cast(text, datatype: str):
    t = None if text is None else text.strip()
    if t in (None, ""):
        return None
    try:
        if datatype in _NUMERIC:
            v = float(t)
            return v if math.isfinite(v) else None
        if datatype in _INTEGER:
            return int(t)
        if datatype == "boolean":
            return t.lower() in ("t", "true", "1")
    except ValueError:
        return None
    return t


def _csv_value(t: str):
    if t == "":
        return None
    try:
        v = float(t)
        return v if math.isfinite(v) else None
    except ValueError:
        return t


class _Raw(io.RawIOBase):
    """The body of an HTTP response, with one extra check. ``http.client`` reports a fixed-length body that ends early (a dropped connection, a laptop that slept) as a CLEAN end of data, so a
    truncated CSV answer would pass as complete: here the bytes received are compared with Content-Length at the end and a shortfall raises IncompleteRead."""
    def __init__(self, resp):
        super().__init__()
        self.resp, self.total = resp, 0
        cl = resp.headers.get("Content-Length")
        self.expect = int(cl) if cl and cl.isdigit() and "chunked" not in (resp.headers.get("Transfer-Encoding") or "").lower() else None

    def readable(self):
        return True

    def readinto(self, b):
        d = self.resp.read(len(b))
        if not d:
            if self.expect is not None and self.total < self.expect:
                raise http.client.IncompleteRead(b"", self.expect - self.total)
            return 0
        b[:len(d)] = d
        self.total += len(d)
        return len(d)

    def close(self):
        try:
            self.resp.close()
        finally:
            super().close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """A service may move a result around inside its own host; it may not send us to another one."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class TapCheckpoint:
    """``<engine>/tmp/<job>.tap.json``: the remote job's address and how far the evaluation got. Bound to the query by ``key``; written atomically."""
    def __init__(self, path: str, key: str):
        self.path, self.key = path, key

    def load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) and d.get("key") == self.key else {}
        except (OSError, ValueError):
            return {}

    def update(self, **kw) -> None:
        d = self.load() or {"key": self.key}
        d.update(kw, updated=now_iso())
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path) or ".", prefix=".tap-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, self.path)

    def drop(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass


def query_key(endpoint: str, query: str, max_rows: int, fmt: str) -> str:
    return hashlib.sha256(f"{endpoint}\n{query}\n{max_rows}\n{fmt}".encode()).hexdigest()[:20]


class TapAdapter:
    def __init__(self, source: dict, *, allow_private: bool = False, timeout: float = 120.0, sleep=None, checkpoint: TapCheckpoint | None = None,
                 retry_waits=None, poll_s: float = 3.0, max_poll_s: float = 30.0):
        if not isinstance(source, dict):
            raise PtError(PtErr.E_PARSE, "source must be an object")
        self.source, self.allow_private, self.timeout = source, allow_private, timeout
        self.sleep = sleep or (lambda secs: time.sleep(secs))                 # looked up when used, so a test can replace time.sleep
        self.retry_waits = tuple(STREAM_RETRY_WAITS if retry_waits is None else retry_waits)
        self.poll_s, self.max_poll_s = poll_s, max_poll_s
        self.endpoint = self._endpoint(source.get("endpoint"))
        self.query = self._query(source.get("query"))
        mr = source.get("max_rows", DEFAULT_MAX_ROWS)
        if isinstance(mr, bool) or not isinstance(mr, int) or not 1 <= mr <= HARD_MAX_ROWS:
            raise PtError(PtErr.E_INVAL, f"source.max_rows must be a whole number from 1 to {HARD_MAX_ROWS:,}")
        self.max_rows = mr
        self.format = (source.get("format") or "votable").lower()
        if self.format not in ("votable", "csv"):
            raise PtError(PtErr.E_UNSUPPORTED, f"source.format {self.format!r} is not supported by tap_adql here (votable or csv)")
        tm = (source.get("tap_mode") or "auto").lower()
        if tm not in ("auto", "sync", "async"):
            raise PtError(PtErr.E_INVAL, "source.tap_mode must be auto, sync or async")
        self.mode = tm if tm != "auto" else ("async" if mr > ASYNC_ABOVE else "sync")
        ws = source.get("async_wait_s", DEFAULT_WAIT_S)
        if isinstance(ws, bool) or not isinstance(ws, (int, float)) or not 1 <= ws <= 7 * 86400:
            raise PtError(PtErr.E_INVAL, "source.async_wait_s must be from 1 second to 7 days")
        self.wait_s = float(ws)
        self.key = query_key(self.endpoint, self.query, mr, self.format)
        self.ck = checkpoint
        self.rows_read = 0                    # rows handed to the evaluator, INCLUDING those evaluated before a restart
        self.resumed_from, self.stream_retries, self.restarts = 0, 0, 0
        self.server_overflow, self.started, self.finished, self.cancelled, self.stream_broke = False, "", "", False, False
        self.remote_job, self.last_phase = "", ""
        self._ev = lambda kind, payload: None
        self._open_redirecting = urllib.request.build_opener(_SameHostRedirect).open
        self._open_plain = urllib.request.build_opener(_NoRedirect).open

    # ── checks on what the file asks for ──
    def _endpoint(self, ep) -> str:
        if not isinstance(ep, str) or not ep.strip():
            raise PtError(PtErr.E_PARSE, "source.endpoint (the TAP service address) is required")
        u = urllib.parse.urlsplit(ep.strip())
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise PtError(PtErr.E_PARSE, "source.endpoint must be an http(s) address with no credentials, query or #fragment")
        if not self.allow_private:
            self._refuse_private(u.hostname)
        return ep.strip().rstrip("/")

    def _refuse_private(self, host: str) -> None:
        addrs: list[str] = []
        try:
            ipaddress.ip_address(host)
            addrs = [host]
        except ValueError:
            if host.lower() == "localhost" or host.lower().endswith(".localhost"):
                addrs = ["127.0.0.1"]
            else:
                try:
                    addrs = [i[4][0] for i in socket.getaddrinfo(host, None)]
                except OSError:
                    addrs = []
        for a in addrs:
            ip = ipaddress.ip_address(a.split("%")[0])
            if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                raise PtError(PtErr.E_INVAL, f"source.endpoint {host!r} is on this machine or a private network: a job that did not originate here may not query it")

    @staticmethod
    def _query(q) -> str:
        if not isinstance(q, str) or not q.strip():
            raise PtError(PtErr.E_PARSE, "source.query (an ADQL SELECT) is required")
        q = q.strip()
        if not q.upper().startswith("SELECT") or ";" in q.rstrip(";"):
            raise PtError(PtErr.E_INVAL, "source.query must be a single ADQL SELECT")
        return q.rstrip(";")

    def _same_host(self, url: str) -> bool:
        return urllib.parse.urlsplit(url).netloc == urllib.parse.urlsplit(self.endpoint).netloc

    # ── HTTP ──
    def _form(self, extra=None) -> bytes:
        f = {"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": self.query, "MAXREC": str(self.max_rows), "FORMAT": "text/csv" if self.format == "csv" else "votable"}
        f.update(extra or {})
        return urllib.parse.urlencode(f).encode()

    def _req(self, url, data=None, method=None, opener=None):
        hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if data is not None:
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        return (opener or self._open_redirecting)(urllib.request.Request(url, data=data, method=method, headers=hdrs), timeout=self.timeout)

    def _http_error(self, e: urllib.error.HTTPError) -> PtError:
        detail = ""
        try:
            detail = e.read(600).decode("utf-8", "replace").strip()
        except Exception:
            pass
        return PtError(PtErr.E_IO, f"the TAP service answered HTTP {e.code}: {detail[:300]}")

    def _with_retries(self, fn, what: str):
        """Connection-level retries (3 tries): 429 and 5xx wait (Retry-After honoured), network errors wait; a 4xx is the service's real answer and is raised at once."""
        last = None
        for attempt in range(3):
            try:
                return fn()
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    ra = e.headers.get("Retry-After", "") if e.headers else ""
                    self.sleep(min(int(ra) if ra.isdigit() else 2 ** (attempt + 1), 60))
                    last = e
                    continue
                raise self._http_error(e)
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                last = e
                if attempt < 2:
                    self.sleep(2 ** (attempt + 1))
        raise PtError(PtErr.E_IO, f"could not {what} at {self.endpoint}: {last}")

    # ── the rows ──
    def rows(self, cancel=None, pause=None, on_event=None) -> Iterator[dict]:
        """Yield one dict per row, as the answer arrives. Raises PtError when it cannot go on (see the module text for what is retried first)."""
        self.started = self.started or now_iso()
        self._ev = on_event or self._ev
        try:
            if self.mode == "async":
                yield from self._rows_async(cancel, pause)
            else:
                yield from self._rows_sync(cancel, pause)
        finally:
            self.finished = now_iso()

    def _held(self, cancel, pause) -> bool:
        """Between rows: honour pause (wait) and abort (True = stop)."""
        while pause is not None and pause.is_set() and not (cancel is not None and cancel.is_set()):
            self.sleep(0.25)
        if cancel is not None and cancel.is_set():
            self.cancelled = True
            return True
        return False

    def _parse(self, resp, ctype: str) -> Iterator[dict]:
        ctype = (ctype or "").lower()
        csv_like = (self.format == "csv" or "csv" in ctype) and "xml" not in ctype
        body = io.BufferedReader(_Raw(resp))
        return self._csv(body) if csv_like else self._votable(body)

    def _broken(self, e) -> PtError:
        return PtError(PtErr.E_IO, f"the stream from the TAP service broke after {self.rows_read:,} rows ({type(e).__name__}: {e})")

    _STREAM_ERRORS = (OSError, http.client.HTTPException, ET.ParseError, csv.Error, UnicodeError)

    # sync -------------------------------------------------------------------------------------------------
    def _rows_sync(self, cancel, pause) -> Iterator[dict]:
        req_url = self.endpoint + "/sync"
        resp = self._with_retries(lambda: self._req(req_url, self._form(), "POST"), "reach the TAP service")
        try:
            for row in self._parse(resp, resp.headers.get("Content-Type")):
                if self.rows_read >= self.max_rows:
                    break                                                 # a service that ignores MAXREC is not let to run past it
                self.rows_read += 1
                yield row
                if (self.rows_read % 256 == 0 or (pause is not None and pause.is_set())) and self._held(cancel, pause):
                    return
        except PtError:
            raise
        except self._STREAM_ERRORS as e:
            self.stream_broke = True                                      # the engine may restart the whole evaluation from zero
            raise PtError(PtErr.E_IO, f"{self._broken(e)}. Rows cannot be skipped in sync mode (a repeated capped query is not reproducible), so a restart begins again from zero") from e
        finally:
            try:
                resp.close()
            except Exception:
                pass

    # async ------------------------------------------------------------------------------------------------
    def _submit(self) -> str:
        def go():
            try:
                r = self._req(self.endpoint + "/async", self._form({"PHASE": "RUN"}), "POST", opener=self._open_plain)
                return r.status, r.headers.get("Location"), r.read(20000)
            except urllib.error.HTTPError as e:
                if e.code in (301, 302, 303, 307, 308):                   # UWS: 303 See Other, Location = the new job
                    return e.code, e.headers.get("Location"), b""
                raise
        status, loc, body = self._with_retries(go, "create an asynchronous query")
        url = urllib.parse.urljoin(self.endpoint + "/async/", loc) if loc else ""
        if not url and body:
            try:
                for el in ET.fromstring(body).iter():
                    if _local(el.tag) == "jobId" and el.text:
                        url = f"{self.endpoint}/async/{el.text.strip()}"
            except ET.ParseError:
                pass
        if not url or not self._same_host(url):
            raise PtError(PtErr.E_IO, "the service did not give a usable job address for the asynchronous query" if not url else f"the service pointed the job at another host ({url}): refused")
        return url.rstrip("/")

    def _phase(self, job: str) -> str:
        r = self._req(job + "/phase")
        return r.read(200).decode("utf-8", "replace").strip().upper()

    def _delete_remote(self, job: str) -> None:
        try:
            self._req(job, b"ACTION=DELETE", "POST", opener=self._open_plain)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                return                                                    # UWS answers a delete with a redirect: done
        except Exception:
            pass                                                          # best effort: the service expires old jobs itself

    def _drop_job(self, job: str) -> None:
        self.remote_job = ""
        if self.ck:
            self.ck.drop()

    def _await_complete(self, job: str, cancel, pause) -> None:
        waited, poll, fails = 0.0, self.poll_s, 0
        while True:
            if pause is not None and pause.is_set():
                if self._held(cancel, pause):
                    return
            if cancel is not None and cancel.is_set():
                self.cancelled = True
                return
            try:
                phase = self._phase(job)
                fails = 0
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    self._drop_job(job)
                    raise PtError(PtErr.E_IO, "the service no longer has this asynchronous job (it expires old ones): the checkpoint was dropped; start the job again to run the query again")
                phase = "UNKNOWN"
                fails += 1
            except (urllib.error.URLError, OSError, http.client.HTTPException):
                phase, fails = "UNKNOWN", fails + 1
            if fails > 60:
                raise PtError(PtErr.E_IO, f"the TAP service has not answered for a long time (last phase {self.last_phase or 'unknown'}); the remote job {job} is kept: start the job again to carry on waiting")
            if phase != self.last_phase and phase != "UNKNOWN":
                self.last_phase = phase
                self._ev("TAP_PHASE", {"phase": phase, "waited_s": int(waited), "job": job})
            if phase == "COMPLETED":
                return
            if phase == "ERROR":
                msg = ""
                try:
                    msg = self._req(job + "/error").read(800).decode("utf-8", "replace").strip()
                except Exception:
                    pass
                self._drop_job(job)
                raise PtError(PtErr.E_IO, f"the TAP service reported an error for the query: {msg[:400] or '(no message)'}")
            if phase in ("ABORTED", "ARCHIVED"):
                self._drop_job(job)
                raise PtError(PtErr.E_IO, f"the asynchronous job is {phase} at the service: start the job again to run the query again")
            if phase == "PENDING":
                try:
                    self._req(job + "/phase", b"PHASE=RUN", "POST", opener=self._open_plain)
                except urllib.error.HTTPError as e:
                    if e.code not in (301, 302, 303, 307, 308):
                        raise self._http_error(e)
                except (urllib.error.URLError, OSError):
                    pass
            if waited >= self.wait_s:
                raise PtError(PtErr.E_IO, f"the query is still {phase} at the service after {int(waited)} s; the remote job {job} is kept: start the job again to carry on waiting")
            self.sleep(poll)
            waited += poll
            poll = min(poll * 1.5, self.max_poll_s)

    def _rows_async(self, cancel, pause) -> Iterator[dict]:
        saved = self.ck.load() if self.ck else {}
        job = saved.get("remote_job") or ""
        if job and not self._same_host(job):
            job = ""
        if saved.get("rows_done"):
            self.rows_read = self.resumed_from = int(saved["rows_done"])
        if job:
            self._ev("TAP_REATTACH", {"job": job, "rows_done": self.rows_read})
        else:
            job = self._submit()
            self.rows_read = self.resumed_from = 0
            if self.ck:
                self.ck.update(remote_job=job, rows_done=0)
            self._ev("TAP_SUBMITTED", {"job": job})
        self.remote_job = job
        self._await_complete(job, cancel, pause)
        if self.cancelled:
            self._delete_remote(job)
            self._drop_job(job)
            return
        attempt = 0
        while True:
            delivered = 0
            try:
                resp = self._with_retries(lambda: self._req(job + "/results/result"), "read the result")
                try:
                    for row in self._parse(resp, resp.headers.get("Content-Type")):
                        delivered += 1
                        if delivered <= self.rows_read:
                            continue                                      # evaluated before the break / restart: skipped exactly (the result is fixed)
                        if self.rows_read >= self.max_rows:
                            break
                        self.rows_read += 1
                        yield row
                        if (self.rows_read % 256 == 0 or (pause is not None and pause.is_set())) and self._held(cancel, pause):
                            self._delete_remote(job)
                            self._drop_job(job)
                            return
                finally:
                    try:
                        resp.close()
                    except Exception:
                        pass
                self._delete_remote(job)                                  # the answer is read: free the service's storage
                self.remote_job = ""
                return
            except PtError as e:
                if "HTTP 404" in str(e) or "HTTP 410" in str(e):
                    self._drop_job(job)
                    raise PtError(PtErr.E_IO, "the service no longer has the result of this asynchronous job (it expires old ones): the checkpoint was dropped; start the job again to run the query again")
                raise
            except self._STREAM_ERRORS as e:
                if attempt >= len(self.retry_waits):
                    raise PtError(PtErr.E_IO, f"{self._broken(e)}, and {attempt} re-reads of the result failed too; the checkpoint and the remote job are kept: start the job again to carry on from row {self.rows_read:,}") from e
                wait = self.retry_waits[attempt]
                attempt += 1
                self.stream_retries += 1
                self._ev("TAP_RETRY", {"attempt": attempt, "wait_s": wait, "rows_done": self.rows_read, "error": f"{type(e).__name__}: {e}"[:160]})
                waited = 0.0
                while waited < wait:                                      # wait (a sleeping laptop wakes into this), aborting at once if asked
                    if self._held(cancel, pause):
                        self._delete_remote(job)
                        self._drop_job(job)
                        return
                    self.sleep(min(1.0, wait - waited))
                    waited += 1.0

    # parsers ----------------------------------------------------------------------------------------------
    def _csv(self, resp) -> Iterator[dict]:
        rd = csv.reader(io.TextIOWrapper(resp, encoding="utf-8", newline=""))      # resp: the checked body
        head = next(rd, None)
        if not head:
            return
        if len(head) == 1 and head[0].lstrip().startswith("<"):
            raise PtError(PtErr.E_IO, "the service answered with markup instead of a table (is format right for this service?)")
        for rec in rd:
            yield {h: _csv_value(v) for h, v in zip(head, rec)}

    def _votable(self, resp) -> Iterator[dict]:
        names: list[str] = []
        types: list[str] = []
        cells: list = []
        tabledata = None
        for ev, el in ET.iterparse(resp, events=("start", "end")):
            tag = _local(el.tag)
            if ev == "start":
                if tag == "TABLEDATA":
                    tabledata = el
                elif tag in ("BINARY", "BINARY2", "FITS"):
                    raise PtError(PtErr.E_UNSUPPORTED, f"the service answered in a {tag} VOTable, which is not streamed here: set source.format to \"csv\"")
                continue
            if tag == "FIELD":
                names.append(el.get("name") or el.get("ID") or f"col{len(names)}")
                types.append(el.get("datatype") or "char")
            elif tag == "INFO" and el.get("name") == "QUERY_STATUS":
                if el.get("value") == "OVERFLOW":
                    self.server_overflow = True
                elif el.get("value") == "ERROR":
                    raise PtError(PtErr.E_IO, f"the TAP service reported an error: {(el.text or el.get('value') or '').strip()[:300]}")
            elif tag == "TD":
                cells.append(_cast(el.text, types[len(cells)] if len(cells) < len(types) else "char"))
            elif tag == "TR":
                row = dict(zip(names, cells))
                cells = []
                if tabledata is not None:
                    tabledata.remove(el)                          # drop the finished row: memory does not grow with the answer
                el.clear()
                yield row

    def report(self) -> dict:
        capped = self.server_overflow or self.rows_read >= self.max_rows
        return {"mode": "tap_adql", "tap_mode": self.mode, "endpoint": self.endpoint, "query": self.query, "format": self.format, "max_rows": self.max_rows, "rows_read": self.rows_read,
                "server_overflow": self.server_overflow, "reached_max_rows": self.rows_read >= self.max_rows, "resumed_from_row": self.resumed_from, "stream_retries": self.stream_retries,
                "restarts": self.restarts, "started": self.started, "finished": self.finished,
                "note": ("TRUNCATED: the service stopped at its row cap, so these rows are a subset in the service's own order, not a random sample and not reproducible"
                         if capped else "the whole answer to the query was read")}
