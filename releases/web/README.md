# releases/web — ptorrentd and the browser face (branch `web-api`)

`ptorrentd/` is a CherryPy loopback daemon over `ptorrent_core.Engine` (127.0.0.1 only): JSON-RPC 2.0 at `/api/rpc`
(methods = `schema/v1.json` `x-methods`), server-sent events at `/api/events` (id = seq; reconnect replays), artifact
bytes with Range at `/api/files/<hash>`, `/api/selfcheck`. Every `/api` call needs the session token printed at start;
cross-origin calls are answered only for https://michaelrendier.github.io. `site/` (the page) is not written yet.

    pip install -e core/python cherrypy pytest      # into this repo's .venv
    cd releases/web && ../../.venv/bin/python -m ptorrentd --engine ~/.ptorrent --port 8801
    .venv/bin/python -m pytest releases/web/tests -q   # 22 tests (2026-11-28: 22 passed)

UNTESTED: Chrome Private Network Access from the https Pages origin (the preflight sends Allow-Private-Network).
Uses the private `artifacts._path`; a public `path_for()` is to be proposed on main.
