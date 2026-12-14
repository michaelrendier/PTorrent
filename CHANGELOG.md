# PTorrent Changelog

Each release is a foundational inclusion — full version increment.

---

## 2026-12-13 (main) core: phonebook search treats a query as text
- `Phonebook.search` passed the raw query to FTS5 `MATCH`: `x-ray`, `bullet-cluster`, `1E0657-558`, `a:b` and `*` raised `OperationalError` (found by the curses face's tests; the web page had the same fault). Valid FTS5 syntax still works; text SQLite rejects is searched as plain quoted terms, and a query with nothing searchable (`*`) returns no entries. `core/python/tests/test_phonebook_search.py` (5 tests).

## 2026-12-13 (linux-curses) 0.5.0 — the terminal face
- New entry point `python -m ptorrent_gui` (`releases/curses`): a keyboard-only client of `ptorrentd`; no engine in the process, the daemon and the seeds keep running when it quits. The earlier in-process shell is kept as `--classic`.
- Boot: finds the daemon or, before taking over the screen, asks to start the installed systemd user unit, seat it as one, or start a private detached daemon (`--start-daemon no|ask|service|seat|private`); a private one is stopped only if you say so.
- All twelve windows of the web page, in its order, each over the same daemon calls: Jobs (+ live job card; filters, tagging, start/pause/abort/seed/remove), Seeding (incl. HELD disclosure release), Create / edit (library, edit in `$EDITOR`, the four-tab wizard, add as job), Phonebook, Custody chain (+ export), Access requests (+ jurisdiction acknowledge, grant, deny, clarify), Friends (+ sealed chat), Users & identity, Profile, Settings (console and daemon), Log, Help.
- Navigation after lynx (arrows between items, Right/Enter open, Left back to the same item and place), no mouse ever; footer, key map and help generated from each window's own command list; global keys always visible.
- Graceful stopping: every daemon call is a Store worker thread; the event stream and the Store are stopped and joined on quit.
- Found while building (kept with tests; the phonebook one is fixed, see above): the core phonebook search passed raw text to FTS5 `MATCH` (hyphens, `*`, `"`, `:` gave `OperationalError`: `x-ray`, `1E0657-558`); `artifact.seeders` is a list on a real daemon; the older `test_settings.py`/`test_wizard.py` leaked their patches into later tests (fixed: they restore them).
- 95 tests (`.venv/bin/python -m pytest releases/curses -q` from the repository root). Not in 0.5.0: ORCID sign-in completing inside a terminal (it needs a browser), Wikimedia / Google sign-in (web face), peer serving.


## 2026-12-13 (linux-pyqt6) 0.5.0 — the Linux PyQt6 face
- New face `releases/linux-pyqt6` (`python -m ptorrent_qt`): every window of the web page as native widgets over the `ptorrentd` API (Jobs, Seeding, Phonebook, Custody, Requests, Friends + chat, Users, Profile, Create / edit with the Sanitize step, Settings, Log, Help, setup wizard), four themes, presence light, menus and shortcuts.
- Cards: every window is a card; a detail (a job's information, a chat, a request, an artifact, an entry, a transaction, an event) opens on top with ‹ Back, a breadcrumb, and Esc / Alt+Left / the mouse back button; choosing a window starts a fresh stack.
- Tray: closing the window hides it; the daemon and the seeds go on; only the tray's Exit stops the daemon (`systemctl --user stop ptorrentd`). The tray announces finished and failed jobs.
- Install: `install.py` (no root) makes `~/.ptorrent`, `~/Downloads/PTorrent`, seats `ptorrentd` as a systemd user service, writes the menu entry and the login-autostart entry (`--minimized`); an existing different unit or entry is kept as `.bak-<time>`.
- Runs standalone or through PtolemyDesktop's PGui (`ptorrent_qt/qt.py` picks the P-classes; the face obeys PGui's minimize / restore / close). Needs PGui aliases added to `Pharos/PGui.py` (PtolemyDesktop repo).
- Scrollbars: tables scroll by pixel; every scroll region passes the Yoga-nes-viewport test (clamp, flush, thumb, sweep) at two window sizes (`tests/viewport_qt.py`, `test_scroll.py`).
- Graceful stopping: per-window `CallGroup` and `shutdown()`; a worker is released only after its thread has ended; a late answer for a deleted widget is a counted discard and any other callback error is kept in `Call.errors`; `sys.excepthook` logs instead of PyQt6 aborting. Found and fixed: Qt aborts the process on a QThread destroyed while running and on any uncaught slot exception.
- Daemon fix (`releases/web/ptorrentd/wizard.py`): tailscaled that has not finished starting reports `"TailscaleIPs": null`, which crashed the daemon at boot until systemd restarted it. Regression test added.
- 141 tests (`QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest releases/linux-pyqt6/tests`), three clean runs; PyQt6 6.12.1 (GPL v3) added to `requirements.txt`.
- Not in 0.5.0: peer serving (the daemon still lacks the public listener), the C daemon, packaging as a single binary, the Windows and macOS faces.


## 2026-12-02 (web-api)
- Status **SEEDING**: `Engine.seed()` switches the finished jobs that hold the artifact from DONE to SEEDING, `unseed()` back; any caller gets it. Right-click ▸ **Seed** / **Stop seeding** on a finished job; Settings ▸ **Auto-seed** (`auto_seed` in ptorrent.settings, default false) seeds on finish; a refused auto-seed leaves the job DONE with `progress.seed_note` and a `SEED_REFUSED` event. A SEEDING job survives a restart; `requeue` unseeds first. Sidebar filter "Seeding".
- A finished job no longer carries an old error; a finished crawl with an artifact is not red for a bin it never produced.
- The lists remember where they were (scroll offset and selected row, one per sidebar filter; also the Seeding page): kept through updates and browser refreshes (`Pos`, localStorage).
- Tests: `test_seeding_status.py`, settings/ptorrentd additions, `manual_seed_ui.py` (Firefox).

## Web face — 2026-11-30 (branch `web-api`)

- **Queue right-click menu** (Start, Pause/Resume, Stop, Encrypt/Decrypt seed, Set location, Remove).
- **Seed encryption at rest**: AES-256-GCM in 1 MiB chunks, a fresh key per file wrapped by scrypt(passphrase), `<name>.ptenc`; the plain file is removed only after a verified round trip; events carry hashes, never the passphrase. `ptorrentd/seedcrypt.py`, `/api/seed_crypt`.
- **Settings file** `~/.ptorrent/ptorrent.settings` with `ptorrent.settings.default` kept beside it (restored if deleted; a damaged file is kept aside). Themes: Red & Blue, Darker Blue, Darker Red, Light.
- **Contact details tied to ORCID**: email required; school mailbox and phone optional; never public; `Profile.verified_view()` for a verified-ORCID viewer.
- **Introductions**: when a seed is downloaded between researchers, an outbox message introduces them (consent-checked); sent by `mail/send_outbox.php` through PHP `mail()` to the system `sendmail` (Postfix, send-only).
- **Help & getting started** page, a one-line help strip on every page, tooltips.
- **Background seal**: the Pharos Interface seal (resting and mouseover states) in one SVG, sized in percentages of the browser window's height behind every page; glass panels.
- **Regular phonebook update**: the daemon re-verifies due phonebook entries by itself (default every 15 min, 20 per pass, due after 7 days; `--phonebook-interval/-batch/-max-age-days`); the Phonebook page shows the schedule; `/api/phonebook_schedule`.
- **Prime Directive list builder fixed and rebuilt** (`aggregators/prime_directives`): one orchestrator with a `flock` (the chained `pgrep -f` watchers never fired), bullet-list pages no longer silently empty ("List of sieges" 0 -> 1,906 titles), failures shown and retried, `continue` followed, category-tree harvest for a huge PD III with the cost of war, PD I (analytical mind) and PD II (thinking mind) small and separate, `.ptorrent` files assembled and validated by the core.
- **A finished job whose data set was deleted returns to QUEUED**: new core verb `requeue` (`Start` on a DONE job is a no-op by design, so "fetch again" did nothing), and the daemon requeues a DONE job every 30 s when files it was seen holding are gone (`Downloads.reconcile`; ignored jobs, encrypted `.ptenc` files and jobs never seen complete are left alone); the Start dialog requeues a DONE job first.
- **Crawls are resumable**: every fetched item is appended to a spool (`<engine>/tmp/<job>.spool.jsonl`) as it arrives, so a daemon restart or crash no longer throws away hours of fetching (it used to hold every page in memory until the job finished); a restarted job skips what the spool holds and fetches the rest; the spool is removed when the artifact is written, and by `requeue`; an aborted job keeps its spool. `Crawler.run(job_id, skip=…)`.
- **Crawler: one bad page no longer kills a job, and host pacing is shared by every job.** `http.client.IncompleteRead` (and other HTTP/OS errors) now retry the page, then mark that item `ERROR` with the reason and carry on (it used to abort the whole 10,000-page job). The per-host delay (`HostQueue`) is process-wide, so four jobs aimed at one host keep ONE request per delay in total (before, each job paced itself and four jobs hit the host four times as often); the slowest delay any job asks for wins.
- **Julius Caesar corpus** (`aggregators/caesar_corpus`): 13 `.ptorrent` files, one per author (Caesar, Cicero, Cato, Plutarch, Appian, Dio, Suetonius, Sallust, Livy, Lucan, Florus, Nepos, Valerius Maximus), 234 explicit links pinned to commits of the Perseus repositories and to LacusCurtius pages, Latin or Greek then English side by side, tiered weights (assigned), a manifest with every file's licence basis; each file is parsed by the core before it is written; a `verify` stage checks every link answers.
- **Selected rows that are running, done or missing now look selected**: the status tint and the selection colour were two classes on one element and the tint came later in the stylesheet, so only queued rows showed selection; the selection colour now wins and the status colour stays as a bar on the left edge (`releases/web/tests/manual_selection_ui.py` checks it in a real browser).
- **Resume after a daemon restart now really resumes**: a job restored as PAUSED has no worker, and `resume` only changed its label to RUNNING, so the page said "running" while nothing downloaded; `resume` now starts a worker when there is none (a crawl carries on from its spool).
- **The `tap_adql` source adapter** (`core/python/ptorrent_core/tap.py`): an evaluation job whose `source` is an IVOA TAP service now runs. The ADQL `SELECT` is sent to `<endpoint>/sync` and the answer (VOTable TABLEDATA or CSV) is parsed row by row straight into the evaluator, so memory does not grow with the answer (tested: flat while the answer grows 4×). The result carries a `source` report: rows read, the query, and whether the answer was TRUNCATED (the service's OVERFLOW flag, or the row count reached `max_rows`): a capped answer is a subset in the service's own order, not a random sample, and not reproducible (seen at IRSA). A broken stream, a service error, or a query that returns no rows ends the job in ERROR with no result recorded; abort records nothing; only the connection is retried (3 tries, before the first byte). Safety: SELECT only, http(s) without credentials, `max_rows` 1 to 10,000,000, no loopback/private endpoints for a job that did not originate here, Mozilla user agent. Other source modes still stop with an explanation. The evaluator now keeps the first 20 row problems and counts the rest (`error_count`). Tried live: 2,000 rows from IRSA 2MASS in 7 s.
- **TAP asynchronous mode and a fault-tolerant stream** (`tap.py`, `tap_mode` = auto | sync | async; auto = async above 100,000 rows). Async uses the IVOA UWS pattern: the query becomes a job on the service (`POST /async`, `PHASE=RUN`, poll `/phase`), no connection is held while it computes, the result is a fixed file read again if the download breaks, and the job is deleted when done. Faults: connection tries with back-off; async stream breaks re-read the SAME result and skip the rows already evaluated exactly (8 waits, 5 s to 5 min); `<engine>/tmp/<job>.tap.json` holds the remote job and, every 20,000 rows, the rows evaluated and the evaluator's tally, so a daemon restart re-attaches to the same remote job and carries on (checkpoint tied to the query); a job the service has expired is reported, never silently re-run; abort deletes the remote job; sync breaks restart the whole evaluation from zero (3 attempts, nothing counted twice). The page shows the service's phase while it waits. Found by testing: `http.client` treats a fixed-length body that ends early as a clean end, so a truncated CSV answer would have passed as complete; every stream is now checked against Content-Length. Tried live: 3,000 rows from IRSA 2MASS through async in 2.4 s.
- **The app on GitHub Pages, presence, verified email, friends and encrypted chat** (§9.4). The app is now served from `/PTorrent/app/` on Pages; it asks which daemon is yours (address + token) and calls it cross-origin; the landing page button opens it and forwards the ORCID return to it. A light under the profile button shows ONLINE/PASSIVE/OFFLINE (automatic from focus, use and heartbeats; a click cycles red, yellow, green, automatic; two new settings, default 5 minutes each). *Verify…* on a profile email sends a one-time link (24 h, hashed at rest) and shows a blue check, with a second mark when the email is also public on the ORCID record. Friends by email (ORCID optional, with an orcid.org search button), request and approval, a per-friend Share box for contact fields, and a text chat sealed end to end between the two daemons (Ed25519 + X25519 + AES-256-GCM, pinned keys, safety code, signed and replay-checked calls, queue for up to 14 days). New: `presence.py`, `emailverify.py`, `peers.py`, `netaddr.py`, `site/js/people.js`, `site/js/dom.js`; endpoints `presence_api`, `friends_api`, `chat_api`, `email_api`, `email_confirm`, `/peer/*`. Found by testing, fixed: signature headers must be read case-insensitively; the guard stripped the email link's own `?token=`.
- **Fix: Users & identity ▸ Verify now does the ORCID OAuth.** It only ran the public-record lookup (a claim check) and said "verification requested". It now starts the sign-in at orcid.org when ORCID is set up (the lookup remains as a labelled fallback when it is not). And because a page's session token belongs to one origin, a sign-in begun on `http://localhost/PTorrent/` returned to the registered `https://127.0.0.1/PTorrent` with no token and was refused: the page now moves to the redirect's origin first, carrying the token in the #fragment, then continues.
- **Tools menu and Move Seed**: the first tool moves a job's seed files (and their `.ptenc` copies) to another folder and points the job at it. Same drive: a rename; another drive: streamed, sha256 read back and compared, then the original removed; nothing is overwritten, an identical file already there is accepted (a failed move can be repeated), the location changes only when every file is in place; runs in the background with progress; refused while the job runs; the job shows as moving, never as "files missing", while it does. In the Tools menu and the job's right-click menu. `ptorrentd/seedmove.py`, `/api/seed_move`.
- **README rewritten as a software manual**; the curses screens moved verbatim to `releases/curses/README.md`.

---

## v8.0 — 2026-06-17

### In-Situ σ-Face Evaluator

PTorrent can now evaluate Ainulindale σ-face predictions directly against
live scientific datasets — without downloading them. The computation travels
to the data.

**Evaluator (skills/evaluator.py):**
- `EvaluationRunner` — traverses remote datasets via registered adapters
  (TAP/ADQL, FITS, HDF5, etc.), computes σ-face per row from the ptorrent's
  evaluation spec, writes a `.peval` result. Dataset is never materialised.
- J-ratio extraction priority: `j_col` → `j_num_col/j_den_col` → `j_expr`
  → named `fn` → adapter `value`
- `j_expr` — portable arithmetic expression (researcher-defined, lives in the
  ptorrent file). Evaluated with restricted namespace: `+−×÷**`, `sqrt`, `abs`,
  `max`, `min`, `log`, `log10`, `exp`, `pi`, `e`. No external code required.
- `j_expr_cols` — declare needed columns for TAP minimum-column selection
- 11 named evaluation functions for known dataset types:
  `σ_face_bao_residual` (DESI/WMAP/Planck BAO), `σ_face_rotation_curve`
  (SPARC/Vera Rubin), `σ_face_spectral` (JWST/EHT), `σ_face_cmb_residual`,
  `σ_face_photometric` (2MASS/Gaia), `σ_face_s16` (Gaia DR3 astrometry),
  `σ_face_multiband` (2MASS J/K, Vera Rubin u/y), `σ_face_black_hole` (EHT),
  `σ_face_cmb_peaks` (Planck S/N per multipole), `σ_face_temperature_deviation`
  (WMAP), `σ_face_signal` (SETI), `σ_face_bec_bullet` (Bullet Cluster BEC)
- Multi-source evaluation: v2 ptorrent format (`sources` array). Each source
  streamed independently; face tallies merged into one `.peval` with
  per-source breakdown.
- `σ-face assignment`: J < D* → ∞; D* ≤ J < 1 → ½; 1 ≤ J < 1/D* → 1;
  1/D* ≤ J < 1/D* + Ω_ZS → 2; J ≥ 1/D* + Ω_ZS → ∞

**seed_runner.py:**
- Dispatch by ptorrent type: `evaluation` → EvaluationRunner (new);
  `phonebook` → no-op (index only); `corpus/transfer/dataset` → unchanged

**Evaluation ptorrents (ptorrents/):**
- `gaia_dr3_σface.ptorrent` — kinematic energy proxy from DR3 proper motions
- `desi_dr1_bao_σface.ptorrent` — BAO D_M/r_drag ratio
- `planck_cmb_σface.ptorrent` — S/N per multipole (C_l / σ_C_l)
- `eht_m87_σface.ptorrent` — visibility amplitude (ring structure)
- `jwst_nirspec_σface.ptorrent` — peak flux / continuum spectral ratio
- `vera_rubin_σface.ptorrent` — rotation curve + u/y multiband
- `seti_breakthrough_σface.ptorrent` — signal power / drift-rate coherence
- `wmap_cmb_σface.ptorrent` — ΔT pixel deviation
- `allsky_2mass_σface.ptorrent` — J/K magnitude ratio
- `bullet_cluster_bec.ptorrent` — BEC interference fringe test; four-source
  (Clowe 2006 lensing κ, Chandra X-ray, Bradač strong lensing, Markevitch
  bow shock); CDM null vs BEC fringe-band discriminant

**Results (peval/):**
- 9 `.peval` result files: Gaia, DESI, Planck, EHT, JWST, Vera Rubin, SETI,
  WMAP, 2MASS — first in-situ Ainulindale evaluation run, 2026-06-14
- `sparc_σface.peval` — first SPARC rotation curve result, 2026-06-14

**Spec:**
- `spec/ptorrent-format-v1.md` → v1.1: evaluation object fully documented:
  j_expr syntax + restricted namespace, j_expr_cols, methodology field,
  σ-face assignment table, J-ratio priority order, minimum viable block,
  complete annotated example

---

## v7.0 — 2026-06-03

### Responsible Disclosure Open Protocol (RDOP)

PTorrent formally defines an open protocol for responsible disclosure of
security vulnerabilities discovered during research.

**Chain (ptorrent_chain.py):**
- +7 transaction types: EVALUATE, CLASSIFY, ACKNOWLEDGE, DISCLOSE, REVOKE,
  FLAG, NOTIFY — complete security lifecycle on-chain
- `evaluate()` — Data Transversal result with parallel β-merge semantics
- `classify()` — security classification with embargo enforcement
- `acknowledge()` — warning_hash proof of informed consent
- `disclose()` — embargo lift, classification drop
- `notify()` — agency notification committed BEFORE send (chain is authoritative)
- `flag()` / `is_flagged()` — malicious file block, no override
- `get_classification()` / `is_embargoed()` / `get_evaluations()` / `get_notifications()`

**Disclosure module (skills/disclosure/):**
- `stix_builder.py` — STIX 2.1 vulnerability/CoA/report/bundle (pure Python)
- `notifier.py` — NIST, CISA, MITRE, CERT/CC, NCSC, ENISA dispatch
  - TAXII 2.1 client for CISA AIS machine-readable submission
  - Structured email with STIX bundle attachment
  - `pre_check()` — queries NVD + KEV before filing

**Adapters (skills/adapters/):**
- `nist_nvd_adapter.py` — NVD CVE database query (API key optional)
- `cisa_kev_adapter.py` — CISA KEV catalog (public domain, cached)
- Full scientific adapter stack: FITS, HDF5, MRT, VOTable, Fortran binary,
  COBOL VSAM + EBCDIC, GitHub API, IVOA TAP/ADQL

**Safety (skills/sandbox.py, skills/preflight.py):**
- Python execution sandbox — blocks subprocess/ctypes/system paths
- Pre-flight resource checker — storage/RAM/temp/battery/embargo hard gates
- ThermalMonitor — continuous pause/resume at 48°C/40°C
- doc/ANDROID-SAFETY.md — VBMeta/build.prop protection guide

**Format specs:**
- ptorrent-format-v1.md: +evaluation type, +security block, +resources block,
  +data_model object
- ptorrent-chain-v1.md: +13 new transaction types documented, v1.2

**Documentation:**
- wiki/Responsible-Disclosure-Protocol.md — formal RDOP specification
- wiki/Agency-Interface.md — NIST/CISA/MITRE interface, email templates
- wiki/Security-Classification.md — classification levels, enforcement procedures
- README.md — RDOP section with NIST/CISA invitation

---

## v6.0 — 2026-06-01

### New ptorrents

- **`framenet.ptorrent`** — FrameNet 1.7 corpus (semantic frame database).
- **`riemann_zeros.ptorrent`** — first 100,000 Riemann zeros corpus.
- Updated: english_complete, mathematics, physics, foundations, meaning, python, fermat.

---

## v5.0 — 2026-05-31

### APK
- **PGui color scheme**: red (`#cc2200`) → cyan (`#00ffff`) → blue (`#0055ff`) gradient
  matching PtolemyDesktop window compositor palette. J_pos / critical line / J_neg.
- **Status bar inset fix**: content no longer overlaps Android system UI.
  WindowInsetsCompat applied dynamically at runtime — handles notches, punch-holes,
  foldables correctly.
- **White text + white glow shadow**: `setShadowLayer(3f, 0f, 0f, WHITE)` on all
  TextViews. Single rule, zero overhead, readable on all dark backgrounds.
- **Gradient accent stripe**: horizontal red→cyan→blue stripe at top of each corpus
  card, matching PGui's 6px title bar stroke.
- **Settings screen**: storage directories, MCP server toggle + port, network
  (UA selection, timeout, retry, WiFi-only), seeder (threads, checkpoint interval),
  cloud sync stubs (Google Drive, Dropbox, OneDrive, iCloud, Samsung Cloud),
  API credentials (encrypted), about/ORCID.
- **Settings button** (⚙) added to toolbar row.
- **MCP server stub**: ACTION_MCP_START / ACTION_MCP_STOP wired to SeedService.
  Ktor integration pending.

### Corpus
- **Fermat Bibliography renamed**: `Prime Directive III — War Corpus` →
  `Prime Directive III — Fermat Bibliography`. It is a bibliography, not a war corpus.
  Bin: `monad_war.bin` → `monad_fermat.bin`.
- **Crawler rewrite**: `_fetch_text()` in corpus.py replaced with API-first crawler:
  - Wikipedia/Wiktionary → MediaWiki extracts API (clean plaintext, no HTML)
  - arXiv → structured abstract extraction
  - SSL fallback for institutional servers with cert mismatches
  - robots.txt compliance with per-host cache
  - Mozilla/5.0 UA path for sites that block bot UAs (403 fallback)
- **Corpus save bug fixed**: `GenericCorpus.__init__` used `load_bin()` which added
  the bin path to `_protected_paths`, silently preventing `save_session()` from
  writing. Fixed: `load_checkpoint()` added to Engine (loads state without
  path protection).
- **GEOMETRIC INIT bins cleared from phone**: all previous zero word_count bins
  deleted. Clean restart with corrected crawler.

### Engine (monad.py)
- **Mind's Eye speak routing**: `generate` dispatch routes through
  `_speak_depth()` → `contemplate()` → `mind_eye.describe()` instead of
  bare `engine.generate()`. Callosum geometry informs word selection.
- **`see_text()`**: encodes text prompt into second 𝕆 (psi2) via spectral
  analysis — mean E, spread, depth, β mean, vocabulary coverage, BAO proximity.
- **`contemplate(depth)`**: multi-pass psi2 settling before callosum crossing.
  Depth 1 for casual speech, 5+ for mathematical reasoning.
- **`describe(n_words)`**: n_words parameter added (was hardcoded 8).
- **`load_checkpoint()`**: loads pickle state without path protection —
  for corpus bins that need both load and save to the same path.

### daemon.c (PtolC)
- `monad_speak_oct()` identified as C-side callosum approximation (interference
  score: content × observer beat frequency). Wired as default in daemon.c
  HEAR handler (replaces bare `monad_speak()`).

---

## v4.0 — 2026-05-30

**Android APK v2.0 — PTorrent Protocol + Corpus Detail Pages**

Physics and Mathematics corpora operational. Full Android APK v2.0 released.

### Android APK v2.0 — `android/PtolemySeeder/`

- **PTorrent format** — `.ptorrent` JSON file is the distribution unit for new corpora.
  Two delivery paths: `adb push` to `inbox/` (FileObserver auto-picks up) or tap-to-open
  via intent filter (`application/x-ptorrent`, `*.ptorrent`).
- **Corpus detail page** — tap any card → `CorpusDetailActivity`: header (name, status, description,
  primary tag chips, bin path), live stats grid (Total / Studied / Skipped / Success Rate),
  full URL list with per-URL status icons (○ PENDING ▶ ACTIVE ✓ STUDIED ✗ SKIPPED).
  Incremental list update — only changed rows are redrawn.
- **Transmission toolbar** — ▶ Resume All · ⏸ Pause All · ✕ Clear Done · ＋ PTorrent picker.
  Pause blocks Python fetch threads at URL granularity via `AtomicBoolean` in Kotlin bridge.
- **URL pre-population** — SeedService parses all `.txt` corpora at startup; full URL lists
  are visible in detail pages before seeding begins.
- **FileObserver inbox** — watches `extDir()/inbox/` for `.ptorrent` drops (CLOSE_WRITE | MOVED_TO).
  API-safe: File-based constructor on API 29+, deprecated path-based on API 26–28.
- **seed_runner.py** — new `run_one(entry, ...)` function for single-corpus PTorrent seeding.
  `_seed_one` extracted as shared helper.
- **Notification** — Pause/Resume toggle action in notification drawer.
- **versionCode 4, versionName "2.0"**

### New Corpora

- **`physics_corpus.txt`** — ~130 URLs across 10 parts.
  Tags: FOUNDATIONS, WAVES, RESONANCE, QM, GR, COSMOLOGY, DARKMATTER, YANGMILLS,
  FLUIDMECH, SPECTRAL, GRAVITY, CONTEXT.
- **`mathematics_corpus.txt`** — ~130 URLs across 12 parts.
  Tags: PRIMES, RIEMANN, SPECTRAL, MODULAR, HARMONIC, GEOMETRY, ALGEBRA, ANALYSIS,
  NUMBERTHEORY, CLAY, CONTEXT.

### Wiki

- **`wiki/PTorrent-APK-v2.md`** — full v2.0 reference: PTorrent format, adb workflow,
  pause architecture, corpus colours, version history.

---

## v3.0 — 2026-05-30

**Android APK v1.0 — Torrent Architecture**

Dynamic corpus manifest. Any corpus can be added by pushing an updated
`corpus_list.json` via adb — no APK rebuild required.

### Android — `android/PtolemySeeder/`

- **`corpus_list.json`** — torrent manifest: name, bin, txt, primary_tags, color per entry.
- **`SeedService.kt`** — rewritten: dynamic `Map<String,CorpusState>` LiveData,
  one thread per manifest entry, `loadCorpusOrder()` parses JSON at launch.
- **`MainActivity.kt`** — rewritten: fully programmatic layout, one card per corpus,
  color-coded by manifest entry (gold/blue/red/green/purple).
- **`seed_runner.py`** — rewritten: reads `corpus_list.json`, spawns one thread
  per entry, returns when all exhausted.
- Assets: `foundations.txt`, `meaning.txt`, `war_corpus.txt`, `python_corpus.txt`,
  `c_corpus.txt`, `corpus_list.json` all bundled and extractable.

### Tool — `android/build_apk.sh`

Syncs Python sources and corpus assets from repo root into the Android project,
then runs `./gradlew assembleDebug`. Optional `--install` flag runs `adb install -r`.

```bash
bash android/build_apk.sh           # build only
bash android/build_apk.sh --install # build + install on attached phone
```

### Acquisition run — 2026-05-29/30

All five corpora acquired on Moto G 5G 2024, unlimited LTE, unattended:

| Corpus | Size | Time |
|---|---|---|
| monad_foundations.bin | 676 KB | ~5 min |
| monad_meaning.bin | 138 KB | ~3 min |
| monad_war.bin | 84 KB | < 1 min |
| monad_python.bin | 5.4 MB | ~90 min |
| monad_c.bin | 1.4 MB | ~90 min |

---

## v2.0 — 2026-05-19

- Initial sedenion corpus seeder APK
- Chaquopy Python runtime (3.12)
- Eight corpus types defined in corpus_list.json
- Prime Directive I, II, III seeding
