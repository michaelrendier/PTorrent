"""The tap_adql adapter (ptorrent_core/tap.py): streaming, honest about truncation, safe, and wired into evaluation jobs. A local server plays the TAP service."""
import http.server
import json
import os
import threading
import tracemalloc
import urllib.parse

import pytest

from ptorrent_core import Engine
from ptorrent_core.errors import PtError
from ptorrent_core.tap import TapAdapter

NS = 'xmlns="http://www.ivoa.net/xml/VOTable/v1.3"'
FIELDS = '<FIELD name="ra" datatype="double"/><FIELD name="j_m" datatype="float"/><FIELD name="k_m" datatype="float"/><FIELD name="n" datatype="int"/><FIELD name="id" datatype="char"/>'


def votable(rows, status="OK", fields=FIELDS, data="TABLEDATA"):
    tr = "".join("<TR>" + "".join(f"<TD>{c}</TD>" for c in r) + "</TR>" for r in rows)
    return (f'<?xml version="1.0"?><VOTABLE version="1.3" {NS}><RESOURCE type="results"><INFO name="QUERY_STATUS" value="{status}"/>'
            f"<TABLE>{fields}<DATA><{data}>{tr}</{data}></DATA></TABLE></RESOURCE></VOTABLE>")


class Svc:
    """A scriptable TAP service: ``plan`` is a list of behaviours consumed one per request; the last one repeats."""
    def __init__(self, plan):
        self.plan, self.requests = list(plan), []
        outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.requests.append({"path": self.path, "form": urllib.parse.parse_qs(body.decode()), "ua": self.headers.get("User-Agent")})
                step = outer.plan.pop(0) if len(outer.plan) > 1 else outer.plan[0]
                code, ctype, payload = step[:3]
                cut = step[3] if len(step) > 3 else None
                self.send_response(code); self.send_header("Content-Type", ctype)
                data = payload.encode() if isinstance(payload, str) else payload
                self.send_header("Content-Length", str(len(data) if cut is None else len(data) + 1000))     # promise more than is sent: a broken stream
                self.end_headers(); self.wfile.write(data if cut is None else data[:cut]); self.wfile.flush()
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/TAP"
    def close(self): self.srv.shutdown()


@pytest.fixture
def svc():
    made = []
    def make(*plan):
        s = Svc(plan); made.append(s); return s
    yield make
    for s in made: s.close()


def src(svc, **kw):
    return {"mode": "tap_adql", "endpoint": svc.url, "query": "SELECT ra, j_m, k_m FROM t", "max_rows": 100, **kw}


def test_votable_rows_are_typed_and_streamed(svc):
    s = svc(((200, "application/x-votable+xml", votable([(1.5, 14.1, 13.8, 7, "a"), (2.5, "", "NaN", 8, "b")]))))
    ad = TapAdapter(src(s), allow_private=True)
    rows = list(ad.rows())
    assert rows == [{"ra": 1.5, "j_m": pytest.approx(14.1), "k_m": pytest.approx(13.8), "n": 7, "id": "a"}, {"ra": 2.5, "j_m": None, "k_m": None, "n": 8, "id": "b"}]
    assert ad.rows_read == 2 and "whole answer" in ad.report()["note"] and not ad.report()["server_overflow"]
    f = s.requests[0]["form"]
    assert s.requests[0]["path"] == "/TAP/sync" and f["REQUEST"] == ["doQuery"] and f["LANG"] == ["ADQL"] and f["MAXREC"] == ["100"] and f["QUERY"] == ["SELECT ra, j_m, k_m FROM t"]
    assert s.requests[0]["ua"].startswith("Mozilla/5.0")                                              # every outbound request carries a Mozilla user agent


def test_overflow_is_recorded_as_truncation(svc):
    s = svc((200, "application/x-votable+xml", votable([(1, 1, 1, 1, "a")], status="OVERFLOW")))
    ad = TapAdapter(src(s), allow_private=True); list(ad.rows())
    r = ad.report()
    assert r["server_overflow"] is True and "TRUNCATED" in r["note"] and "not a random sample" in r["note"]
    s2 = svc((200, "application/x-votable+xml", votable([(1, 1, 1, 1, "a"), (2, 2, 2, 2, "b")])))
    ad = TapAdapter(src(s2, max_rows=2), allow_private=True); list(ad.rows())
    assert ad.report()["reached_max_rows"] is True and "TRUNCATED" in ad.report()["note"]               # a server that does not say OVERFLOW is still caught at the cap


def test_csv_format(svc):
    s = svc((200, "text/csv", "ra,j_m,k_m\n1.5,14.1,13.8\n2.5,,12\n"))
    ad = TapAdapter(src(s, format="csv"), allow_private=True)
    assert list(ad.rows()) == [{"ra": 1.5, "j_m": 14.1, "k_m": 13.8}, {"ra": 2.5, "j_m": None, "k_m": 12.0}]
    assert s.requests[0]["form"]["FORMAT"] == ["text/csv"]


def test_memory_does_not_grow_with_the_answer(svc):
    def peak_for(n):
        body = votable(((i * 0.001, 14.0, 13.0, i, "x") for i in range(n))).encode()                   # bytes: the test server adds no copy inside the measurement
        s = svc((200, "application/x-votable+xml", body))
        ad = TapAdapter(src(s, max_rows=n + 1), allow_private=True)
        tracemalloc.start()
        count = sum(1 for _ in ad.rows())
        peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
        assert count == n
        return peak
    small, big = peak_for(15_000), peak_for(60_000)                                                   # four times the rows
    assert big < small * 1.5 + 200_000, (small, big)                                                  # flat: a whole tree would be four times larger


def test_validation_and_safety(svc):
    s = svc((200, "text/csv", "a\n1\n"))
    for bad in ({"query": "DROP TABLE t"}, {"query": "SELECT 1; SELECT 2"}, {"query": ""}, {"endpoint": "ftp://x/TAP"}, {"endpoint": "http://u:p@x/TAP"}, {"max_rows": 0}, {"max_rows": 10**8},
                {"max_rows": True}, {"format": "fits"}):
        with pytest.raises(PtError):
            TapAdapter({**src(s), **bad}, allow_private=True)
    with pytest.raises(PtError, match="private network"):
        TapAdapter(src(s), allow_private=False)                                                           # a job from the inbox may not query this machine
    with pytest.raises(PtError, match="private network"):
        TapAdapter({**src(s), "endpoint": "http://192.168.1.5/TAP"}, allow_private=False)
    with pytest.raises(PtError, match="private network"):
        TapAdapter({**src(s), "endpoint": "http://localhost:8801/TAP"}, allow_private=False)
    TapAdapter({**src(s), "query": "select 1;"}, allow_private=True)                                      # lower case and one trailing ; are fine


def test_connection_is_retried_but_a_client_error_is_not(svc):
    s = svc((503, "text/plain", "busy"), (503, "text/plain", "busy"), (200, "text/csv", "a\n1\n"))
    ad = TapAdapter(src(s, format="csv"), allow_private=True, sleep=lambda x: None)
    assert list(ad.rows()) == [{"a": 1.0}] and len(s.requests) == 3
    s = svc((400, "text/plain", "Unknown column xyz"))
    with pytest.raises(PtError, match="HTTP 400.*Unknown column xyz"):
        list(TapAdapter(src(s), allow_private=True, sleep=lambda x: None).rows())
    assert len(s.requests) == 1
    s = svc((503, "text/plain", "busy"))
    with pytest.raises(PtError, match="HTTP 503"):
        list(TapAdapter(src(s), allow_private=True, sleep=lambda x: None).rows())
    with pytest.raises(PtError, match="could not reach"):
        list(TapAdapter({**src(s), "endpoint": "http://127.0.0.1:1/TAP"}, allow_private=True, sleep=lambda x: None).rows())


def test_service_error_binary_and_broken_stream_are_reported_not_hidden(svc):
    err = votable([], status="ERROR").replace('<INFO name="QUERY_STATUS" value="ERROR"/>', '<INFO name="QUERY_STATUS" value="ERROR">Unknown table fp_xyz</INFO>')
    with pytest.raises(PtError, match="Unknown table fp_xyz"):
        list(TapAdapter(src(svc((200, "application/x-votable+xml", err))), allow_private=True).rows())
    with pytest.raises(PtError, match="BINARY2.*csv"):
        list(TapAdapter(src(svc((200, "application/x-votable+xml", votable([], data="BINARY2")))), allow_private=True).rows())
    full = votable([(i, 1.0, 1.0, i, "x") for i in range(50)])
    s = svc((200, "application/x-votable+xml", full, len(full) // 2))
    ad = TapAdapter(src(s), allow_private=True)
    with pytest.raises(PtError, match=r"broke after \d+ rows.*Rows cannot be skipped"):
        list(ad.rows())


def test_cancel_stops_and_pause_holds(svc):
    s = svc((200, "text/csv", "a\n" + "\n".join(str(i) for i in range(2000)) + "\n"))
    cancel = threading.Event()
    ad = TapAdapter(src(s, format="csv", max_rows=5000), allow_private=True)
    got = 0
    for _ in ad.rows(cancel=cancel):
        got += 1
        if got == 300: cancel.set()
    assert ad.cancelled and 300 <= got <= 600
    pause, naps = threading.Event(), []
    s = svc((200, "text/csv", "a\n1\n2\n3\n"))
    ad = TapAdapter(src(s, format="csv"), allow_private=True, sleep=lambda x: (naps.append(x), pause.clear()))
    pause.set()
    assert len(list(ad.rows(pause=pause))) == 3 and naps                                                  # it waited while paused, then went on


# ── in a job ──
DOC = {"ptorrent_version": "1.0", "type": "evaluation", "name": "2MASS slice", "requires_bin": "monad_physics.bin", "output": "s.peval", "primary_tags": ["2MASS"], "color": "orange", "description": "t",
       "evaluation": {"fn": "σ_face_multiband", "bin_hash": ""}}


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng"))
    e.TAP_RESTART_WAIT_S = 0
    yield e
    e.close()


def run_job(eng, source):
    jid = eng.add({**DOC, "source": source})["job_id"]
    eng.start(jid)
    j = eng._jobs[jid]
    j.future.result(timeout=30)
    return j


def test_a_job_evaluates_the_stream_and_records_the_result_with_the_truncation_note(eng, svc):
    rows = [(10.0 + i, 14.0 + (i % 5) * 0.1, 13.0, i, "s") for i in range(1000)]
    s = svc((200, "application/x-votable+xml", votable(rows, status="OVERFLOW")))
    j = run_job(eng, src(s, max_rows=1000))
    assert j.status == "DONE" and j.progress["row_count"] == 1000
    art = json.loads(eng.artifacts.bytes_for(j.progress["artifact"]))
    assert art["source"]["rows_read"] == 1000 and art["source"]["server_overflow"] is True and "TRUNCATED" in art["source"]["note"]
    assert art["row_count"] == 1000 and art["tally"] and art["error_count"] == 0


def test_a_job_whose_query_returns_nothing_records_no_result(eng, svc):
    j = run_job(eng, src(svc((200, "application/x-votable+xml", votable([]))), max_rows=10))
    assert j.status == "ERROR" and "no rows" in j.error and not j.progress.get("artifact")


def test_a_broken_stream_ends_the_job_in_error_with_no_result(eng, svc):
    full = votable([(i, 14.0, 13.0, i, "x") for i in range(200)])
    j = run_job(eng, src(svc((200, "application/x-votable+xml", full, len(full) // 2)), max_rows=1000))
    assert j.status == "ERROR" and "broke after" in j.error and not j.progress.get("artifact")


def test_a_service_error_ends_the_job_with_the_services_words(eng, svc):
    j = run_job(eng, src(svc((400, "text/plain", "Column 'j_xx' not found")), max_rows=10))
    assert j.status == "ERROR" and "Column 'j_xx' not found" in j.error


def test_rows_without_a_value_are_counted_not_listed_forever(eng, svc):
    rows = [(1.0, "", "", 1, "a")] * 100 + [(1.0, 14.0, 13.0, 2, "b")] * 10
    j = run_job(eng, src(svc((200, "application/x-votable+xml", votable(rows))), max_rows=500))
    art = json.loads(eng.artifacts.bytes_for(j.progress["artifact"]))
    assert art["error_count"] == 100 and len(art["errors"]) == 20 and art["row_count"] == 110


# ═══ asynchronous mode and fault tolerance ═══════════════════════════════════════════════════════════════
import time as _time

from ptorrent_core import tap as tapmod
from ptorrent_core.tap import TapCheckpoint, query_key

REAL_SLEEP = _time.sleep


def csv_body(n):
    return "ra,j_m,k_m\n" + "".join(f"{i},{14.0 + (i % 5) * 0.3},13.0\n" for i in range(n))


class UWS:
    """A scriptable asynchronous TAP service (UWS). ``result_plan``: one entry per read of the result: None = all of it, an int = cut after that many bytes (a broken stream), '404' = gone."""
    def __init__(self, n=300, phases=("QUEUED", "EXECUTING", "COMPLETED"), result_plan=(None,), error_text="", location=None, gone=False):
        self.n, self.phases, self.result_plan, self.error_text, self.location, self.gone = n, list(phases), list(result_plan), error_text, location, gone
        self.log, self.jobs_created, self.phase_polls, self.body = [], 0, 0, csv_body(n).encode()
        outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def _send(self, code, payload=b"", ctype="text/plain", extra=None, promise=None):
                self.send_response(code); self.send_header("Content-Type", ctype)
                for k, v in (extra or {}).items(): self.send_header(k, v)
                self.send_header("Content-Length", str(len(payload) if promise is None else promise)); self.end_headers(); self.wfile.write(payload); self.wfile.flush()
            def _form(self):
                return urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
            def do_POST(self):
                form = self._form(); outer.log.append(("POST", self.path, {k: v[0] for k, v in form.items()}))
                if self.path == "/TAP/async":
                    outer.jobs_created += 1
                    self._send(303, extra={"Location": outer.location or f"http://127.0.0.1:{outer.srv.server_port}/TAP/async/J{outer.jobs_created}"})
                else:
                    self._send(303, extra={"Location": f"http://127.0.0.1:{outer.srv.server_port}{self.path}"})
            def do_GET(self):
                outer.log.append(("GET", self.path, {}))
                if self.path.endswith("/phase"):
                    outer.phase_polls += 1
                    if outer.gone: return self._send(404, b"no such job")
                    ph = outer.phases.pop(0) if len(outer.phases) > 1 else outer.phases[0]
                    return self._send(200, ph.encode())
                if self.path.endswith("/error"):
                    return self._send(200, outer.error_text.encode())
                if self.path.endswith("/results/result"):
                    step = outer.result_plan.pop(0) if len(outer.result_plan) > 1 else outer.result_plan[0]
                    if step == "404": return self._send(404, b"gone")
                    if step is None: return self._send(200, outer.body, "text/csv")
                    return self._send(200, outer.body[:step], "text/csv", promise=len(outer.body))      # promises all, sends part: a broken stream
                self._send(404, b"?")
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/TAP"
    def close(self): self.srv.shutdown()
    def paths(self): return [(m, p) for m, p, _ in self.log]


@pytest.fixture
def uws():
    made = []
    def make(**kw):
        u = UWS(**kw); made.append(u); return u
    yield make
    for u in made: u.close()


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(tapmod.time, "sleep", lambda s: REAL_SLEEP(0.005))
    monkeypatch.setattr(tapmod, "STREAM_RETRY_WAITS", (0, 0, 0))


def asrc(u, **kw):
    return {"mode": "tap_adql", "endpoint": u.url, "query": "SELECT ra, j_m, k_m FROM t", "max_rows": 200_000, "format": "csv", **kw}


def test_tap_mode_choice_and_validation(svc):
    s = svc((200, "text/csv", "a\n1\n"))
    assert TapAdapter(src(s, max_rows=100_000), allow_private=True).mode == "sync"
    assert TapAdapter(src(s, max_rows=100_001), allow_private=True).mode == "async"
    assert TapAdapter(src(s, tap_mode="async"), allow_private=True).mode == "async"
    assert TapAdapter(src(s, tap_mode="sync", max_rows=5_000_000), allow_private=True).mode == "sync"
    for bad in ({"tap_mode": "fast"}, {"async_wait_s": 0}, {"async_wait_s": 10**9}):
        with pytest.raises(PtError):
            TapAdapter(src(s, **bad), allow_private=True)


def test_async_job_is_submitted_started_polled_read_and_deleted(uws, tmp_path, fast):
    u = uws(n=300)
    ck = TapCheckpoint(str(tmp_path / "j.tap.json"), "k")
    ad = TapAdapter(asrc(u), allow_private=True, checkpoint=ck); ad.key = "k"; ck.key = "k"
    events = []
    got = list(ad.rows(on_event=lambda k, p: events.append((k, p))))
    assert len(got) == 300 and got[0]["ra"] == 0.0 and got[-1]["ra"] == 299.0
    p = u.paths()
    assert p[0] == ("POST", "/TAP/async") and u.log[0][2]["PHASE"] == "RUN" and u.log[0][2]["MAXREC"] == "200000" and u.log[0][2]["QUERY"].startswith("SELECT")
    assert [x for x in p if x[1].endswith("/phase")].count(("GET", "/TAP/async/J1/phase")) == 3                       # QUEUED, EXECUTING, COMPLETED
    assert ("GET", "/TAP/async/J1/results/result") in p and p[-1] == ("POST", "/TAP/async/J1") and u.log[-1][2] == {"ACTION": "DELETE"}   # and the service's storage is freed
    assert [e[0] for e in events][:1] == ["TAP_SUBMITTED"] and [e[1]["phase"] for e in events if e[0] == "TAP_PHASE"] == ["QUEUED", "EXECUTING", "COMPLETED"]
    assert ad.report()["tap_mode"] == "async" and ad.report()["rows_read"] == 300 and u.jobs_created == 1


def test_a_broken_result_stream_is_read_again_and_rows_are_skipped_exactly(uws, tmp_path, fast):
    u = uws(n=2000, result_plan=(15000, None))                                                                        # first read breaks, the second is whole
    ad = TapAdapter(asrc(u), allow_private=True, checkpoint=TapCheckpoint(str(tmp_path / "j.tap.json"), "k"), retry_waits=(0, 0))
    events = []
    got = [r["ra"] for r in ad.rows(on_event=lambda k, p: events.append(k))]
    assert got == [float(i) for i in range(2000)]                                                                     # every row once, in order: none lost, none doubled
    assert ad.stream_retries == 1 and "TAP_RETRY" in events and u.jobs_created == 1                                   # the SAME job: the service did not compute again


def test_when_rereads_run_out_the_remote_job_and_checkpoint_are_kept(uws, tmp_path, fast):
    u = uws(n=2000, result_plan=(15000,))
    ck = TapCheckpoint(str(tmp_path / "j.tap.json"), "k")
    ad = TapAdapter(asrc(u), allow_private=True, checkpoint=ck, retry_waits=(0,))
    with pytest.raises(PtError, match=r"carry on from row"):
        list(ad.rows())
    assert ck.load()["remote_job"].endswith("/J1") and not any(m == "POST" and p == "/TAP/async/J1" for m, p in u.paths())   # not deleted: a restart re-attaches


def test_a_stale_or_foreign_checkpoint_is_ignored(tmp_path):
    a = TapCheckpoint(str(tmp_path / "x.json"), query_key("http://h/TAP", "SELECT 1", 10, "csv"))
    a.update(remote_job="http://h/TAP/async/J1", rows_done=5)
    assert TapCheckpoint(str(tmp_path / "x.json"), query_key("http://h/TAP", "SELECT 2", 10, "csv")).load() == {}      # the query was edited: start fresh
    assert a.load()["rows_done"] == 5
    open(tmp_path / "x.json", "w").write("{not json")
    assert a.load() == {}


def test_the_service_reporting_an_error_is_shown_and_the_checkpoint_dropped(uws, tmp_path, fast):
    u = uws(phases=("QUEUED", "ERROR"), error_text="Syntax error near 'FORM'")
    ck = TapCheckpoint(str(tmp_path / "j.tap.json"), "k")
    ad = TapAdapter(asrc(u), allow_private=True, checkpoint=ck); ad.key = ck.key = "k"
    with pytest.raises(PtError, match="Syntax error near 'FORM'"):
        list(ad.rows())
    assert ck.load() == {}


def test_a_job_the_service_has_expired_is_reported_and_not_faked(uws, tmp_path, fast):
    u = uws(gone=True)
    ck = TapCheckpoint(str(tmp_path / "j.tap.json"), "k")
    ad = TapAdapter(asrc(u), allow_private=True, checkpoint=ck); ad.key = ck.key = "k"
    ck.update(remote_job=u.url + "/async/J1", rows_done=40000)
    with pytest.raises(PtError, match="no longer has this asynchronous job"):
        list(ad.rows())
    assert ck.load() == {} and u.jobs_created == 0                                                                    # it did NOT quietly submit a new query on top of 40 000 old rows
    u2 = uws(n=50, result_plan=("404",))
    ck2 = TapCheckpoint(str(tmp_path / "k.tap.json"), "k"); ad2 = TapAdapter(asrc(u2), allow_private=True, checkpoint=ck2); ck2.key = ad2.key = "k"
    with pytest.raises(PtError, match="no longer has the result"):
        list(ad2.rows())


def test_a_job_address_on_another_host_is_refused(uws, fast):
    u = uws(location="http://evil.example/TAP/async/J9")
    with pytest.raises(PtError, match="another host"):
        list(TapAdapter(asrc(u), allow_private=True).rows())


def test_waiting_forever_stops_with_the_job_kept(uws, tmp_path, fast):
    u = uws(phases=("EXECUTING",))
    ck = TapCheckpoint(str(tmp_path / "j.tap.json"), "k")
    ad = TapAdapter(asrc(u, async_wait_s=1), allow_private=True, checkpoint=ck, poll_s=0.4, max_poll_s=0.4); ad.key = ck.key = "k"
    with pytest.raises(PtError, match=r"still EXECUTING.*kept"):
        list(ad.rows())
    assert ck.load()["remote_job"].endswith("/J1")


# ── in a job: resume across a restart, sync restart from zero, abort ──
def tally_of(eng, j):
    return json.loads(eng.artifacts.bytes_for(j.progress["artifact"]))


def test_an_async_job_resumes_from_its_checkpoint_after_a_failure_and_gets_the_same_answer(tmp_path, uws, fast, monkeypatch):
    n = 45_000
    monkeypatch.setattr(tapmod, "STREAM_RETRY_WAITS", ())                                                            # no re-reads: the first break stops the run
    u = uws(n=n, result_plan=(int(len(csv_body(n)) * 0.7),))                                                          # every read breaks at 70 %
    e1 = Engine(str(tmp_path / "e1")); e1.TAP_RESTART_WAIT_S = 0
    try:
        jid = e1.add({**DOC, "source": asrc(u)})["job_id"]
        e1.start(jid); j = e1._jobs[jid]; j.future.result(timeout=60)
        assert j.status == "ERROR" and "carry on from row" in j.error
        st = json.load(open(e1._tap_ck_path(jid)))
        assert st["rows_done"] == 20_000 and st["remote_job"].endswith("/J1") and st["tally"]["total"] == 20_000        # checkpointed at 20 000 rows with the tally so far
        u.result_plan[:] = [None]                                                                                       # the link is back
        e1.start(jid); j.future.result(timeout=60)
        j = e1._jobs[jid]; j.future.result(timeout=60)
        assert j.status == "DONE" and u.jobs_created == 1                                                              # re-attached: the service did not compute the query again
        r = tally_of(e1, j)
        assert r["row_count"] == n and r["source"]["resumed_from_row"] == 20_000 and r["source"]["rows_read"] == n
        assert not os.path.exists(e1._tap_ck_path(jid)) and u.log[-1][2] == {"ACTION": "DELETE"}                      # checkpoint dropped, remote job deleted
    finally:
        e1.close()
    clean = uws(n=n)                                                                                                    # the same query with no faults at all
    e2 = Engine(str(tmp_path / "e2"))
    try:
        j2 = run_job(e2, asrc(clean))
        assert tally_of(e2, j2)["tally"] == r["tally"] and tally_of(e2, j2)["row_count"] == n                           # identical tally: nothing lost, nothing counted twice
    finally:
        e2.close()


def test_a_sync_job_whose_stream_broke_restarts_from_zero_and_counts_nothing_twice(eng, svc):
    rows = [(10.0 + i, 14.0 + (i % 5) * 0.1, 13.0, i, "s") for i in range(400)]
    full = votable(rows)
    s = svc((200, "application/x-votable+xml", full, len(full) // 2), (200, "application/x-votable+xml", full))      # first attempt breaks half way, the second is whole
    j = run_job(eng, src(s, max_rows=1000))
    assert j.status == "DONE" and len(s.requests) == 2
    r = json.loads(eng.artifacts.bytes_for(j.progress["artifact"]))
    assert r["row_count"] == 400 and r["tally"]["total"] == 400 and r["source"]["restarts"] == 1                       # 400, not 400 + the rows of the broken attempt


def test_aborting_an_async_job_deletes_the_remote_job_and_records_nothing(eng, tmp_path, uws, monkeypatch):
    monkeypatch.setattr(tapmod.time, "sleep", lambda s: REAL_SLEEP(0.01))
    u = uws(phases=("EXECUTING",))
    jid = eng.add({**DOC, "source": asrc(u)})["job_id"]
    eng.start(jid); j = eng._jobs[jid]
    for _ in range(300):
        if u.phase_polls >= 3: break
        REAL_SLEEP(0.01)
    assert u.phase_polls >= 3 and (j.progress or {}).get("tap_phase") == "EXECUTING"                                  # the page can show what the service is doing
    eng.abort(jid); j.future.result(timeout=30)
    assert j.status == "ERROR" and not (j.progress or {}).get("artifact")
    assert u.log[-1][2] == {"ACTION": "DELETE"} and not os.path.exists(eng._tap_ck_path(jid))


def test_a_truncated_csv_answer_is_never_taken_for_a_complete_one(svc):
    """http.client reports a short fixed-length body as a clean end; the adapter compares with Content-Length, or a cut CSV would be 'complete' with fewer rows."""
    body = "a\n" + "".join(f"{i}\n" for i in range(500))
    s = svc((200, "text/csv", body, len(body) // 2))
    ad = TapAdapter(src(s, format="csv", max_rows=1000), allow_private=True)
    with pytest.raises(PtError, match="broke after"):
        list(ad.rows())
    assert ad.stream_broke is True
