"""The new entry point: find (or start) a ptorrentd, then run the keyboard-only :class:`~ptorrent_gui.ui.App` over it. ``python3 -m ptorrent_gui`` calls :func:`main`.

The map for what the windows show is the daemon's web API and the web page (``releases/web``); this module only connects, runs and shuts down gracefully
(the Store's threads are stopped and joined before the terminal is given back).
"""
from __future__ import annotations

import curses
import locale
import sys

from . import boot, config as C
from .daemon import Daemon, Store
from .ui import App
from .registry import WINDOWS


def _ask_plain(title, text, options):
    """boot.ensure's ``choose`` before curses starts: numbered choices on the plain terminal. None = cancelled."""
    print(f"\n{title}\n{text}")
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}")
    try:
        n = int(input("> ").strip())
    except (ValueError, EOFError):
        return None
    return n - 1 if 1 <= n <= len(options) else None


def unicode_ok(cfg: dict) -> bool:
    u = C.get(cfg, "display.unicode", "auto")
    return u == "on" or (u == "auto" and "utf" in (locale.getpreferredencoding(False) or "").lower())


def main(base=None, token_file=None, start_daemon="ask", out_dir=".") -> int:
    locale.setlocale(locale.LC_ALL, "")
    cfg = C.load()
    out = boot.ensure(Daemon(base, token_file=token_file), mode=start_daemon, choose=_ask_plain if start_daemon == "ask" else None)
    if out.daemon is None:
        print(f"PTorrent: no daemon. {out.reason}", file=sys.stderr)
        return 2
    store = Store(out.daemon)
    store.start()
    app = None
    try:
        def go(scr):
            nonlocal app
            app = App(scr, store, cfg, out_dir, unicode_ok(cfg), outcome=out, windows=[(n, cls) for n, cls in WINDOWS])
            app.run()
        curses.wrapper(go)
    finally:
        clean = store.stop()
        if app is not None and app.stop_private and out.info:
            boot.stop_private(out.info)
        if not clean:
            print(f"PTorrent: threads still running at exit: {store.alive_threads()}", file=sys.stderr)
    return 0
