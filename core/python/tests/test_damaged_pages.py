"""Livy, 2026-12-05: a page cut at the size limit, or whose gzip could not be opened, was saved as raw bytes and marked OK.  A local server plays each failure; no network."""
import gzip
import http.server
import threading

import pytest

from ptorrent_core import textcheck
from ptorrent_core.net import HttpClient, NetError, TooLarge

TEXT = ("Gallia est omnis divisa in partes tres. " * 400).encode()
Z = gzip.compress(TEXT)
CASES = {"/ok": (TEXT, {}), "/okgz": (Z, {"Content-Encoding": "gzip"}), "/twomembers": (gzip.compress(TEXT) + gzip.compress(TEXT), {"Content-Encoding": "gzip"}),
         "/cutgz": (Z[: len(Z) // 2], {"Content-Encoding": "gzip"}), "/notgz": (b"definitely not gzip" * 20, {"Content-Encoding": "gzip"}),
         "/short": (TEXT[:500], {"Content-Length": str(len(TEXT))})}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body, headers = CASES[self.path]
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        for k, v in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def base():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def client(limit=1_000_000):
    return HttpClient("Mozilla/5.0 test", max_bytes=limit)


def test_whole_pages_come_back_whole(base):
    assert client().get(base + "/ok").body == TEXT
    assert client().get(base + "/okgz").body == TEXT
    assert client().get(base + "/twomembers").body == TEXT + TEXT


@pytest.mark.parametrize("path", ["/cutgz", "/notgz", "/short"])
def test_a_damaged_answer_is_an_error_never_a_page(base, path):
    with pytest.raises((NetError, Exception)) as e:
        client().get(base + path)
    assert "cut short" in str(e.value) or "unzipped" in str(e.value) or "IncompleteRead" in repr(e.value)


@pytest.mark.parametrize("path,limit", [("/ok", 1000), ("/okgz", 5000)])
def test_a_page_over_the_limit_is_refused_not_trimmed(base, path, limit):
    with pytest.raises(TooLarge):
        client(limit).get(base + path)


def test_text_check():
    assert textcheck.problem(TEXT.decode()) == ""
    assert textcheck.problem("Ἐμφυλίων Πρώτη — naïve café " * 100) == ""
    assert textcheck.problem(Z.decode("utf-8", "replace"))
    assert textcheck.problem("a\x00b")
    assert textcheck.decode("café".encode("latin-1"), "text/html; charset=ISO-8859-1") == "café"
    assert textcheck.decode(b'<?xml version="1.0" encoding="ISO-8859-1"?><a>caf\xe9</a>').endswith("café</a>")


def test_a_job_that_gets_nothing_is_an_error_not_an_empty_file(tmp_path, base):
    import time

    from ptorrent_core import Engine
    eng = Engine(str(tmp_path))
    CASES["/empty"] = (b"", {})
    jid = eng.add({"ptorrent_version": "1.2", "type": "corpus", "name": "nothing", "bin": "n.bin", "primary_tags": ["X"], "color": "cyan", "description": "t",
                   "crawl": {"seeds": [{"tag": "W", "url": base + "/empty"}], "policy": {"respect_robots": False, "default_delay_s": 0}}})["job_id"]
    eng.start(jid)
    for _ in range(200):
        if eng._jobs[jid].status not in ("RUNNING", "PREFLIGHT"):
            break
        time.sleep(0.05)
    j = eng._jobs[jid]
    assert j.status == "ERROR" and "nothing was saved" in j.error and not j.progress.get("artifact")
