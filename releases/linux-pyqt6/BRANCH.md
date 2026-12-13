# Branch `linux-pyqt6`: the native Linux window (PyQt6) over the ptorrentd daemon

One branch per face and per OS. This branch holds the **Linux PyQt6 face**, built from `web-api` (the daemon and the most complete UI so far). The window is a **client**: it holds no engine, talks to `ptorrentd` over its JSON-RPC and event-stream API, and the daemon keeps running when the window closes.

**Rules of this branch (Cody, 2026-12-12)**
- Python first, tested; a working module is then ported to C. The daemon will later be written in C; the Python daemon stays as the reference it is checked against.
- The face imports Qt widgets only through `ptorrent_qt/qt.py`. Standalone they are PyQt6; run by PtolemyDesktop they are PGui's P-classes (`Pharos/PGui.py`), so it opens as a `PWindow` with no change here. PTorrent never requires PtolemyDesktop. Every name in `qt.WIDGETS` must exist in PGui (`tests/test_pgui_coverage.py`).
- Closing the window leaves the daemon and the seeds running (system tray). Only the tray's Exit stops the daemon.
- Linux only for now. macOS and Windows get their own branches. **No .NET, ever.**

**Install** (`install.py`, no root): makes `~/.ptorrent`, `~/Downloads/PTorrent` (+ `seeds`), `~/.config/ptorrent` (0700), seats `ptorrentd` as a systemd user service, waits for it; the setup wizard is the window's first screen.

**Run:** `.venv/bin/python -m ptorrent_qt`   **Test:** `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest releases/linux-pyqt6/tests -q`

**Status (2026-12-12):** first slice. Done: installer, daemon client with live events, Jobs window (filters, tints, progress, right-click menu, Start asks before re-fetching), setup wizard, tray with Exit. Not yet: seeding, phonebook, custody, requests, friends, users, profile, help, settings, log, create wizard, missing-seed dialog, themes beyond Red & Blue and light, and the decentralized serving the daemon itself still lacks (see the primer 2026-12-07).
