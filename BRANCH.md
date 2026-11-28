# Branch `curses-ui`: the terminal front end

PTorrent keeps one branch per user interface (and, later, one per operating system: *nix, Windows, macOS). This branch holds the **curses (terminal) UI** over the portable core (`core/python/ptorrent_core`, LGPL-3.0-or-later).

**Scope.** A curses application for find (phonebook), fetch, evaluate in situ, seed and the chain of custody, usable over SSH and on a console with no network beyond what a job asks for. The core stays the single source of behaviour; this branch adds a front end, not a second implementation.

**Conventions.** Python standard-library `curses` only (the Windows branch will need `windows-curses`; keep that out of this branch). Panes are viewports onto content larger than themselves: the scroll offset is clamped, a pane can jump to its top and bottom, and the last row is never clipped (skill `nes-viewport`). Long work runs in a worker thread and reports into a status line; the UI never blocks on the network. Redraw on `KEY_RESIZE`. Every outbound request carries a Mozilla user agent. Tests drive the UI with a fake screen (a stub of the `curses` window), not a real terminal.

**Boundaries.** Changes to `core/`, `spec/` or the `.ptorrent` format go to `main` first and are merged into the UI branches, never forked here. The branch is merged to `main` only when its owner says so.

**People.** Written by Yoga Claude on the Yoga laptop; Carbon Claude (the primary session) answers questions and reviews. Sibling branches: `web-api`, `android` (directory `android/` on `main` today), then one per OS.
