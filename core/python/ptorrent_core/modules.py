"""Evaluation modules: a researcher's own code, run over the data (Cody 2026-11-30; rules in RedPages/ENGINE_RULES.txt).

The engines are Python 3 and defer other languages to the HOST machine:
- ``language: "python"``  the code is in the .ptorrent (``source``); a Python 3 program.
- ``language: "shim"``    ``source`` is a small Python 3 SHIM the researcher edits; it calls the researcher's own code (``files``: a Fortran or Haskell source, say) with a
  subprocess on a machine that has that toolchain. The engine never compiles or runs anything but Python itself.
The module's code and files are part of the record: ``ModuleSpec.sha256`` pins them, and the result bundle carries them, so anyone can see what was done to the data.

The contract is a Unix filter:
- ``stream`` mode: the data goes to the module's STANDARD INPUT as it is read (the man in the middle); the module writes one JSON object per line to STANDARD OUTPUT;
- ``file`` mode:   the module is given a file path as its first argument (FITS and anything else that must be seeked).
Anything on standard output that is not a JSON object is kept as log text. A module that fails is RECORDED as failed (status, exit code, stderr); nothing is retried or repaired.

The tap: every byte that goes into the module passes through a hash, so a run records exactly what was read (``input_sha256``, ``input_bytes``) even when the data is
then discarded (the in situ engine).

Containment (a module is somebody else's code): its own scratch directory (mode 700, deleted afterwards), a minimal environment, memory / CPU / file-size / process limits,
a time limit with the whole process group killed, and NO NETWORK (``unshare -r -n``, a user namespace, no root needed) unless the module declares ``network: true`` or the
host cannot do it (the result then says ``network_isolated: false``). This is containment, not a promise about hostile code: a module from another person is shown and
approved by the user first (a rule for the layers above).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator

from .errors import PtError, PtErr

LANGUAGES = ("python", "shim")
MODES = ("stream", "file")
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}$")
_MODNAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_ .\-]{0,79}$")
RESERVED = {"module.py"}
MAX_SOURCE = 1_000_000
MAX_FILES = 16
MAX_FILES_TOTAL = 5_000_000
MAX_STDOUT = 50_000_000
MAX_RESULTS = 200_000
MAX_STDERR = 20_000
CHUNK = 1 << 20
_unshare_ok = None


@dataclass
class ModuleSpec:
    name: str
    language: str
    source: str
    mode: str = "stream"
    files: dict = field(default_factory=dict)
    args: list = field(default_factory=list)
    timeout_s: int = 600
    memory_mb: int = 2048
    network: bool = False
    max_input_bytes: int = 4_000_000_000

    @property
    def sha256(self) -> str:
        """Pins the code and how it is run: language, source, every file, mode, arguments."""
        doc = {"language": self.language, "source": self.source, "files": {k: self.files[k] for k in sorted(self.files)}, "mode": self.mode, "args": list(self.args)}
        return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()

    def to_record(self) -> dict:
        """What ships with the output: everything needed to see what was done."""
        return {"name": self.name, "language": self.language, "mode": self.mode, "sha256": self.sha256, "source": self.source, "files": dict(self.files),
                "args": list(self.args), "timeout_s": self.timeout_s, "memory_mb": self.memory_mb, "network": self.network}


def parse_module(d) -> ModuleSpec:
    """Validate one ``evaluation.modules[]`` entry. Fail-closed: anything unexpected is refused."""
    def bad(msg):
        raise PtError(PtErr.E_PARSE, f"evaluation.modules: {msg}")
    if not isinstance(d, dict):
        bad("each module is an object")
    name = d.get("name")
    if not isinstance(name, str) or not _MODNAME.match(name):
        bad("`name` is 1 to 80 characters: letters, digits, space . _ -")
    lang = d.get("language", "python")
    if lang not in LANGUAGES:
        bad(f"`language` is one of {LANGUAGES} (other languages are run by a Python shim)")
    src = d.get("source")
    if not isinstance(src, str) or not src.strip() or len(src) > MAX_SOURCE or "\x00" in src:
        bad("`source` is the Python 3 code (up to 1 MB)")
    mode = d.get("mode", "stream")
    if mode not in MODES:
        bad(f"`mode` is one of {MODES}")
    files = d.get("files", {})
    if not isinstance(files, dict) or len(files) > MAX_FILES:
        bad(f"`files` is an object of at most {MAX_FILES} files")
    total = 0
    for k, v in files.items():
        if not isinstance(k, str) or not _NAME.match(k) or k in RESERVED:
            bad(f"file name {k!r} is not allowed (one plain name, no directory)")
        if not isinstance(v, str) or "\x00" in v:
            bad(f"file {k!r} must be text")
        total += len(v)
    if total > MAX_FILES_TOTAL:
        bad("`files` are larger than 5 MB in total")
    args = d.get("args", [])
    if not isinstance(args, list) or len(args) > 32 or not all(isinstance(a, str) and len(a) <= 500 and "\x00" not in a for a in args):
        bad("`args` is a list of up to 32 short strings")
    t = d.get("timeout_s", 600); m = d.get("memory_mb", 2048)
    if not isinstance(t, int) or isinstance(t, bool) or not 1 <= t <= 86400:
        bad("`timeout_s` is an integer from 1 to 86400")
    if not isinstance(m, int) or isinstance(m, bool) or not 64 <= m <= 262144:
        bad("`memory_mb` is an integer from 64 to 262144")
    net = d.get("network", False)
    if not isinstance(net, bool):
        bad("`network` is true or false")
    return ModuleSpec(name=name, language=lang, source=src, mode=mode, files=dict(files), args=list(args), timeout_s=t, memory_mb=m, network=net)


def parse_modules(evaluation) -> list[ModuleSpec]:
    mods = (evaluation or {}).get("modules") if isinstance(evaluation, dict) else None
    if mods is None:
        return []
    if not isinstance(mods, list) or len(mods) > 32:
        raise PtError(PtErr.E_PARSE, "evaluation.modules is a list of up to 32 modules")
    out = [parse_module(m) for m in mods]
    names = [m.name for m in out]
    if len(set(names)) != len(names):
        raise PtError(PtErr.E_PARSE, "evaluation.modules: names must be unique")
    return out


def can_isolate_network() -> bool:
    global _unshare_ok
    if _unshare_ok is None:
        try:
            _unshare_ok = bool(shutil.which("unshare")) and subprocess.run(["unshare", "-r", "-n", "true"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _unshare_ok = False
    return _unshare_ok


@dataclass
class ModuleResult:
    module: str
    module_sha256: str
    mode: str
    status: str                       # OK | FAILED | TIMEOUT | ERROR
    returncode: int | None
    results: list
    log: list
    stderr: str
    input_name: str
    input_sha256: str
    input_bytes: int
    input_complete: bool
    output_sha256: str
    seconds: float
    network_isolated: bool
    detail: str = ""

    def to_record(self) -> dict:
        return dict(self.__dict__)


class Tap:
    """Counts and hashes every byte that passes into a module."""
    def __init__(self):
        self.h = hashlib.sha256()
        self.n = 0

    def feed(self, b: bytes) -> bytes:
        self.h.update(b)
        self.n += len(b)
        return b


def _limits(spec: ModuleSpec):
    def f():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (spec.memory_mb << 20, spec.memory_mb << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (spec.timeout_s + 5, spec.timeout_s + 5))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_NOFILE, (512, 512))
    return f


def _parse_output(raw: bytes):
    results, log = [], []
    for line in raw.decode("utf-8", "replace").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("{"):
            try:
                o = json.loads(s)
                if isinstance(o, dict):
                    results.append(o)
                    continue
            except ValueError:
                pass
        log.append(s[:500])
        if len(log) >= 1000:
            break
    return results[:MAX_RESULTS], log


def _out_hash(results) -> str:
    return hashlib.sha256(json.dumps(results, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _run(spec: ModuleSpec, chunks: Iterable[bytes] | None, input_path: str | None, input_name: str, tap: Tap) -> ModuleResult:
    t0 = time.time()
    work = tempfile.mkdtemp(prefix="ptmod-")
    os.chmod(work, 0o700)
    iso = (not spec.network) and can_isolate_network()
    complete = True
    try:
        with open(os.path.join(work, "module.py"), "w", encoding="utf-8") as f:
            f.write(spec.source)
        for k, v in spec.files.items():
            with open(os.path.join(work, k), "w", encoding="utf-8") as f:
                f.write(v)
        argv = [sys.executable, "-I", "module.py"] + ([input_path] if spec.mode == "file" else []) + list(spec.args)
        if iso:
            argv = ["unshare", "-r", "-n"] + argv
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": work, "TMPDIR": work, "PTORRENT_MODULE": spec.name, "PTORRENT_MODE": spec.mode}
        try:
            p = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE if spec.mode == "stream" else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 preexec_fn=_limits(spec), start_new_session=True)
        except OSError as e:
            return ModuleResult(spec.name, spec.sha256, spec.mode, "ERROR", None, [], [], str(e)[:300], input_name, tap.h.hexdigest(), tap.n, False, _out_hash([]), time.time() - t0, iso, "could not start")
        out_buf, err_buf = bytearray(), bytearray()

        def drain(stream, buf, cap):
            while True:
                b = stream.read(65536)
                if not b:
                    break
                if len(buf) < cap:
                    buf.extend(b[:cap - len(buf)])
        to = threading.Thread(target=drain, args=(p.stdout, out_buf, MAX_STDOUT), daemon=True)
        te = threading.Thread(target=drain, args=(p.stderr, err_buf, MAX_STDERR), daemon=True)
        to.start(); te.start()
        state = {"complete": True, "stop": False}

        def feed():
            try:
                for c in chunks or ():
                    if state["stop"]:
                        state["complete"] = False
                        break
                    if tap.n + len(c) > spec.max_input_bytes:
                        state["complete"] = False
                        break
                    try:
                        p.stdin.write(tap.feed(c))
                    except (BrokenPipeError, OSError):
                        state["complete"] = False      # the module stopped reading: what it was given is what the tap recorded
                        break
            finally:
                try:
                    p.stdin.close()
                except OSError:
                    pass
        tw = None
        if spec.mode == "stream":
            tw = threading.Thread(target=feed, daemon=True)
            tw.start()
        timed_out = False
        try:
            p.wait(timeout=spec.timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            state["stop"] = True
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
        if tw:
            tw.join(timeout=10)
        to.join(timeout=10); te.join(timeout=10)
        try:
            os.killpg(p.pid, signal.SIGKILL)             # any child the module left behind
        except OSError:
            pass
        results, log = _parse_output(bytes(out_buf))
        status = "TIMEOUT" if timed_out else ("OK" if p.returncode == 0 else "FAILED")
        return ModuleResult(spec.name, spec.sha256, spec.mode, status, p.returncode, results, log, bytes(err_buf).decode("utf-8", "replace"), input_name, tap.h.hexdigest(), tap.n,
                            state["complete"] and not timed_out, _out_hash(results), time.time() - t0, iso, "timed out" if timed_out else "")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_stream(spec: ModuleSpec, chunks: Iterable[bytes], input_name: str = "") -> ModuleResult:
    """Feed ``chunks`` into a stream-mode module as they arrive (the man in the middle); nothing is kept."""
    if spec.mode != "stream":
        raise PtError(PtErr.E_PARSE, f"module {spec.name!r} is a file-mode module")
    return _run(spec, chunks, None, input_name, Tap())


def _hash_file(path: str, tap: Tap):
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            tap.feed(b)


def run_file(spec: ModuleSpec, path: str, input_name: str = "") -> ModuleResult:
    """Run over a file that is already on disk (the local engine; the data is kept). Stream-mode modules get the file as a stream."""
    name = input_name or os.path.basename(path)
    if spec.mode == "stream":
        def chunks():
            with open(path, "rb") as f:
                while True:
                    b = f.read(CHUNK)
                    if not b:
                        return
                    yield b
        return _run(spec, chunks(), None, name, Tap())
    tap = Tap()
    _hash_file(path, tap)                                      # what the module is about to be given
    return _run(spec, None, os.path.abspath(path), name, tap)


def run_piece(spec: ModuleSpec, chunks: Iterable[bytes], name: str, scratch_root: str | None = None) -> ModuleResult:
    """The in situ engine's unit: one piece of remote data goes through the module and is DISCARDED. Stream mode: it never touches the disk. File mode: it is written to a private
    scratch file, handed to the module, and deleted whatever happens."""
    if spec.mode == "stream":
        return run_stream(spec, chunks, name)
    d = tempfile.mkdtemp(prefix="ptpiece-", dir=scratch_root)
    os.chmod(d, 0o700)
    try:
        path = os.path.join(d, "piece.bin")
        tap = Tap()
        with open(path, "wb") as f:
            for c in chunks:
                if tap.n + len(c) > spec.max_input_bytes:
                    break
                f.write(tap.feed(c))
        return _run(spec, None, path, name, tap)
    finally:
        shutil.rmtree(d, ignore_errors=True)               # discarded
