"""The ``tap_adql`` source adapter: read rows from an IVOA TAP service with an ADQL query, one row at a time, for in-situ evaluation (Cody 2026-12-01: "can we build that adapter?").

In situ means the answer never materialises here: rows are parsed as they arrive from the network, handed to the evaluator one by one and dropped; memory use does not grow with the size of the answer
(a million-row 2MASS query is read as a stream). Only the evaluator's result is kept.

``source`` fields (from the .ptorrent):
  mode       "tap_adql"
  endpoint   the TAP service base URL (``…/TAP``); the query goes to ``<endpoint>/sync``
  query      an ADQL ``SELECT`` (anything else is refused)
  max_rows   MAXREC sent to the service (default 10 000, at most 10 000 000)
  format     "votable" (TABLEDATA, streamed) or "csv" (default "votable", as the file says)

What it reports, honestly (``report()``, written into the result as ``source``):
  * ``server_overflow``   the service said it stopped at its row cap (VOTable ``QUERY_STATUS = OVERFLOW``);
  * ``reached_max_rows``  the number of rows read equals ``max_rows``;
  * when either is true the rows are a SUBSET in the service's own order: not a random sample and not reproducible (the same capped query can return different rows each time; seen at IRSA);
  * ``rows_read``, the endpoint, the query, the time.
A broken stream never yields a result: rows already evaluated are not kept, the job ends in ERROR saying how far it got, and starting it again runs the whole query again. (Retrying only
the connection is done: before the first byte, 3 tries.) Abort stops it at once; pause holds the stream between rows (a long pause may let the server drop the connection).

Safety: the endpoint must be http(s) with no credentials; a job that did not originate here (``trusted`` false) may not target loopback, private or link-local addresses; every request carries
a Mozilla user agent.
"""
from __future__ import annotations

import csv
import http.client
import io
import ipaddress
import math
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Iterator

from ._util import now_iso
from .errors import PtErr, PtError

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 tap-adql"
DEFAULT_MAX_ROWS, HARD_MAX_ROWS = 10_000, 10_000_000
_NUMERIC = {"double", "float"}
_INTEGER = {"int", "short", "long", "unsignedByte"}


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


class TapAdapter:
    def __init__(self, source: dict, *, allow_private: bool = False, timeout: float = 120.0, opener=None, sleep=time.sleep):
        if not isinstance(source, dict):
            raise PtError(PtErr.E_PARSE, "source must be an object")
        self.source, self.allow_private, self.timeout, self.sleep = source, allow_private, timeout, sleep
        self.opener = opener or urllib.request.build_opener().open
        self.endpoint = self._endpoint(source.get("endpoint"))
        self.query = self._query(source.get("query"))
        mr = source.get("max_rows", DEFAULT_MAX_ROWS)
        if isinstance(mr, bool) or not isinstance(mr, int) or not 1 <= mr <= HARD_MAX_ROWS:
            raise PtError(PtErr.E_INVAL, f"source.max_rows must be a whole number from 1 to {HARD_MAX_ROWS:,}")
        self.max_rows = mr
        self.format = (source.get("format") or "votable").lower()
        if self.format not in ("votable", "csv"):
            raise PtError(PtErr.E_UNSUPPORTED, f"source.format {self.format!r} is not supported by tap_adql here (votable or csv)")
        self.rows_read, self.server_overflow, self.started, self.finished, self.cancelled = 0, False, "", "", False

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
            if host.lower() in ("localhost",) or host.lower().endswith(".localhost"):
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

    # ── the request ──
    def _open(self):
        mime = "text/csv" if self.format == "csv" else "votable"
        body = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": self.query, "MAXREC": str(self.max_rows), "FORMAT": mime}).encode()
        req = urllib.request.Request(self.endpoint + "/sync", data=body, method="POST",
                                     headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded", "Accept": "*/*"})
        last = None
        for attempt in range(3):
            try:
                return self.opener(req, timeout=self.timeout)
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = e.read(600).decode("utf-8", "replace")
                except Exception:
                    pass
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    ra = e.headers.get("Retry-After", "") if e.headers else ""
                    self.sleep(min(int(ra) if ra.isdigit() else 2 ** (attempt + 1), 60))
                    last = e
                    continue
                raise PtError(PtErr.E_IO, f"the TAP service answered HTTP {e.code}: {detail.strip()[:300]}")
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                last = e
                if attempt < 2:
                    self.sleep(2 ** (attempt + 1))
                    continue
        raise PtError(PtErr.E_IO, f"could not reach the TAP service at {self.endpoint}: {last}")

    # ── the rows ──
    def rows(self, cancel=None, pause=None) -> Iterator[dict]:
        """Yield one dict per row, as the answer arrives. Raises PtError if the stream breaks (nothing is kept) or the service reports an error."""
        self.started = now_iso()
        resp = self._open()
        try:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            stream = self._csv(resp) if (self.format == "csv" or "csv" in ctype) and "xml" not in ctype else self._votable(resp)
            for row in stream:
                self.rows_read += 1
                yield row
                if self.rows_read % 256 == 0 or pause is not None and pause.is_set():
                    if cancel is not None and cancel.is_set():
                        self.cancelled = True
                        return
                    while pause is not None and pause.is_set() and not (cancel is not None and cancel.is_set()):
                        self.sleep(0.25)
                    if cancel is not None and cancel.is_set():
                        self.cancelled = True
                        return
        except PtError:
            raise
        except (OSError, http.client.HTTPException, ET.ParseError, csv.Error, UnicodeError) as e:
            raise PtError(PtErr.E_IO, f"the stream from the TAP service broke after {self.rows_read:,} rows ({type(e).__name__}: {e}). Nothing was recorded; start the job again to run the whole query again")
        finally:
            self.finished = now_iso()
            try:
                resp.close()
            except Exception:
                pass

    def _csv(self, resp) -> Iterator[dict]:
        rd = csv.reader(io.TextIOWrapper(resp, encoding="utf-8", newline=""))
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
        return {"mode": "tap_adql", "endpoint": self.endpoint, "query": self.query, "format": self.format, "max_rows": self.max_rows, "rows_read": self.rows_read,
                "server_overflow": self.server_overflow, "reached_max_rows": self.rows_read >= self.max_rows, "started": self.started, "finished": self.finished,
                "note": ("TRUNCATED: the service stopped at its row cap, so these rows are a subset in the service's own order, not a random sample and not reproducible"
                         if capped else "the whole answer to the query was read")}
