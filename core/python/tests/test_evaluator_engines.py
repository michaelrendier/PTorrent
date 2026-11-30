"""The two evaluator engines on the Engine: local (marks USED, keeps the data) and in situ (fetch, use, discard); the data-state rules; the bundle that carries the code."""
import hashlib
import http.server
import json
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrent_core import ptfile  # noqa: E402
from ptorrent_core.datastate import DataState  # noqa: E402
from ptorrent_core.errors import PtError  # noqa: E402

SUM = 'import sys, json\nn=0; t=0.0\nfor line in sys.stdin:\n    if line.strip():\n        t += float(line.split(",")[1]); n += 1\nprint(json.dumps({"rows": n, "sum": t}))\n'
FILEMOD = 'import sys, json, os\nprint(json.dumps({"size": os.path.getsize(sys.argv[1])}))\n'
BAD = "import sys\nsys.stdin.read()\nraise SystemExit(2)\n"


def doc(mods, seeds=None, name="Eval with modules"):
    d = {"ptorrent_version": "1.2", "type": "evaluation", "name": name, "output": "x.peval", "color": "gold", "evaluation": {"modules": mods}}
    if seeds: d["crawl"] = {"seeds": [{"tag": "T", "url": u} for u in seeds], "politeness": {"default_delay_s": 0.0, "respect_robots": False}}
    return d


M1 = {"name": "sum", "language": "python", "source": SUM, "mode": "stream"}
M2 = {"name": "size", "language": "python", "source": FILEMOD, "mode": "file"}


@pytest.fixture
def eng(tmp_path):
    e = Engine(str(tmp_path / "eng")); yield e, tmp_path; e.close()


# ── the .ptorrent: modules validated at parse time ──
def test_ptorrent_with_modules_needs_no_j_method_but_bad_modules_are_refused():
    assert ptfile.parse(json.dumps(doc([M1]))).evaluation["modules"][0]["name"] == "sum"
    with pytest.raises(PtError): ptfile.parse(json.dumps(doc([{"name": "x", "source": "", "language": "python"}])))
    with pytest.raises(PtError): ptfile.parse(json.dumps(doc([M1, M1])))
    with pytest.raises(PtError): ptfile.parse(json.dumps({**doc([M1]), "evaluation": {}}))                                    # an evaluation still needs a J method or modules


# ── the data-state rules ──
def test_state_machine(eng):
    e, tmp = eng
    ds = DataState(e.db)
    assert ds.state("j") is None
    with pytest.raises(PtError): ds.set("j", "USED")                                                                         # cannot be USED without being evaluated
    ds.set("j", "DOWNLOADED"); ds.set("j", "EVALUATING"); ds.set("j", "FAILED"); ds.set("j", "EVALUATING"); ds.set("j", "USED"); ds.set("j", "EVALUATING"); ds.set("j", "USED")
    ds.set("j", "DISCARDED"); ds.set("j", "DOWNLOADED")
    with pytest.raises(PtError): ds.set("j", "NONSENSE")
    with pytest.raises(PtError): ds.set("k", "EVALUATING")


# ── the local evaluator engine ──
def test_local_engine_runs_every_module_over_every_file_marks_used_and_keeps_the_data(eng):
    e, tmp = eng
    a = tmp / "a.csv"; a.write_text("a,1\nb,2\n"); b = tmp / "b.csv"; b.write_text("c,10\n")
    jid = e.add(doc([M1, M2]))["job_id"]
    assert e.data_state(jid)["state"] is None
    r = e.evaluate_local(jid, {"a.csv": str(a), "b.csv": str(b)})
    assert r["state"] == "USED" and r["runs"] == 4 and r["ok"] == 4 and r["kept"] is True
    assert e.data_state(jid)["state"] == "USED"
    assert a.read_text() == "a,1\nb,2\n" and b.exists()                                                                      # nothing was discarded or changed
    runs = e.module_runs(jid); assert len(runs) == 4 and {x["engine"] for x in runs} == {"local"}
    assert runs[0]["input_sha256"] == hashlib.sha256(b"a,1\nb,2\n").hexdigest()
    # the output ships with its machinery
    art = json.loads(e.artifacts.bytes_for(r["artifact"]))
    assert art["ptorrent_modules_bundle"] == 1 and {m["name"] for m in art["modules"]} == {"sum", "size"}
    assert [m["source"] for m in art["modules"] if m["name"] == "sum"] == [SUM] and all("sha256" in m for m in art["modules"])
    assert {x["sha256"] for x in art["inputs"]} == {hashlib.sha256(b"a,1\nb,2\n").hexdigest(), hashlib.sha256(b"c,10\n").hexdigest()}
    assert any(r2["results"] == [{"rows": 2, "sum": 3.0}] for r2 in art["runs"])
    assert any(ev["kind"] == "DATA_STATE" and ev["payload"]["state"] == "USED" for ev in e.events())


def test_one_failing_module_means_failed_not_used_and_the_failure_stays(eng):
    e, tmp = eng
    a = tmp / "a.csv"; a.write_text("a,1\n")
    jid = e.add(doc([M1, {"name": "bad", "language": "python", "source": BAD}]))["job_id"]
    r = e.evaluate_local(jid, {"a.csv": str(a)})
    assert r["state"] == "FAILED" and r["ok"] == 1 and r["runs"] == 2
    st = e.data_state(jid); assert st["state"] == "FAILED" and "bad on a.csv: FAILED" in st["detail"]
    assert [x["status"] for x in e.module_runs(jid)] == ["OK", "FAILED"] and a.exists()
    # a fixed re-run starts again from FAILED and can end USED; the earlier failed run is still on record
    jid2 = e.add(doc([M1], name="again"))["job_id"]; e.evaluate_local(jid2, {"a.csv": str(a)}); assert e.evaluate_local(jid2, {"a.csv": str(a)})["state"] == "USED"


def test_local_engine_refuses_bad_requests(eng):
    e, tmp = eng
    jid = e.add(doc([M1]))["job_id"]
    with pytest.raises(PtError): e.evaluate_local(jid, {})
    with pytest.raises(PtError): e.evaluate_local(jid, {"x": str(tmp / "missing")})
    with pytest.raises(PtError): e.evaluate_local("jnosuch", {"x": __file__})
    nomod = e.add({"ptorrent_version": "1.2", "type": "evaluation", "name": "plain", "output": "p.peval", "color": "gold", "evaluation": {"j_col": "a"}})["job_id"]
    with pytest.raises(PtError, match="no evaluation modules"): e.evaluate_local(nomod, {"x": __file__})


def test_the_state_survives_a_restart(eng):
    e, tmp = eng
    a = tmp / "a.csv"; a.write_text("a,1\n")
    jid = e.add(doc([M1]))["job_id"]; e.evaluate_local(jid, {"a": str(a)}); base = e.roots.base; e.close()
    e2 = Engine(base); assert e2.data_state(jid)["state"] == "USED" and len(e2.module_runs(jid)) == 1; e2.close()


# ── the in situ engine ──
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"/p1.csv": b"a,1\nb,2\n", "/p2.csv": b"c,10\nd,20\ne,30\n"}.get(self.path)
        if body is None: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/csv"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass


@pytest.fixture
def server():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); t = threading.Thread(target=s.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{s.server_port}"; s.shutdown()


def test_in_situ_engine_uses_each_piece_and_discards_it(eng, server):
    e, tmp = eng
    jid = e.add(doc([M1, M2], seeds=[server + "/p1.csv", server + "/p2.csv", server + "/gone.csv"]))["job_id"]
    r = e.evaluate_in_situ(jid)
    assert r["pieces"] == 2 and r["skipped"] == 1 and r["runs"] == 4 and r["ok"] == 4 and r["discarded"] is True
    assert e.data_state(jid)["state"] is None                                                                                # an in situ job never has downloaded data
    runs = e.module_runs(jid); assert {x["engine"] for x in runs} == {"in_situ"} and runs[0]["input_name"].endswith("/p1.csv")
    art = json.loads(e.artifacts.bytes_for(r["artifact"]))
    assert art["engine"] == "in_situ" and [m["source"] for m in art["modules"] if m["name"] == "sum"] == [SUM]
    assert {x["sha256"] for x in art["inputs"]} == {hashlib.sha256(b"a,1\nb,2\n").hexdigest(), hashlib.sha256(b"c,10\nd,20\ne,30\n").hexdigest()}
    assert any(x["results"] == [{"rows": 3, "sum": 60.0}] for x in art["runs"])
    # discarded: the only artifact kept is the bundle; no piece bytes anywhere in the store or scratch
    kept = [a for a in e.db.query("SELECT file_name, retained FROM artifacts WHERE job_id=?", (jid,))]
    assert [x["file_name"] for x in kept if x["retained"]] == [r["file_name"]] and not any(x["retained"] for x in kept if x["file_name"] != r["file_name"])
    assert [f for f in os.listdir(e.roots.tmp_root) if f.startswith(("ptpiece-", "ptmod-"))] == []
    leaked = [os.path.join(r, f) for r, _, fs in os.walk(e.roots.base) for f in fs if b"d,20\ne,30" in open(os.path.join(r, f), "rb").read()]
    assert leaked == []                                                                                                      # the piece's bytes are nowhere under the engine directory


def test_in_situ_records_hashes_in_the_custody_chain_without_the_data(eng, server):
    e, tmp = eng
    jid = e.add(doc([M1], seeds=[server + "/p1.csv"]))["job_id"]; e.evaluate_in_situ(jid)
    chain = open(e.roots.chain_path, encoding="utf-8").read()
    assert hashlib.sha256(b"a,1\nb,2\n").hexdigest() in chain and "retained=0" in chain and "a,1" not in chain             # the hash of what was read is on the chain; the data is not


def test_in_situ_with_an_injected_fetch_and_a_failing_piece(eng):
    e, tmp = eng
    jid = e.add(doc([M1, {"name": "bad", "language": "python", "source": BAD}]))["job_id"]
    r = e.evaluate_in_situ(jid, fetch=lambda u: b"x,1\n", urls=["mem://1", "mem://2"])
    assert r["pieces"] == 2 and r["runs"] == 4 and r["ok"] == 2                                                              # failures are recorded per piece, the run goes on
    assert sum(1 for x in e.module_runs(jid) if x["status"] == "FAILED") == 2


def test_evaluation_auto_flag_must_be_boolean():
    d = doc([M1]); d["evaluation"]["auto"] = True
    assert ptfile.parse(json.dumps(d)).evaluation["auto"] is True
    for bad in ("yes", 1, None, []):
        d["evaluation"]["auto"] = bad
        with pytest.raises(PtError): ptfile.parse(json.dumps(d))


def test_handoff_info_carries_the_stream_code_and_the_run_another_file_template():
    from ptorrent_core import modules as M
    i = M.handoff_info()
    assert i["version"] == "1" and "def stream(" in i["helper_source"] and "def build(" in i["helper_source"] and i["spec"].endswith("ptorrent-handoff-v1.md")
    assert "import ptorrent_handoff as handoff" in i["shim_template"] and "handoff.run(" in i["shim_template"]
    # the template, as given, is a valid shim: it parses as a module
    M.parse_module({"name": "t", "language": "shim", "source": i["shim_template"], "files": {"mean.f90": "x"}})
