# Branch `web-api`: the browser front end and its web API

PTorrent keeps one branch per user interface (and, later, one per operating system: *nix, Windows, macOS). This branch holds the **web API and the browser UI** over the portable core (`core/python/ptorrent_core`, LGPL-3.0-or-later).

**Scope.** A loopback JSON API (CherryPy) and the pages that call it: find (phonebook), fetch, evaluate in situ, seed, the chain of custody. The core stays the single source of behaviour; this branch adds a front end, not a second implementation.

**Conventions (the HTML skill, section 8).** One app serves the pages and `/api` on one port, bound to `127.0.0.1` only. JSON in and out (`MethodDispatcher`, `json_in`/`json_out`), JSON error pages, large or long responses streamed (generators, `response.stream`), data files handed out with `cherrypy.lib.static.serve_file` (it answers `Range`), progress over server-sent events or a polled `/api/status`, long work in a background task. Every outbound request carries a Mozilla user agent; the pages make no network call except to their own API, so they work offline. A page checks its own JavaScript against the Python core through `/api/selfcheck`. Tests start the server in a thread and call it with `urllib`.

**Boundaries.** Changes to `core/`, `spec/` or the `.ptorrent` format go to `main` first and are merged into the UI branches, never forked here. The branch is merged to `main` only when its owner says so.

**People.** Written by Yoga Claude on the Yoga laptop; Carbon Claude (the primary session) answers questions and reviews. Sibling branches: `curses-ui`, `android` (directory `android/` on `main` today), then one per OS.

**Status (2026-11-30).** The web face is a working draft. Open items are in `TODO.md` under "Web face". This branch also carries core and spec changes (evaluator modules, disclosure, jurisdiction, handoff) that were made here and on `main` in parallel; with the owner's ruling of 2026-11-30 they are merged into `main` together with this branch.

