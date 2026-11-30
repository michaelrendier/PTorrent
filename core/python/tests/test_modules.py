"""Evaluation modules (ptorrent_core/modules.py): validation, the stdin/stdout contract, the tap, containment, failures that stay, the in situ discard, and a real Fortran shim."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import modules as M  # noqa: E402
from ptorrent_core.errors import PtError  # noqa: E402

SUM = '''
import sys, json
n = 0; total = 0
for line in sys.stdin:
    line = line.strip()
    if line:
        total += float(line.split(",")[1]); n += 1
print(json.dumps({"rows": n, "sum": total}))
'''
DATA = b"a,1.5\nb,2.5\nc,4\n"


def spec(src=SUM, **kw):
    return M.parse_module({"name": "sum", "language": "python", "source": src, **kw})


# ── validation: fail closed ──
def test_parse_accepts_a_good_module_and_hashes_the_code():
    s = spec(); assert s.mode == "stream" and s.network is False and len(s.sha256) == 64
    assert spec().sha256 == s.sha256 and spec(SUM + "\n#x").sha256 != s.sha256 and spec(args=["a"]).sha256 != s.sha256            # the hash pins code and arguments
    r = s.to_record(); assert r["source"] == SUM and r["sha256"] == s.sha256                                                     # the code ships with the output


@pytest.mark.parametrize("bad", [
    5, {}, {"name": "", "source": "x"}, {"name": "a/b", "source": "x"}, {"name": "m", "source": ""}, {"name": "m", "source": 5},
    {"name": "m", "source": "x", "language": "fortran"}, {"name": "m", "source": "x", "mode": "pipe"},
    {"name": "m", "source": "x", "files": {"../x": "y"}}, {"name": "m", "source": "x", "files": {"module.py": "y"}}, {"name": "m", "source": "x", "files": {"a/b": "y"}},
    {"name": "m", "source": "x", "files": {"a": 5}}, {"name": "m", "source": "x", "args": "nope"}, {"name": "m", "source": "x", "args": [1]},
    {"name": "m", "source": "x", "timeout_s": 0}, {"name": "m", "source": "x", "timeout_s": True}, {"name": "m", "source": "x", "memory_mb": 1},
    {"name": "m", "source": "x", "network": "yes"}, {"name": "m", "source": "x" * (M.MAX_SOURCE + 1)}, {"name": "m", "source": "a\x00b"}])
def test_parse_refuses_anything_unexpected(bad):
    with pytest.raises(PtError):
        M.parse_module(bad)


def test_parse_modules_list_rules():
    assert M.parse_modules({}) == [] and M.parse_modules(None) == []
    with pytest.raises(PtError): M.parse_modules({"modules": "x"})
    with pytest.raises(PtError): M.parse_modules({"modules": [{"name": "a", "source": "x"}, {"name": "a", "source": "y"}]})


# ── the filter contract and the tap ──
def test_stream_mode_feeds_stdin_and_reads_json_lines():
    r = M.run_stream(spec(), [DATA[:5], DATA[5:]], "t.csv")
    assert r.status == "OK" and r.returncode == 0 and r.results == [{"rows": 3, "sum": 8.0}]
    assert r.input_sha256 == hashlib.sha256(DATA).hexdigest() and r.input_bytes == len(DATA) and r.input_complete and r.input_name == "t.csv"
    assert r.module_sha256 == spec().sha256 and len(r.output_sha256) == 64


def test_non_json_output_is_kept_as_log_not_lost():
    r = M.run_stream(spec('import sys\nprint("hello")\nprint(\'{"a": 1}\')\nprint("{not json")\nsys.stdin.read()'), [b"x"])
    assert r.results == [{"a": 1}] and r.log == ["hello", "{not json"]


def test_file_mode_gets_a_path_and_the_data_is_kept(tmp_path):
    f = tmp_path / "d.csv"; f.write_bytes(DATA)
    s = spec('import sys, json\nprint(json.dumps({"path_is_file": __import__("os").path.isfile(sys.argv[1]), "size": __import__("os").path.getsize(sys.argv[1])}))', mode="file")
    r = M.run_file(s, str(f)); assert r.results == [{"path_is_file": True, "size": len(DATA)}] and r.input_sha256 == hashlib.sha256(DATA).hexdigest() and f.read_bytes() == DATA
    r2 = M.run_file(spec(), str(f)); assert r2.results == [{"rows": 3, "sum": 8.0}]                                          # a stream module can read a local file too


def test_arguments_reach_the_module():
    r = M.run_stream(spec('import sys, json\nprint(json.dumps({"argv": sys.argv[1:]}))\nsys.stdin.read()', args=["--k", "3"]), [b""])
    assert r.results == [{"argv": ["--k", "3"]}]


# ── failures stay ──
def test_a_failing_module_is_recorded_not_retried_or_hidden():
    r = M.run_stream(spec("import sys\nsys.stdin.read()\nprint('before')\nraise SystemExit(3)"), [b"x"])
    assert r.status == "FAILED" and r.returncode == 3 and r.log == ["before"]
    r = M.run_stream(spec("import sys\nsys.stdin.read()\n1/0"), [b"x"]); assert r.status == "FAILED" and "ZeroDivisionError" in r.stderr


def test_timeout_kills_the_process_group():
    s = spec("import time, subprocess\nsubprocess.Popen(['sleep', '7654'])\ntime.sleep(60)", timeout_s=1)
    r = M.run_stream(s, [b"x"]); assert r.status == "TIMEOUT" and r.seconds < 8
    import time
    for _ in range(40):                                                                                                       # a killed process takes a moment to vanish
        if subprocess.run(["pgrep", "-f", "^sleep 7654$"], capture_output=True).returncode != 0:
            break
        time.sleep(0.1)
    assert subprocess.run(["pgrep", "-f", "^sleep 7654$"], capture_output=True).returncode != 0                              # the child it left behind is gone too


def test_a_module_that_stops_reading_early_is_noted_not_a_crash():
    r = M.run_stream(spec("import sys\nsys.stdin.read(10)\nprint('{\"done\": true}')"), [b"x" * (1 << 20)] * 40)
    assert r.status == "OK" and r.results == [{"done": True}] and r.input_complete is False and r.input_bytes < 40 * (1 << 20)   # the tap records only what it was given


# ── containment ──
@pytest.mark.skipif(not M.can_isolate_network(), reason="no user namespaces on this host")
def test_no_network_by_default_and_network_only_when_declared():
    probe = "import socket, json, sys\nsys.stdin.read()\ntry:\n    s = socket.create_connection(('127.0.0.1', 9), timeout=2)\nexcept OSError as e:\n    print(json.dumps({'err': type(e).__name__}))\n"
    r = M.run_stream(spec(probe), [b""]); assert r.network_isolated is True and r.results and r.results[0]["err"] in ("OSError", "ConnectionRefusedError", "TimeoutError")
    iface = "import socket, json, sys\nsys.stdin.read()\nprint(json.dumps({'ifaces': len(socket.if_nameindex())}))"
    assert M.run_stream(spec(iface), [b""]).results == [{"ifaces": 1}]                                                       # only loopback exists inside
    assert M.run_stream(spec(iface, network=True), [b""]).network_isolated is False


def test_environment_and_scratch_are_private(tmp_path):
    probe = "import os, json, sys\nsys.stdin.read()\nprint(json.dumps({'cwd_private': oct(os.stat('.').st_mode & 0o777), 'env': sorted(os.environ)}))"
    os.environ["SECRET_TOKEN"] = "x"
    try:
        r = M.run_stream(spec(probe), [b""])
    finally:
        del os.environ["SECRET_TOKEN"]
    assert r.results[0]["cwd_private"] == "0o700" and "SECRET_TOKEN" not in r.results[0]["env"] and "HOME" in r.results[0]["env"]


def test_memory_limit_stops_a_runaway_module():
    r = M.run_stream(spec("import sys\nsys.stdin.read()\nx = bytearray(3 * 1024 ** 3)\nprint('{\"ok\": 1}')", memory_mb=256), [b""])
    assert r.status == "FAILED" and "MemoryError" in r.stderr


def test_scratch_directories_are_removed_afterwards(tmp_path):
    before = {d for d in os.listdir(os.path.dirname(M.tempfile.mkdtemp(prefix="x-"))) if d.startswith(("ptmod-", "ptpiece-"))}
    M.run_stream(spec(), [DATA]); M.run_piece(spec(mode="file", src='import sys\nprint("{}")') if False else spec('print("{}")', mode="file"), [DATA], "p")
    after = {d for d in os.listdir(os.path.dirname(M.tempfile.mkdtemp(prefix="x-"))) if d.startswith(("ptmod-", "ptpiece-"))}
    assert after <= before


# ── the in situ pieces: used, then discarded ──
def test_in_situ_piece_is_hashed_run_and_discarded(tmp_path):
    seen = {}
    src = 'import sys, json, os\np = sys.argv[1]\nprint(json.dumps({"bytes": os.path.getsize(p)}))'
    s = spec(src, mode="file")
    r = M.run_piece(s, [DATA[:3], DATA[3:]], "https://example.org/piece1", scratch_root=str(tmp_path))
    assert r.status == "OK" and r.results == [{"bytes": len(DATA)}] and r.input_sha256 == hashlib.sha256(DATA).hexdigest()
    assert os.listdir(tmp_path) == []                                                                                   # the piece is gone
    r = M.run_piece(spec("raise SystemExit(1)", mode="file"), [DATA], "p2", scratch_root=str(tmp_path)); assert r.status == "FAILED" and os.listdir(tmp_path) == []   # gone even when it failed
    r = M.run_piece(spec(), iter([DATA]), "p3", scratch_root=str(tmp_path)); assert r.results == [{"rows": 3, "sum": 8.0}] and os.listdir(tmp_path) == []        # a stream never touched the disk


def test_input_size_cap_is_enforced():
    s = spec(max_input_bytes=0) if False else M.ModuleSpec(name="cap", language="python", source=SUM, max_input_bytes=10)
    r = M.run_stream(s, [b"a,1\n" * 100]); assert r.input_bytes == 0 and r.input_complete is False


# ── a real Fortran program, run by a Python shim, on this host ──
FORTRAN = """program mean
  implicit none
  real(8) :: x, s
  integer :: n, ios
  s = 0.0d0; n = 0
  do
    read(*, *, iostat=ios) x
    if (ios /= 0) exit
    s = s + x; n = n + 1
  end do
  write(*, '(A,I0,A,F0.6,A)') '{"n": ', n, ', "mean": ', s / max(n, 1), '}'
end program mean
"""
SHIM = '''
import subprocess, sys
subprocess.run(["gfortran", "-O2", "-o", "mean", "mean.f90"], check=True)      # the host's toolchain, named by the researcher
subprocess.run(["./mean"], stdin=sys.stdin, check=True)                         # the data goes straight through to the Fortran program
'''


@pytest.mark.skipif(not shutil.which("gfortran"), reason="no Fortran compiler on this host")
def test_a_fortran_program_through_a_python_shim():
    s = M.parse_module({"name": "fortran mean", "language": "shim", "source": SHIM, "files": {"mean.f90": FORTRAN}, "mode": "stream"})
    r = M.run_stream(s, [b"1.0\n2.0\n", b"6.0\n"], "numbers.txt")
    assert r.status == "OK", r.stderr
    assert r.results == [{"n": 3, "mean": 3.0}] and r.module_sha256 == s.sha256
    assert "mean.f90" in s.to_record()["files"] and s.to_record()["files"]["mean.f90"] == FORTRAN                        # the Fortran source ships with the record
