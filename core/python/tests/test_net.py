

# ── non-ASCII addresses (2026-12-01: UnicodeEncodeError on "ł" killed a whole crawl) ──
def test_iri_to_uri():
    from ptorrent_core.net import iri_to_uri
    assert iri_to_uri("https://en.wikipedia.org/wiki/Wacław_Sierpiński") == "https://en.wikipedia.org/wiki/Wac%C5%82aw_Sierpi%C5%84ski"
    assert iri_to_uri("https://en.wikipedia.org/wiki/%C5%81ukasiewicz") == "https://en.wikipedia.org/wiki/%C5%81ukasiewicz"          # ASCII already: untouched
    assert iri_to_uri("https://en.wikipedia.org/wiki/Śleszyński_(a)?q=ń&x=1#ł") == "https://en.wikipedia.org/wiki/%C5%9Aleszy%C5%84ski_(a)?q=%C5%84&x=1#%C5%82"
    assert iri_to_uri("https://en.wikipedia.org/wiki/Café%20au_lait") == "https://en.wikipedia.org/wiki/Caf%C3%A9%20au_lait"          # existing %20 not double-encoded
    assert iri_to_uri("https://bücher.example/straße") == "https://xn--bcher-kva.example/stra%C3%9Fe"


def test_get_fetches_a_page_whose_address_has_non_ascii_letters():
    import http.server, threading
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path); body = b"ok"; self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    from ptorrent_core.net import HttpClient
    r = HttpClient("test-agent/1.0").get(f"http://127.0.0.1:{srv.server_port}/wiki/Wacław_Sierpiński")
    srv.shutdown()
    assert r.status == 200 and seen == ["/wiki/Wac%C5%82aw_Sierpi%C5%84ski"]
