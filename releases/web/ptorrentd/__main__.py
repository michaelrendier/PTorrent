"""``python -m ptorrentd [--engine DIR] [--port N]``: start the loopback daemon and print the page URL with its token.

The token goes in the URL fragment (``#token=...``): a fragment is never sent to a server, so it stays out of every log.
"""
import argparse

import cherrypy

from . import auth
from .app import build_app, configure_server


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ptorrentd", description="PTorrent loopback daemon (127.0.0.1 only)")
    ap.add_argument("--engine", default="~/.ptorrent", help="Engine base directory (default ~/.ptorrent)")
    ap.add_argument("--port", type=int, default=8801, help="TCP port on 127.0.0.1 (default 8801)")
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args(argv)
    token = auth.new_token()
    configure_server(a.port, a.threads)
    build_app(a.engine, a.port, token)
    cherrypy.engine.start()
    print(f"ptorrentd: http://127.0.0.1:{a.port}/#token={token}", flush=True)
    print("  (paste the token into https://michaelrendier.github.io/PTorrent/ to drive this engine from there)", flush=True)
    cherrypy.engine.block()


if __name__ == "__main__":
    main()
