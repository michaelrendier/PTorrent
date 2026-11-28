"""ptorrentd -- the PTorrent loopback daemon (branch ``web-api``).

Serves the browser face and exposes :class:`ptorrent_core.Engine` over HTTP on 127.0.0.1:

``POST /api/rpc``          JSON-RPC 2.0; method names and params are the Engine verbs of ``schema/v1.json`` (``x-methods``).
``GET  /api/events``       server-sent events; ``id`` is the engine's monotonic ``seq``, so a reconnect replays from it.
``GET  /api/files/<hash>`` an artifact's bytes, with ``Range`` (206) for seeking and resuming.
``POST /api/selfcheck``    the page sends what its JavaScript computed; the daemon answers with the core's value.

Run ``python -m ptorrentd --help``. The core stays the only implementation of behaviour; this package only transports it.
"""
__version__ = "0.1.0.dev0"
