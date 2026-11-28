# releases/web — ptorrentd and the browser face (branch `web-api`)

`ptorrentd/` is a CherryPy loopback daemon over `ptorrent_core.Engine` (127.0.0.1 only): JSON-RPC 2.0 at `/api/rpc`
(methods = `schema/v1.json` `x-methods`), server-sent events at `/api/events` (id = seq; reconnect replays), artifact
bytes with Range at `/api/files/<hash>`, `/api/selfcheck`. Every `/api` call needs the session token printed at start;
cross-origin calls are answered only for https://michaelrendier.github.io (plus any `--allow-origin`). `site/index.html` is a
PLACEHOLDER that proves the path (snapshot over /api/rpc); the real face replaces it.

    pip install -e core/python cherrypy pytest      # into this repo's .venv
    cd releases/web && ../../.venv/bin/python -m ptorrentd --engine ~/.ptorrent --port 8801
    .venv/bin/python -m pytest releases/web/tests -q   # 22 tests (2026-11-28: 22 passed)

UNTESTED: Chrome Private Network Access from the https Pages origin (the preflight sends Allow-Private-Network).
Uses the private `artifacts._path`; a public `path_for()` is to be proposed on main.

## Development server on the Yoga (2026-11-28): http://localhost/PTorrent/
`deploy/` holds the live copies: Apache (listening on 127.0.0.1/::1 only) proxies `/PTorrent/` to ptorrentd on 127.0.0.1:8801
(`deploy/ptorrent.conf`, mod_proxy + proxy_http + headers; SSE unbuffered), and a systemd **user** unit runs the daemon
(`deploy/ptorrentd.service`, token in `~/.config/ptorrent/ptorrentd.token`, mode 600, never in the journal). Open
`http://localhost/PTorrent/#token=<token>`; the page moves the token to sessionStorage and clears it from the address bar.
The page uses RELATIVE URLs (`api/rpc`), so it works at `/PTorrent/` and at `:8801/` alike.
Python-under-Apache in general (any CherryPy/Flask/Django site, the way mod_php serves PHP): mod_wsgi daemon mode,
`deploy/python-sites.conf` + `deploy/pyhello_app.wsgi` (http://localhost/pyhello/). ptorrentd stays a proxied resident
process because the Engine owns crawl threads and the SSE streams; a WSGI port is possible later (one daemon process).
Verified 2026-11-28: page 200, JSON-RPC through Apache with Origin http://localhost, SSE through Apache, headless Firefox
(Selenium) reads "engine attached · chain height 1 ✓"; `firefox --screenshot` alone snaps before the fetch returns.
