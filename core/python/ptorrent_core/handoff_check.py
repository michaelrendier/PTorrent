"""``python -m ptorrent_core.handoff_check --run ./mean < data.txt``: check an external program against spec/ptorrent-handoff-v1.md without PTorrent.

It does what the Python handoff does: starts the program with the handoff environment, pipes standard input into it (or, with ``--file``, gives it a path), reads standard output
and checks it against section 4 of the specification, then prints a report. Exit status 0 = conforms (warnings allowed), 1 = it does not, 2 = it could not be run.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

from . import modules as M


def check_output(raw: bytes, parse: str = "json") -> dict:
    """Judge standard output by the rules of section 4. Returns {"results": n, "log": n, "errors": [...], "warnings": [...]}."""
    errors, warnings, results, log = [], [], 0, 0
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        errors.append(f"standard output is not UTF-8 ({e})")
        text = raw.decode("utf-8", "replace")
    if len(raw) > M.MAX_STDOUT:
        errors.append("more than 50 MB of output")
    if raw and not raw.endswith(b"\n"):
        warnings.append("the last line has no \\n")
    if b"\r" in raw:
        warnings.append("lines end with \\r\\n: use \\n")
    if parse != "json":
        return {"results": len([l for l in text.splitlines() if l.strip()]) if parse == "lines" else 1, "log": 0, "errors": errors, "warnings": warnings}
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        if len(line.encode("utf-8")) > (1 << 20):
            errors.append(f"line {i} is longer than 1 MiB")
        if not s.startswith("{"):
            log += 1
            continue
        if re.search(r"(?<![\w\"])-?(NaN|Infinity)(?![\w\"])", s):
            warnings.append(f"line {i} has NaN or Infinity: it is recorded as null; write null")
        try:
            o = json.loads(s, parse_constant=lambda c: None)
        except ValueError as e:
            hint = " (a number needs a digit before the point: write 0.5, not .5)" if re.search(r"[:\[,]\s*-?\.\d", s) else ""
            errors.append(f"line {i} begins with {{ but is not valid JSON: {str(e)[:60]}{hint}")
            continue
        if isinstance(o, dict):
            results += 1
        else:
            log += 1
    if results == 0:
        warnings.append("no result lines (a result is a JSON object on one line)")
    if results > M.MAX_RESULTS:
        errors.append("more than 200,000 results")
    return {"results": results, "log": log, "errors": errors, "warnings": warnings}


def run_check(cmd, data: bytes | None, file_path: str | None, parse: str, timeout: int) -> dict:
    work = tempfile.mkdtemp(prefix="pthc-")
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": work, "TMPDIR": work, "PTORRENT_HANDOFF": M.HANDOFF_VERSION,
           "PTORRENT_MODULE": "handoff_check", "PTORRENT_MODE": "file" if file_path else "stream", "PTORRENT_INPUT_NAME": os.path.basename(file_path or "stdin")}
    argv = [a.replace("{input}", file_path) for a in cmd] if file_path else list(cmd)
    if file_path and not any("{input}" in a for a in cmd):
        argv.append(file_path)
        env["PTORRENT_INPUT_BYTES"] = str(os.path.getsize(file_path))
    elif data is not None:
        env["PTORRENT_INPUT_BYTES"] = str(len(data))
    if "/" in argv[0] and not os.path.isabs(argv[0]):
        argv[0] = os.path.abspath(argv[0])             # here ./mean means the program in YOUR directory (inside PTorrent it is the scratch directory the build wrote to)
    t0 = time.time()
    try:
        p = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE if not file_path else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return {"started": False, "error": str(e)}

    pipe, p.stdin = p.stdin, None                  # we feed it ourselves, so communicate() must not touch it

    def feed():
        try:
            if pipe is not None:
                for i in range(0, len(data or b""), M.CHUNK):
                    pipe.write(data[i:i + M.CHUNK])
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                pass
    th = None
    if not file_path:
        th = threading.Thread(target=feed, daemon=True); th.start()
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill(); out, err = p.communicate()
        return {"started": True, "timeout": True, "seconds": time.time() - t0}
    return {"started": True, "timeout": False, "returncode": p.returncode, "stdout": out, "stderr": err.decode("utf-8", "replace"), "seconds": time.time() - t0, "report": check_output(out, parse)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ptorrent_core.handoff_check", description="Check an external program against the PTorrent handoff specification v1.")
    ap.add_argument("--run", nargs=argparse.REMAINDER, required=True, help="the command (an argument list), e.g. --run ./mean")
    ap.add_argument("--file", help="file mode: give the program this file instead of standard input ({input} in the command is replaced)")
    ap.add_argument("--parse", default="json", choices=M.PARSES)
    ap.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args(argv)
    if not a.run:
        print("handoff_check: --run needs a command", file=sys.stderr)
        return 2
    data = None if a.file else sys.stdin.buffer.read()
    r = run_check(a.run, data, a.file, a.parse, a.timeout)
    if not r.get("started"):
        print(f"could not start {a.run[0]!r}: {r.get('error')}", file=sys.stderr)
        return 2
    if r.get("timeout"):
        print("FAIL: it did not finish before the time limit (it must read standard input to the end of file)", file=sys.stderr)
        return 1
    rep = r["report"]
    bad = list(rep["errors"])
    if r["returncode"] != 0:
        bad.append(f"it exited with status {r['returncode']} (0 means success)" + (f": {r['stderr'].strip()[-200:]}" if r["stderr"].strip() else ""))
    print(f"{rep['results']} result line(s), {rep['log']} log line(s), exit {r['returncode']}, {r['seconds']:.2f} s")
    for w in rep["warnings"]:
        print("WARNING:", w)
    for e in bad:
        print("FAIL:", e)
    print("CONFORMS to the handoff specification v1" if not bad else "DOES NOT CONFORM")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
