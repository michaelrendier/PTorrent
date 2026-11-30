# releases/web — ptorrentd and the browser face (branch `web-api`)

`ptorrentd/` is a CherryPy loopback daemon over `ptorrent_core.Engine` (127.0.0.1 only): JSON-RPC 2.0 at `/api/rpc`
(methods = `schema/v1.json` `x-methods`), server-sent events at `/api/events` (id = seq; reconnect replays), artifact
bytes with Range at `/api/files/<hash>`, `/api/selfcheck`. Every `/api` call needs the session token printed at start;
cross-origin calls are answered only for https://michaelrendier.github.io (plus any `--allow-origin`). `site/` is the ROUGH DRAFT face
(2026-11-28), layout below.

    pip install -e core/python cherrypy pytest      # into this repo's .venv
    cd releases/web && ../../.venv/bin/python -m ptorrentd --engine ~/.ptorrent --port 8801
    .venv/bin/python -m pytest releases/web/tests -q   # 22 tests (2026-11-28: 22 passed)

UNTESTED: Chrome Private Network Access from the https Pages origin (the preflight sends Allow-Private-Network).
Uses the private `artifacts._path`; a public `path_for()` is to be proposed on main.

## Development server on the Yoga (2026-11-28): http://localhost/PTorrent/
`deploy/` holds the live copies: Apache (listening on 127.0.0.1/::1 only) proxies `/PTorrent/` to ptorrentd on 127.0.0.1:8801
(`deploy/ptorrent.conf`, mod_proxy + proxy_http + headers; SSE unbuffered), and a systemd **user** unit runs the daemon
(`deploy/ptorrentd.service`, token in `~/.config/ptorrent/ptorrentd.token`, mode 600, never in the journal). Open
`http://localhost/PTorrent/#token=<token>`; the page moves the token to sessionStorage and clears it from the address bar.
The page uses RELATIVE URLs (`api/rpc`), so it works at `/PTorrent/` and at `:8801/` alike.
Python-under-Apache in general (any CherryPy/Flask/Django site, the way mod_php serves PHP): mod_wsgi daemon mode,
`deploy/python-sites.conf` + `deploy/pyhello_app.wsgi` (http://localhost/pyhello/). ptorrentd stays a proxied resident
process because the Engine owns crawl threads and the SSE streams; a WSGI port is possible later (one daemon process).
Verified 2026-11-28: page 200, JSON-RPC through Apache with Origin http://localhost, SSE through Apache, headless Firefox
(Selenium) reads "engine attached · chain height 1 ✓"; `firefox --screenshot` alone snaps before the fetch returns.

## The site (rough draft, 2026-11-28)
Sources: Transmission 4.0.5 (window and web client), the curses face, the Android Ptolemy Seeder 9.0.
```
site/index.html      shell: menu bar (File Job View Help, F1) · toolbar (New Open | Start Pause Abort | Seed | Inspector)
                     · sidebar · main · status bar (identity, chain height/valid, phonebook counts, running/jobs, seq, connection)
site/css/            bios-blue (curses default) + light; the PAGE never scrolls, every pane is its own viewport
site/js/rpc.js       Session (token: URL fragment -> sessionStorage), rpc(), Store (snapshot + SSE events by seq, named=0)
site/js/viewport.js  VirtualList (only visible rows in the DOM; spacer = full content height) + assertPaneSound (skill §4)
site/js/app.js       pages, inspector, wizard, keys, self-test
```
| sidebar | page | sources |
|---|---|---|
| TRANSFERS: All / Running / Queued / Paused / Done / Error-blocked | job list + filter bar (type, TLP, name) + docked inspector: Overview, Items, Evaluation (σ-face tally), Custody, Security | Transmission list + Details tabs; Android card line `idx/total ✓ ✗`, URL icons ✓ ✗ ▶ ○ |
| Seeding | artifacts held, seed as off/anon/identified, unseed | Transmission seeding; core seed/unseed |
| LIBRARY: Phonebook | search, has-API / has-dump, verify, vote | core phonebook |
| Custody chain | height, validity, every transaction, export native/case/stix/aff4 | core chain |
| PEOPLE: Access requests, Users & identity | incoming/outgoing; ORCID set/verify/clear | core access + identity; **users still to design** |
| SYSTEM: Settings, Event log, Help & getting started |  theme, engine config; event log follows the tail | curses preferences; Android Settings keys deliberately NOT a form yet |
File ▸ New is the curses four-tab wizard (Dataset · Crawler options · Cybersecurity · User information); F8 asks the core
(`ptorrent_build` + `preflight`), errors block F10, warnings do not. Fields the core's build does not read yet are labelled.
`?selftest=1` (or View ▸ Run viewport self-test): CLAMP / FLUSH / THUMB / SWEEP on the live job list and on synthetic
archetypes (empty, short, 5,000 rows, 1,001 rows of 23 px, follow-tail, resize) plus a NEGATIVE CONTROL that must fail.
2026-11-28: all pass, the negative control is caught, no page errors (Selenium, headless Firefox 1400x900).
Findings: (1) no list-of-artifacts query in the core (Seeding only finds artifacts a job names): belongs on main;
(2) preflight blocks three example jobs with "[charging] job requires the device to be charging" on a laptop on battery
(a phone-era rule); (3) core.build ignores the curses crawler fields (resolution, max_pages, delay, UA, ...).

## 2026-11-30 additions
* **Queue right-click menu** (Start, Pause/Resume, Stop, Encrypt/Decrypt seed, Set location, Remove); `ptorrentd/seedcrypt.py` (AES-256-GCM per seed, scrypt-wrapped key, `<name>.ptenc`), API `/api/seed_crypt`.
* **Settings file** `~/.ptorrent/ptorrent.settings` with `ptorrent.settings.default` kept beside it (`ptorrentd/settings.py`, API `/api/settings_file`); themes Red & Blue, Darker Blue, Darker Red, Light.
* **Contact details** (`emails` required, `school_emails`, `phones`): never public; `Profile.verified_view()` is what a verified-ORCID peer will be served once node-to-node serving exists.
* **Introductions** (`ptorrentd/introductions.py`, API `/api/introductions_api`): consent-checked outbox; sent by `mail/send_outbox.php` (PHP `mail()` -> system `sendmail`; Postfix installed send-only 2026-11-30, loopback only) when `PTOL_MAIL_FROM` is set; the trigger (a completed peer download) is not built yet.
* **Help** (`site/js/help.js`): Help & getting started page, a collapsed one-line "what is this page?" strip on every page, tooltips on the sidebar and status bar.
* **Background seal** (`site/img/ptolemy-seal.svg`, built by `tools/build_seal.py` from the Pharos Interface's `nav-seal.svg` and `nav-seal-over.svg`, both states stacked in one SVG with every id prefixed so the two layers' 35 filters each cannot collide): one fixed layer behind the whole app, scaled with `auto 100%` of a full-window box so its height is the browser window's height (`100dvh`), never stretched. Measured 2026-11-30 in headless Firefox: ring height / window height = 0.916 (sized in percentages: a 100 % box, `auto 100%`, SVG width/height 100 %) at 1400×900, 800×600, 1920×500 and 500×1000, centred, square. Panels are "glass" (`--glass`: theme colour at 72 %).
