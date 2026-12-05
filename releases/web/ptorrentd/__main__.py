"""``python -m ptorrentd [--engine DIR] [--port N] [--allow-origin URL ...] [--token-file PATH] [--public-url URL]``.

Starts the loopback daemon and tells the user where the page is. The token goes in the URL fragment (``#token=...``):
a fragment is never sent to a server, so it stays out of every access log. With ``--token-file`` the token is written
to that file (mode 600) instead of stdout, so a service's journal never holds it.
"""
import argparse
import os

import cherrypy

from . import auth
from .app import build_app, configure_server


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ptorrentd", description="PTorrent loopback daemon (127.0.0.1 only)")
    ap.add_argument("--engine", default="~/.ptorrent", help="Engine base directory (default ~/.ptorrent)")
    ap.add_argument("--port", type=int, default=8801, help="TCP port on 127.0.0.1 (default 8801)")
    ap.add_argument("--threads", type=int, default=40, help="worker threads: every open page holds one for its event stream (8 froze the page, 2026-12-04)")
    ap.add_argument("--allow-origin", action="append", default=[],
                    help="another origin that may call /api (repeatable), e.g. http://localhost behind Apache")
    ap.add_argument("--token-file", help="write the session token here (mode 600) instead of printing it")
    ap.add_argument("--create-dir", action="store_true", help="permission to create the engine directory (~/.ptorrent) if it does not exist; without it a missing directory is an error (the user is asked first, by the install program or the new-user wizard)")
    ap.add_argument("--keep-token", action="store_true", help="reuse the token in --token-file across restarts (if the file is yours, mode 600 and well formed) instead of making a new one each start")
    ap.add_argument("--ptorrent-dir", default="", help="the .ptorrent library directory the page can list, open and save into (default <engine>/ptorrents)")
    ap.add_argument("--download-dir", default="~/Downloads/PTorrent", help="the default folder for a job's files (the 'save where' default; each job remembers its own)")
    ap.add_argument("--phonebook-interval", type=int, default=900, help="seconds between the daemon's regular phonebook re-verification passes (default 900 = 15 min; 0 = off)")
    ap.add_argument("--phonebook-batch", type=int, default=20, help="entries verified per pass (default 20: never-verified first, then the oldest)")
    ap.add_argument("--phonebook-max-age-days", type=int, default=7, help="an entry is due for re-verification after this many days (default 7)")
    ap.add_argument("--public-url", help="the URL the page is reached at, if not http://127.0.0.1:PORT/ (e.g. http://localhost/PTorrent/)")
    a = ap.parse_args(argv)
    eng = os.path.expanduser(a.engine)
    if not os.path.isdir(eng) and not a.create_dir:
        raise SystemExit(f"ptorrentd: {eng} does not exist. It holds this device's configuration, folders, database and keys; PTorrent creates it only with your permission: "
                         "run again with --create-dir to allow that.")
    token = auth.persistent_token(a.token_file) if (a.keep_token and a.token_file) else auth.new_token()
    allowed = list(auth.DEFAULT_ALLOWED_ORIGINS) + list(a.allow_origin)        # a list: listening on the tailnet adds that page's origin
    configure_server(a.port, a.threads)
    redirect = (a.public_url or "").rstrip("/")           # ORCID matches the registered redirect exactly: no trailing slash
    build_app(a.engine, a.port, token, allowed=allowed, orcid_redirect=redirect if redirect.startswith("https://") else "", ptorrent_dir=a.ptorrent_dir, download_dir=a.download_dir,
              phonebook_interval=a.phonebook_interval, phonebook_batch=a.phonebook_batch, phonebook_max_age_days=a.phonebook_max_age_days)
    cherrypy.engine.start()
    from . import wizard as _wiz
    tn = _wiz.listen_on_tailnet(a.engine, a.port, a.threads, allowed)
    if tn:
        print(f"  also listening on the Tailscale address {tn} (turned on in the setup wizard)", flush=True)
    url = a.public_url or f"http://127.0.0.1:{a.port}/"
    if a.token_file:
        path = os.path.expanduser(a.token_file)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
        print(f"ptorrentd: {url}  (token in {path}; open {url}#token=<that token>)", flush=True)
    else:
        print(f"ptorrentd: {url}#token={token}", flush=True)
    print(f"  allowed origins: http://127.0.0.1:{a.port} {' '.join(allowed)}", flush=True)
    cherrypy.engine.block()


if __name__ == "__main__":
    main()
