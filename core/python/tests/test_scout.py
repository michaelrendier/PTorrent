"""The site scout: words -> politeness, and the doors it must leave shut."""
import http.server
import threading

from ptorrent_core import scout as sc

ROBOTS = """User-agent: *
Disallow: /private/
Disallow: /openapi.json
Crawl-delay: 2
Sitemap: http://example.invalid/sitemap.xml

User-agent: BadBot
Disallow: /
"""
HOME = '<html><head><link rel="alternate" type="application/rss+xml" href="/feed.xml"></head><body><a href="/terms">Terms of use</a> <a href="/about">About us</a> <a href="/private/api-docs">API</a> <a href="https://elsewhere.example/api">Other</a></body></html>'
TERMS = "<p>Anonymous clients may make 20 requests per minute. Clients that put a contact e-mail in the User-Agent may make 60 requests per minute. You need an API key for bulk access.</p>"


def test_parse_robots_picks_our_group_else_star_and_keeps_lines():
    r = sc.parse_robots(ROBOTS)
    assert r["group"] == ["*"] and r["disallow"] == ["/private/", "/openapi.json"] and r["crawl_delay"]["delay_s"] == 2.0 and "line 4" in r["crawl_delay"]["evidence"]
    assert r["sitemaps"] == ["http://example.invalid/sitemap.xml"] and not r["closed_all"]
    assert sc.parse_robots("User-agent: PTorrent\nDisallow: /\n\nUser-agent: *\nAllow: /\n")["closed_all"]
    assert sc.parse_robots("User-agent: *\nRequest-rate: 1/5\n")["request_rate"]["delay_s"] == 5.0


def test_find_limits_reads_sentences():
    got = {round(c["delay_s"], 3) for c in sc.find_limits(TERMS)}
    assert got == {3.0, 1.0}
    assert sc.find_limits("We allow one request every 10 seconds.")[0]["delay_s"] == 10.0
    assert sc.find_limits("at most 200 requests per minute")[0]["delay_s"] == 0.3
    assert sc.find_limits("Be kind to the servers.") == []


def test_find_flags():
    f = sc.find_flags(TERMS + " Please include contact information in your User-Agent.")
    assert "contact_in_user_agent" in f and "key_or_login" in f


def test_decide_slowest_wins_base_otherwise_and_compliance_gate():
    fast = [{"delay_s": 0.3, "evidence": "200/min"}, {"delay_s": 3.0, "evidence": "20/min"}]
    assert sc.decide([], fast, True)["delay_s"] == 3.0                              # several classes: the slowest
    assert sc.decide([], [{"delay_s": 0.3, "evidence": "e"}], True)["delay_s"] == 0.3
    d = sc.decide([], [{"delay_s": 0.3, "evidence": "e"}], False)
    assert d["delay_s"] == sc.BASE["delay_s"] and d["notes"]                           # faster than BASE needs a compliant agent
    assert sc.decide([{"delay_s": 1.0, "evidence": "robots"}], [], False)["delay_s"] == 1.0   # robots is the site's own request
    n = sc.decide([], [], True)
    assert n["delay_s"] == 5.0 and n["source"] == "BASE"


def _server(robots=ROBOTS, status_robots=200):
    seen = []
    pages = {"/": HOME, "/terms": TERMS, "/about": "<p>Nothing here.</p>", "/openapi.json": '{"openapi": "3.0.0"}', "/w/api.php": "MediaWiki API help", "/private/api-docs": "secret"}
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            if self.path == "/robots.txt":
                body, code = robots.encode(), status_robots
            elif self.path in pages:
                body, code = pages[self.path].encode(), 200
            else:
                body, code = b"no", 404
            self.send_response(code); self.send_header("Content-Length", str(len(body))); self.send_header("X-RateLimit-Limit", "20")
            self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def test_scout_reads_a_site_and_leaves_closed_doors_shut():
    srv, seen = _server()
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{srv.server_port}/")
    srv.shutdown()
    assert "/private/api-docs" not in seen and "/openapi.json" not in seen           # robots closes both: never requested
    assert {c["url"].rsplit("/", 1)[-1] for c in p["closed"]} >= {"api-docs", "openapi.json"}
    assert [a["kind"] for a in p["api"]] == ["mediawiki"]
    po = p["politeness"]
    assert po["delay_s"] == 3.0 and po["delay_source"] == "READ" and "robots.txt line 4" not in po["delay_evidence"] and "20 requests per minute" in po["delay_evidence"]
    assert po["parallel"] == 1 and po["parallel_source"] == "BASE"
    assert p["flags"].get("key_or_login") and p["email_may_help"] and p["observed_headers"] and p["feeds"][0].endswith("/feed.xml")
    assert sc.politeness_for(p)["default_delay_s"] == 3.0
    assert "Closed doors" in sc.to_markdown(p)


def test_scout_stops_when_robots_is_down_or_closes_everything():
    srv, seen = _server(status_robots=503)
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{srv.server_port}/"); srv.shutdown()
    assert p["stopped"] and seen == ["/robots.txt"]
    srv, seen = _server(robots="User-agent: *\nDisallow: /\n")
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{srv.server_port}/"); srv.shutdown()
    assert p["stopped"] and seen == ["/robots.txt"] and p["politeness"]["delay_source"] == "BASE"


def test_prose_rate_without_a_contact_request_stays_at_base():
    import ptorrent_core.scout as m
    t = "Anonymous clients may make 20 requests per minute."
    d = m.decide([], m.find_limits(t), False)
    assert d["delay_s"] == m.BASE["delay_s"] and d["notes"]


def test_save_writes_json_and_markdown(tmp_path):
    srv, _ = _server()
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{srv.server_port}/"); srv.shutdown()
    j, m = sc.save(p, str(tmp_path))
    assert open(j).read().startswith("{") and open(m).read().startswith("# 127.0.0.1")


def test_link_words_are_whole_words_so_article_titles_do_not_count():
    rx = sc._LINK_WORDS
    for text in ("Terms of Use", "API", "Developers", "Rate limits", "Open data", "Data dumps", "Licensing"):
        assert rx.search(text), text
    for text in ("Moderate Party", "Shishiro Botan", "Capital ship", "Game Developers Choice Awards".replace("Developers", "Developed")):
        assert not rx.search(text), text


def test_scout_reads_a_policy_on_another_host_and_a_searched_address():
    other, seen_o = _server(robots="User-agent: *\nDisallow:\n")
    main, seen_m = _server()
    pol = f"http://127.0.0.1:{other.server_port}/terms"
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{main.server_port}/", extra=[pol])
    main.shutdown(); other.shutdown()
    assert "/robots.txt" in seen_o and "/terms" in seen_o                      # the other host's robots first, then its page
    assert any(c.get("scope", "").startswith("other host") for c in p["rates_found"]["prose"])


def test_search_queries_name_the_host():
    q = sc.search_queries("www.example.org")
    assert len(q) >= 5 and all("example.org" in x and "www." not in x for x in q)


TABLE = """<table><tr><th>Group</th><th>Description</th><th>Limit (req/min)</th></tr>
<tr><td>Unidentified</td><td>Requests with no identifying characteristics other than IP address</td><td>10</td></tr>
<tr><td>User-Agent only</td><td>Unauthenticated bot requests with a compliant User-Agent header</td><td>200</td></tr>
<tr><td>Authenticated</td><td>Authenticated requests from users who are established editors</td><td>2000</td></tr>
<tr><td>Known client</td><td>Exempt</td><td>Exempt</td></tr></table>"""


def test_table_rows_become_classes_and_we_take_the_row_for_our_class():
    c = sc.find_table_limits(TABLE)
    assert [(x["klass"], round(x["delay_s"], 3)) for x in c] == [("unidentified", 6.0), ("identified", 0.3), (None, 0.03)]
    assert sc.decide([], c, True)["delay_s"] == 0.3                       # compliant: the User-Agent-only row, not the editors' 2000
    assert sc.decide([], c, False)["delay_s"] == 6.0                      # not compliant: the unidentified row (slower than BASE: kept as read)
    assert "10 per min" in sc.decide([], c, False)["evidence"]
    assert sc.find_table_limits("<table><tr><td>a</td><td>5</td></tr></table>") == []      # no unit in a header: not a rate table


def test_copying_restrictions_are_found():
    for text in ("It must not be copied or mirrored without authorization.", "Mirror sites to the web are prohibited.", "no part of the material may be reproduced for any commercial purpose"):
        assert "copy_restriction" in sc.find_flags(text), text
    assert "copy_restriction" not in sc.find_flags("You may copy this page freely and mirror it.")


def test_a_frameset_home_page_is_read_through_its_frames():
    pages = {"/": '<meta http-equiv="refresh" content="0; url=in/start.html" />', "/in/start.html": '<html><frameset><frame src="/in/frame.html"></frameset></html>', "/in/frame.html": '<frameset><frame src="body.html"></frameset>',
             "/in/body.html": "<p>This material must not be copied or mirrored without authorization.</p>"}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = pages.get(self.path, "no").encode()
            self.send_response(200 if self.path in pages else 404); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    p = sc.Scout(pause=0).scout(f"http://127.0.0.1:{srv.server_port}/"); srv.shutdown()
    assert "body.html" in p["flags"]["copy_restriction"] and "COPYING IS RESTRICTED" in sc.to_markdown(p)


def test_licence_text_and_rights_reserved_are_not_a_ban():
    for text in ("any use of the Licensed Material that could lawfully be made without permission under this Public License", "All rights reserved. Permission to use, copy, modify, and distribute this software is hereby granted",
                 "You may not use the Museum's Marks without prior written permission."):
        assert "copy_restriction" not in sc.find_flags(text), text
    for text in ("these pages may not be copied, mirrored, redistributed", "Copying photos and sentences without permission is prohibited.", "当サイトの写真・文章の無断転用はできません。"):
        assert "copy_restriction" in sc.find_flags(text), text
