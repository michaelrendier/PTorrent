"""The tap_adql adapter (ptorrent_core/tap.py): streaming, honest about truncation, safe, and wired into evaluation jobs. A local server plays the TAP service."""
import http.server
import json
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
    with pytest.raises(PtError, match=r"broke after \d+ rows.*Nothing was recorded"):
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
