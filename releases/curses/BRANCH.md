# Branch `linux-curses`: the terminal face (curses) over the ptorrentd daemon

One branch per face and per OS. This branch holds the **terminal face**. It is a **client**: it holds no engine, talks to `ptorrentd` over its JSON-RPC and event-stream API, and the daemon keeps running when the terminal closes.

**Rules of this branch (Cody, 2026-12-13)**
- Keyboard only: the mouse is never enabled (the terminal's own text selection keeps working; nothing is click-only). Navigation after lynx: Down/Up between items, Right/Enter open, Left back to the same item and place.
- Python standard library only (`curses`, `urllib`, `threading`). The web page and the daemon's API are the map for every window; the Qt face is a sibling, not the reference.
- Every daemon call runs on a worker thread; on quit every thread is stopped and joined. A failure is shown in the status row with its reason, never swallowed.
- No .NET, ever. Other OSes get their own branches.

**Run:** `cd releases/curses && ../../.venv/bin/python -m ptorrent_gui`   **Test:** `.venv/bin/python -m pytest releases/curses -q` (from the repository root)

**Status (2026-12-13), release 0.5.0 (testing).** All twelve windows of the web page are built (see `CHANGELOG.md`); 92 tests; run end to end against a live daemon. Open: the phonebook FTS query bug in the core (documented, with tests, in `releases/curses/README.md`), ORCID sign-in completing in a terminal, peer serving.
