# PTorrent handoff specification, version 1

**Status:** version 1, 2026-11-30 (written by Yoga Claude from Cody's design; implemented in `core/python/ptorrent_core/modules.py`, tested in `core/python/tests/test_modules.py`).
**Audience:** anyone writing code (Fortran, C, Haskell, Julia, a shell script, anything) that PTorrent will run over data. Write to this page and your program will accept the stream.
The key words MUST, SHOULD and MAY are used as in RFC 2119.

## 0. The idea

PTorrent is written in Python 3 and does not link to other languages. When a data set is evaluated by code that is not Python, **Python on the machine that holds the data hands the data to your program**: the
*Python handoff*. Your program is a Unix filter: data in, results out. This page is the whole interface. Nothing else crosses it.

A `.ptorrent` declares a module (`evaluation.modules[]`). For external code the module is
```json
{ "name": "mean", "language": "external", "mode": "stream",
  "files": { "mean.f90": "<the Fortran source as text>" },
  "build": ["gfortran", "-O2", "-o", "mean", "mean.f90"],
  "run":   ["./mean"],
  "parse": "json" }
```
Python compiles it (`build`), then hands the data to it (`run`), then turns its output into results. You write no Python. (A researcher who prefers to may write a Python *shim* instead, `language: "shim"`, and call the same helper; section 9.)

## 1. Two modes

| `mode` | the data reaches your program as | choose it when |
|---|---|---|
| `stream` | the **standard input**, as it is read | the data can be read once, front to back: tables, text, CSV, JSON lines, a decompressed stream |
| `file` | a **file path** you are given (`{input}` in `run`) | your code must seek or memory-map: FITS (cfitsio), HDF5, anything with an index |

One run of your program handles **one data item**: a whole file (the local engine) or one downloaded piece (the in situ engine). It is started fresh for each item. Items are never concatenated into one stream.

## 2. The input stream (`stream` mode)

1. The bytes on standard input are **exactly the bytes of the data item**: no header, no trailer, no length prefix, no escaping, no record framing added. End of data is **end of file** on standard input.
2. Text keeps the item's own bytes: PTorrent does not change line endings, encoding or whitespace. A CSV that uses `\r\n` arrives with `\r\n`.
3. The stream is written in pieces (about 1 MiB). **Chunk boundaries mean nothing.** Your program MUST NOT assume that a chunk ends at a line or a record; read until end of file.
4. Your program MAY stop reading before the end of file and exit. The run is then recorded with `input_complete: false` and the hash covers only the bytes that were handed over.
5. Standard input is closed when the data ends. It is **never a terminal**.

## 3. The input file (`file` mode)

1. Your program is started with the data item's **absolute path** where `{input}` appears in the `run` command; if `{input}` does not appear, the path is **appended** as the last argument.
2. The file is the data item, byte for byte, **seekable** and possibly large (many gigabytes is normal). Standard input is empty (`/dev/null`).
3. Your program MUST treat the file as **read-only** and MUST NOT delete or move it. (The local engine keeps the data; the in situ engine deletes its private copy itself after your program exits.)

## 4. The output (standard output)

Standard output carries the **results**. It MUST be UTF-8, one record per line, lines ended by `\n`. The module's `parse` says how a line is read:

**`parse: "json"` (default).** Each result is **one JSON object on one line** (RFC 8259), beginning with `{`.
- Keys are strings. Values are JSON values. A result is a flat or nested object; it MUST NOT span lines.
- **Numbers:** ASCII decimal digits, `.` as the decimal point, an optional exponent (`E+00`, `e-3`); no thousands separators; **no leading `+`; a number MUST have a digit before the point** (write `0.5`, not `.5`; Fortran's `F0.6` prints `.500000`, which is *not* JSON: use `ES` or `F` with a width and a leading zero, see the example).
- **Undefined values:** write `null`. `NaN`, `Infinity` and `-Infinity` are not JSON; PTorrent tolerates them and records them as `null`.
- A line that does not begin with `{`, or is not valid JSON, is **not a result**: it is kept as **log text** (up to 1000 lines, 500 characters each). Print your progress there if you like.
- Limits: a line up to 1 MiB; at most 200,000 results per run; at most 50 MB of standard output per run. Order is preserved.

**`parse: "lines"`.** Every non-empty line is a result `{"line": "<the line>"}`.

**`parse: "raw"`.** The whole of standard output is one result `{"output": "<the text>"}`.

**Standard error** is free text for people. Its last 20 KB is kept if the run fails.

## 5. Exit status

- **0** means the run succeeded. **Any other value** means it failed: the run is recorded as `FAILED` (or `TIMEOUT` if it was stopped), with the exit code and the end of standard error. **Nothing is retried or repaired.**
- Results printed before a failure are kept with the failed run's record. A failed run means the data is **not** marked USED.

## 6. The environment

Your program runs in a **private scratch directory** (mode 700, empty except for what the module shipped), which is its working directory and is **deleted afterwards**. It may write temporary files there. It has:

| variable | value |
|---|---|
| `PTORRENT_HANDOFF` | `1`, the version of this specification |
| `PTORRENT_MODULE` | the module's name |
| `PTORRENT_MODE` | `stream` or `file` |
| `PTORRENT_INPUT_NAME` | the data item's name: a file name (local) or the URL (in situ) |
| `PTORRENT_INPUT_BYTES` | the item's size in bytes, when known (absent otherwise) |
| `PATH` | `/usr/local/bin:/usr/bin:/bin` |
| `HOME`, `TMPDIR` | the scratch directory |
| `LANG`, `LC_ALL` | `C.UTF-8` |

No other variable is passed. Containment (the module and the programs it starts share it):
- **No network.** The program cannot reach the network or any other machine (its own network namespace holds only a loopback interface), unless the module declares `"network": true`. If the host cannot isolate the network the result says `network_isolated: false`.
- **Limits:** memory (`memory_mb`, default 2048), time (`timeout_s`, default 600), 1 GiB for any one file it writes, 512 open files, no core dumps. At the time limit the whole process group is killed.
- No terminal, no input from a person.

## 7. The build step

`build` is a command run **once before each run**, in the scratch directory, with the module's `files` already written there (the source text you shipped). Standard input is empty. Its output is not parsed. It MUST exit 0, or the run fails (and the failure stays on record). Nothing is cached between runs: it compiles again. Use the toolchain the host provides; if it is missing the run fails with the compiler's message.

## 8. Command lines

`build` and `run` are **argument lists**, not shell lines: no quoting, no pipes, no `$VARIABLES`, no globbing. `["./mean"]` runs `mean` from the scratch directory; `["awk", "-F,", "{s+=$2} END {printf \"{\\\"sum\\\": %f}\\n\", s}"]` runs awk. A program on `PATH` is found through the `PATH` above. `{input}` is the only placeholder, and only in `file` mode.

## 9. The Python handoff (what Python does for you)

Every module can `import ptorrent_handoff` (stdlib only; the engine puts it beside the module). An `external` module's Python is exactly:
```python
import ptorrent_handoff as handoff
handoff.build(<build>)             # only if build is given
handoff.run(<run>, parse=<parse>)  # stream or file, by PTORRENT_MODE; prints the results
```
| call | does |
|---|---|
| `build(cmd)` | runs the compile command; a nonzero exit stops the module with that code |
| `stream(cmd, parse=...)` | pipes this module's standard input into `cmd`'s standard input in chunks, in a thread, closing it at end of file; reads the output; returns the results |
| `file(cmd, path=None, parse=...)` | runs `cmd` on the input file (`{input}` replaced by the path) |
| `run(cmd, parse=...)` | `stream` or `file` by the module's mode, then prints every result |
| `emit(obj)` | prints one result line |

Every command it starts is **recorded** (`handoff.json`, returned with the result as `handoff`): `{kind: build|stream|file, cmd, bytes_in, returncode, seconds}`. `bytes_in` is the number of bytes handed over.

## 10. What is recorded and shipped

With each evaluation's output (the `.peval` bundle) travel: the module's record (`name`, `language`, `mode`, `sha256`, the Python source, **every file you shipped**, `build`, `run`, `parse`, the limits), what each run read (`input_name`, `input_sha256`, `input_bytes`, `input_complete`), what each run produced (`results`, `output_sha256`), the exit status and `handoff` commands. The module's `sha256` covers the code and how it is run. Anyone holding the output can see exactly what was done to the data.

## 11. Examples (these are run by the test suite)

**Fortran, stream, declarative.** Reads numbers one per line; prints the mean as JSON.
```fortran
program mean
  implicit none
  real(8) :: x, s
  integer :: n, ios
  s = 0.0d0; n = 0
  do
    read(*, *, iostat=ios) x
    if (ios /= 0) exit
    s = s + x; n = n + 1
  end do
  write(*, '(A,I0,A,ES15.8,A)') '{"n": ', n, ', "mean": ', s / max(n, 1), '}'
end program mean
```
module: `{"name": "mean", "language": "external", "mode": "stream", "files": {"mean.f90": "<the source above>"}, "build": ["gfortran", "-O2", "-o", "mean", "mean.f90"], "run": ["./mean"]}`

**C, file mode.** Receives the path as `argv[1]` (the engine appends it).
```c
#include <stdio.h>
int main(int argc, char **argv) {
  FILE *f = fopen(argv[1], "rb"); long n = 0; int c;
  if (!f) return 2;
  while ((c = fgetc(f)) != EOF) n++;
  printf("{\"bytes\": %ld}\n", n);
  return 0;
}
```
module: `{"name": "count bytes", "language": "external", "mode": "file", "files": {"count.c": "<the source above>"}, "build": ["cc", "-O2", "-o", "count", "count.c"], "run": ["./count"]}`

**awk, stream, no files.** `{"name": "sum", "language": "external", "mode": "stream", "run": ["awk", "-F,", "{s+=$2} END {printf \"{\\\"sum\\\": %f}\\n\", s}"]}`

## 12. Checklist for the author of external code

1. Read standard input **until end of file** (or take the path), in any chunk size; never assume chunks are records.
2. Write **one JSON object per line** (`parse: json`); `null` for undefined; a digit before every decimal point; no `NaN`.
3. Exit **0** on success; any other code on failure, with a reason on standard error.
4. Do not use the network, do not read a terminal, write only in the working directory, treat the input file as read-only.
5. Stay inside the limits (memory, time, output size); stream, do not load everything.
6. Test it without PTorrent: `./mean < data.txt` must print valid JSON lines and exit 0. `python -m ptorrent_core.handoff_check --run ./mean < data.txt` checks the output against this page.

## 13. Versioning

`PTORRENT_HANDOFF` names the version. Version 1 changes only by **addition** (a new optional variable, a new `parse` mode); code written to this page keeps working. An incompatible change is version 2, with a new page, and a module can say which it needs.
