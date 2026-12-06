"""The Wikipedia User-Agent Protocol (useragent.py)."""
import http.server
import threading

from ptorrent_core import useragent as ua


def test_wikipedia_string_is_compliant_and_not_a_browser():
    s = ua.wikipedia()
    assert ua.compliant(s) and not s.startswith("Mozilla/") and s.startswith("PTorrent/") and ua.PROJECT_URL in s


def test_general_string_is_mozilla_style_and_names_us():
    assert ua.general().startswith("Mozilla/5.0") and "PTorrent/" in ua.general() and not ua.compliant(ua.general())


def test_host_matching():
    for u in ("https://en.wikipedia.org/wiki/X", "https://de.m.wikipedia.org/"):
        assert ua.is_wikipedia(u), u
    for u in ("https://notwikipedia.org/", "https://wikipedia.org.evil.example/", "https://example.org/wikipedia.org", "https://mast.stsci.edu/", "https://commons.wikimedia.org/", "https://www.wikidata.org/w/api.php", "https://en.wiktionary.org/"):
        assert not ua.is_wikipedia(u), u


def test_for_url_overrides_the_callers_browser_string_only_for_wikipedia():
    browser = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
    assert ua.for_url("https://en.wikipedia.org/w/api.php", browser) == ua.wikipedia()
    assert ua.for_url("https://mast.stsci.edu/", browser) == browser
    assert ua.for_url("https://mast.stsci.edu/") == ua.general()


def test_contact_can_be_changed_and_is_never_read_from_the_machine(monkeypatch):
    monkeypatch.setenv("PTOL_UA_CONTACT", "wikipedia:en; User:ExampleBot")
    assert "User:ExampleBot" in ua.wikipedia() and ua.compliant(ua.wikipedia())
    monkeypatch.delenv("PTOL_UA_CONTACT")
    assert ua.contact() == ua.PROJECT_URL


def test_http_client_sends_the_protocol_header_to_a_wikipedia_host(monkeypatch):
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers["User-Agent"]); self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    from ptorrent_core.net import HttpClient
    monkeypatch.setattr(ua, "is_wikipedia", lambda url: True)          # a local server stands in for a Wikipedia host
    HttpClient("Mozilla/5.0 browser").get(f"http://127.0.0.1:{srv.server_port}/")
    monkeypatch.setattr(ua, "is_wikipedia", lambda url: False)
    HttpClient("Mozilla/5.0 browser").get(f"http://127.0.0.1:{srv.server_port}/")
    srv.shutdown()
    assert seen[0] == ua.wikipedia() and seen[1] == "Mozilla/5.0 browser"


def _settings(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv("PTOL_UA_SETTINGS", str(tmp_path / "useragent.json"))
    d = dict(email="someone@example.org", share_email=False, share_sites=["wikipedia.org"], reason="higher rate limit")
    d.update(kw)
    return ua.save_settings(**d)


def test_email_is_off_by_default_even_when_stored(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch)
    assert "someone@example.org" not in ua.wikipedia("https://en.wikipedia.org/wiki/X") and not ua.shares_email("https://en.wikipedia.org/")
    monkeypatch.setenv("PTOL_UA_SETTINGS", str(tmp_path / "missing.json"))
    assert ua.settings()["share_email"] is False


def test_email_goes_only_to_the_chosen_sites_when_switched_on(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, share_email=True)
    w = ua.wikipedia("https://en.wikipedia.org/wiki/X")
    assert "someone@example.org" in w and ua.compliant(w) and ua.PROJECT_URL in w
    assert "someone@example.org" not in ua.for_url("https://mast.stsci.edu/", "Mozilla/5.0 x")
    assert "someone@example.org" not in ua.general("https://mast.stsci.edu/")
    assert "someone@example.org" not in ua.for_url("https://commons.wikimedia.org/", "Mozilla/5.0 x")


def test_switching_on_needs_address_reason_and_a_site(tmp_path, monkeypatch):
    import pytest
    for bad in (dict(email=""), dict(reason=" "), dict(share_sites=[]), dict(email="not-an-address")):
        with pytest.raises(ValueError):
            _settings(tmp_path, monkeypatch, share_email=True, **bad)


def test_settings_file_is_private(tmp_path, monkeypatch):
    import os
    _settings(tmp_path, monkeypatch)
    assert oct(os.stat(tmp_path / "useragent.json").st_mode & 0o777) == "0o600"


def test_untouched_placeholder_is_never_sent(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv("PTOL_UA_SETTINGS", str(tmp_path / "useragent.json"))
    (tmp_path / "useragent.json").write_text(json.dumps({"email": "{EMAIL}", "share_email": True, "share_sites": ["wikipedia.org"], "reason": "r"}))
    assert "{EMAIL}" not in ua.wikipedia("https://en.wikipedia.org/") and not ua.shares_email("https://en.wikipedia.org/")
    assert "{EMAIL}" in ua.template() and ua.compliant(ua.template())
