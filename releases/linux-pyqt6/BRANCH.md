# Branch `linux-pyqt6`: the native Linux window (PyQt6) over the ptorrentd daemon

One branch per face and per OS. This branch holds the **Linux PyQt6 face**, built from `web-api` (the daemon and the most complete UI so far). The window is a **client**: it holds no engine, talks to `ptorrentd` over its JSON-RPC and event-stream API, and the daemon keeps running when the window closes.

**Rules of this branch (Cody, 2026-12-12)**
- Python first, tested; a working module is then ported to C. The daemon will later be written in C; the Python daemon stays as the reference it is checked against.
- The face imports Qt widgets only through `ptorrent_qt/qt.py`. Standalone they are PyQt6; run by PtolemyDesktop they are PGui's P-classes (`Pharos/PGui.py`), so it opens as a `PWindow` with no change here. PTorrent never requires PtolemyDesktop. Every name in `qt.WIDGETS` must exist in PGui (`tests/test_pgui_coverage.py`).
- Closing the window leaves the daemon and the seeds running (system tray). Only the tray's Exit stops the daemon.
- Linux only for now. macOS and Windows get their own branches. **No .NET, ever.**

**Install** (`install.py`, no root): makes `~/.ptorrent`, `~/Downloads/PTorrent` (+ `seeds`), `~/.config/ptorrent` (0700), seats `ptorrentd` as a systemd user service, waits for it; the setup wizard is the window's first screen.

**Run:** `.venv/bin/python -m ptorrent_qt`   **Test:** `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest releases/linux-pyqt6/tests -q`

**Status (2026-12-13), release 0.5.0.** Every window of the web page is built (see `CHANGELOG.md`), with cards and a Back stack, four themes, the tray, the installer, the wizard, graceful thread stopping and pixel-exact scrollbars; 141 tests. Not built: peer serving (the daemon itself still lacks the public listener, licence gate and peer download), the C daemon, a single-binary package, the Windows and macOS faces. Android is on its own branch, `ptorrent-android`.
