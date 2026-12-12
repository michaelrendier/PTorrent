"""Rate limits: "not so fast" is waited out and the same page asked again; this machine's own pace for a host."""
import json
import time

from ptorrent_core import resolve as rs
from ptorrent_core.net import HostQueue, HttpResponse, load_host_rates, reset_shared_host_state

WP = "https://en.wikipedia.org/wiki/X"


class Http:
    def __init__(self, *answers):
        self.answers, self.urls = list(answers), []

    def get(self, url, accept=None, extra_headers=None):
        self.urls.append(url)
        status, headers, body = self.answers.pop(0)
        return HttpResponse(url, status, headers, body)


def _resolve(http):
    return rs.resolve(WP, order=["known_api", "html"], http=http, robots=None, robots_ua="x", on_unreachable="allow", extract={})


def test_a_refused_api_call_is_not_turned_into_a_page_request():
    for answer in ((429, {"Retry-After": "7"}, b""), (200, {"Retry-After": "7"}, json.dumps({"error": {"code": "maxlag"}}).encode())):
        http = Http(answer)
        try:
            _resolve(http)
            raise AssertionError("expected RateLimited")
        except rs.RateLimited as e:
            assert e.retry_after == 7.0
        assert len(http.urls) == 1 and "api.php" in http.urls[0] and "maxlag=5" in http.urls[0]


def test_retry_after_reads_numbers_dates_and_nonsense():
    assert rs.retry_after_seconds({"retry-after": "12"}) == 12.0
    assert rs.retry_after_seconds({}) == 0.0 and rs.retry_after_seconds({"Retry-After": "soon"}) == 0.0
    assert rs.retry_after_seconds({"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}) == 0.0


def test_host_rates_file_and_override(tmp_path):
    assert load_host_rates(str(tmp_path)) == {}
    (tmp_path / "host_rates.json").write_text(json.dumps({"EN.wikipedia.org": {"delay_s": 0.05, "why": "t"}}))
    rates = load_host_rates(str(tmp_path))
    assert rates == {"en.wikipedia.org": 0.05}
    reset_shared_host_state()
    q = HostQueue(default_delay_s=0.6, jitter=False, host_rates=rates)

    def gap(url):
        with q.slot(url):
            pass
        t = time.time()
        with q.slot(url):
            pass
        return time.time() - t

    assert gap(WP) < 0.4                                   # the machine's pace for this host
    assert gap("https://example.org/a") >= 0.55            # every other host keeps the job's delay
    q.set_host_delay(WP, 0.5)                              # robots.txt Crawl-delay: never go under it
    assert gap(WP) >= 0.45
    reset_shared_host_state()


def test_a_job_waits_and_asks_for_the_same_page_again(tmp_path):
    import http.server, threading
    from ptorrent_core import Engine
    from ptorrent_core.net import reset_shared_host_state
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/robots.txt":
                self.send_response(404); self.end_headers(); return
            seen.append(time.time())
            if len(seen) == 1:
                self.send_response(429); self.send_header("Retry-After", "2"); self.send_header("Content-Length", "0"); self.end_headers(); return
            body = ("A whole sentence of readable text. " * 5).encode()
            self.send_response(200); self.send_header("Content-Type", "text/plain"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    reset_shared_host_state()
    e = Engine(str(tmp_path / "engine"))
    doc = {"ptorrent_version": "1.2", "type": "corpus", "name": "Slow down", "bin": "s.bin", "urls": [{"tag": "A", "url": f"http://127.0.0.1:{srv.server_port}/a.txt"}],
           "crawl": {"politeness": {"default_delay_s": 0.01, "jitter": False}}}
    jid = e.add(doc)["job_id"]
    e.start(jid)
    for _ in range(100):
        if e._jobs[jid].status not in ("RUNNING", "PREFLIGHT"):
            break
        time.sleep(0.2)
    srv.shutdown()
    assert e._jobs[jid].status == "DONE", e._jobs[jid].error
    assert len(seen) == 2 and seen[1] - seen[0] >= 1.9          # waited as told, then the same page
    reset_shared_host_state()
