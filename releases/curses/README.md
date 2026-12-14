# PTorrent — terminal face (curses), 0.5.0 (testing)

**License:** LGPL-3.0-or-later. A keyboard-only `curses` client of the **ptorrentd** daemon: it holds no engine, talks to the daemon's JSON-RPC and event stream, and the
daemon (and your seeds) keep running when you quit. Python standard library only (`curses`, `urllib`, `threading`); the daemon it talks to needs the repository's `.venv`
(`pip install -r requirements.txt`). **All on-screen text is Unicode** so equations read on a single line (`√(pmra² + pmdec²) / max(parallax, 0.001)`, `d⋆ ≤ J < 1`);
editable values stay ASCII where the core's parser needs it. The mouse is never enabled, so your terminal's own text selection keeps working and nothing is click-only.

```sh
cd releases/curses
../../.venv/bin/python -m ptorrent_gui                  # find the daemon, or offer to start one
../../.venv/bin/python -m ptorrent_gui --start-daemon private   # no question asked: start a private daemon if none answers
../../.venv/bin/python -m ptorrent_gui --daemon http://127.0.0.1:8801 --token-file ~/.config/ptorrent/ptorrentd.token
../../.venv/bin/python -m ptorrent_gui --classic [--engine DIR] [--wizard]   # the earlier in-process shell, kept as it was
```

If no daemon answers, the terminal says why and asks (before the screen is taken over): start the installed systemd user unit, install it as a user service and start it,
or start a private detached daemon. `--start-daemon no|ask|service|seat|private` pre-answers it. On quit it asks, and for a private daemon it also asks whether to stop it.

## The windows (the web page is the map)

The twelve windows are the web page's sidebar, in its order; `g` lists them, `1`–`9` pick the first nine, `o` opens Settings. Each one shows what the web page shows, from the same
daemon calls.

| Window | What it is | Keys beyond the common ones |
|---|---|---|
| **Jobs** | every job, with the sidebar's filters, type and TLP filters; Enter opens a live job card | `s` start (asks about files already on disk and where to save) · `p` pause/resume · `a` abort · `S` seed/unseed · `x` remove from the queue · `t` tag several · `f` `y` `l` filters · `c` create |
| **Seeding** | the artifacts this device holds; HELD (responsible disclosure) seeds | `s` seed (off / anon / identified) · `u` unseed · `R` release a held seed (CVE assigned / rejected / check cve.org) |
| **Create / edit** | the `.ptorrent` library folder | `c` new (the four-tab wizard) · `e` edit in your own editor (the daemon validates; the previous version is kept) · `a` add as a job |
| **Phonebook** | where datasets live | `s` search · `a` `d` has API / dump · `v` `V` verify · `u` `D` vote (a down vote needs a reason) |
| **Custody chain** | every transaction, newest at the bottom, with the chain's validity | `x` export (native, case, stix, aff4) |
| **Access requests** | incoming / outgoing, with the jurisdiction decision | `i` in/out · on a request: `a` acknowledge · `G` grant · `D` deny · `c` ask · `m` answer |
| **Friends** | friends, presence, chat (sealed end to end) | `A` add · `a` approve · `d` decline · `x` remove · `R` resend · `s` share · `c` contact · `M` my address · `P` presence; Enter opens the chat (`m` writes) |
| **Users & identity** | ORCID sign-in state, the engine's identity, devices | Enter on a field edits it; the ORCID sign-in prints the address to open in a browser |
| **Profile** | your profile and what is shared | Enter edits a field (long text opens your `$EDITOR`) |
| **Settings** | console settings (this terminal) and the daemon's (folders, ORCID client, auto-seed, where this machine is, raw config) | Enter edits |
| **Log** | the daemon's events (`seq`, time, kind, job, payload); follows the tail | Enter opens one event |
| **Help** | getting started, the words, privacy, when something fails | |

### Moving around (after lynx)

`Down`/`Up` move between items · `Right`/`Enter` open · `Left` goes back to the same item and place · `Space`, `+`, `^F` / `b`, `-`, `^B` page · `)` `(` half page · `^A`/`^E`, `Home`/`End` first/last ·
`/` find, `n`/`N` next/previous · `g` go to a window · `Backspace` history · `?` help · `k` key map of this window · `=` info · `F1` menu · `q` quit (asks; the daemon keeps running) · `Q` quit at once.
The footer shows this window's commands and the global ones; the key map and help are generated from the same list, so no key is documented in two places.

Every call to the daemon runs on a worker thread, so a slow or failing daemon never freezes the keys: the answer, or the reason it failed, appears in the status row (the second
line from the bottom) and nothing is hidden. On quit every thread the face started is stopped and joined before the terminal is given back.

## Package layout

```
ptorrent_gui/
├── __main__.py     python3 -m ptorrent_gui  (--classic keeps the earlier shell)
├── run.py          the entry: boot.ensure → Store → App, graceful shutdown
├── boot.py         find the daemon, or offer to start one (service / seat / private)
├── daemon.py       stdlib client (JSON-RPC, REST), SSE event stream, Store (worker-thread actions, versioned)
├── nav.py          the cursor-on-item model (ListNav, History, footer)
├── ui.py           keys, Screen / ListScreen / TextScreen / LoadedList, App (stack, footer, key map, prompts, modals)
├── forms.py        FormScreen: fields you edit with Enter
├── registry.py     the twelve windows, in the web page's order
├── windows.py      Jobs (+ job card), Log
├── win_library.py  Seeding, Create / edit, Phonebook, Custody chain
├── win_people.py   Access requests, Friends (+ chat), Users & identity, Profile
├── win_system.py   Settings, Help
├── shell.py …      the earlier in-process shell (--classic), its menu, alarms and console preferences
├── common/         geometry · theme (five themes + mono) · mathtext · dialog
└── wizard/         the four-tab .ptorrent wizard
```

## Test

```sh
.venv/bin/python -m pytest releases/curses -q        # 92 tests, run from the repository root
```

`tests/` drives the real `App` with a fake screen against a REAL ptorrentd in a temporary engine directory (never `~/.ptorrent`): every window opens, loads, draws and its actions reach the
daemon; the viewport acceptance test sweeps a 200-row list; the boot logic is tested against stubbed `systemctl`/spawn; the event stream and the Store are stopped and joined.

## Known findings (kept as data points, with their tests)

- **Phonebook search** (core, `ptorrent_core/phonebook.py`): the query used to go raw into SQLite FTS5 `MATCH`, so `x-ray`, `bullet-cluster`, the catalogue id `1E0657-558`, `a:b` and `*` raised
  `OperationalError` (a hyphen and a colon are FTS5 operators). **Fixed 2026-12-13**: valid FTS5 syntax still works (`"a phrase"`, `a OR b`, `prefix*`, `name:x`); when SQLite rejects the text,
  it is searched as plain quoted terms (`core/python/tests/test_phonebook_search.py`, `test_phonebook_query_with_fts_operator_characters_is_text`).
- **Artifact `seeders`** is a list on a real daemon and `0` in an empty one: the column shows how many (`test_seeders_list_is_shown_as_a_count`).
- The older `test_settings.py` / `test_wizard.py` replaced functions on the shared `theme` module and never restored them, blanking every later screen; they now undo their patches.
- Not in 0.5.0: the ORCID sign-in cannot complete inside a terminal (ORCID redirects to a browser), Wikimedia and Google sign-in are set up in the web face, the wizard's ORCID check needs `--classic --engine`,
  and a terminal narrower than 40 columns or shorter than 8 rows shows only "terminal too small".

## The wizard — Create / edit ▸ `c` (and `--classic`: `File ▸ New`)

Rufus-style: every option on screen, laddered, split across four tabs. Legacy
BIOS layout — the field ladder on the left, an **Item Specific Help** panel on
the right that **grows past ~170 columns and collapses under 90** (or on `s`).
All geometry is a percentage of the terminal, so a maximised window and an 80×24
one lay out from the same numbers.

| Tab | Contents |
|-----|----------|
| **Dataset** | name · type · colour · description · tags · output bin · dataset home URL · seed-URL list · license · citation · `distribution.seed_listing` |
| **Crawler options** | the whole `crawl` block — resolution ladder (api-first), follow/scope, politeness (UA, robots policy, delays, concurrency), HTTP (timeout, byte cap, conditional GET, range resume). **Unlocks in-situ evaluation:** pick an algorithm — `j_expr`, a column ratio, a built-in `σ_face_*` tabular reduction, or an `img_*` image reduction (brightness / area / entropy / edge density / gradient energy) — set its params and `max_rows`. The sidebar shows the `d⋆`, `Ω_ZS` constants and the σ-face band table. This is how you evaluate 196 GB you never download: ≈5 000 records = one API rate-limit window. |
| **Cybersecurity** | self-identify what the data (or its output) is — the answers drive `classification`, `level`, `TLP`, and `security.labels` (CWE / CVSS / ATLAS). The **auth-provenance bindings** table ties each sensitive source (an S3 prefix, a host, a local dataset path) to how it is authenticated (`orcid-session` / `oauth` / `institutional` / `api-key`). Report-don't-block byte scan. The derived classification shows live in the sidebar; the core re-derives it authoritatively on `add()`. |
| **User information** | name · ORCID (+ verify) · email · affiliation · default UA · default delay · SMTP. **Save profile** persists to `~/.config/ptorrent/wizard_profile.json` and pre-fills every future launch. |

### Keys

`F1` menu · `n` new · `o` open · `q` quit — in the wizard: `Tab` / `1`–`4`
section · `↑↓` fields · `←→` change · `↵` edit · `Space` toggle · `s` sidebar ·
`t` tooltips · `F8` check · `F9` preview · `F10` build & save · `Esc` back.

### Tooltip mode

`t` toggles floating tooltips — a small popup anchored to the focused field with
its one-line hint, valid values / range, and any fault attached to that field.
Useful when the sidebar is collapsed on a narrow terminal. The preference is
saved with the User-Information profile.

### Faults are handled, never fatal

A malformed field, a contradictory choice, an unparseable `j_expr`, a
`.ptorrent` that will not validate — none of it crashes the wizard. Every fault
is collected and shown in a dialog:

- **`F8`** runs the check on demand.
- **`F10`** (build) runs it first; **errors block the write**, warnings do not —
  the dialog then offers *Fix selected* (jumps to the offending field),
  *Save anyway* (warnings only), or *Dismiss*.
- The footer shows a live `✖ n error(s) ▲ m` count; each offending field row
  carries a `✖` / `▲` marker; in tooltip mode the field's faults appear in its
  popup.

Checks include: empty name, no crawl source, seed URL without a scheme,
evaluation with no J method, `j_expr` syntax errors, `j_expr` columns not in
`j_expr_cols`, malformed `fn_params`, Level-3 without an embargo date or contact
ORCID, bad CWE / CVSS / ORCID formatting, a TLP override that lowers the derived
marking, and unknown auth-provenance kinds — plus every warning the core's own
builder returns.

## Test

```sh
python3 -m unittest ptorrent_gui.wizard.test_wizard
```

Geometry math, the answers → `.ptorrent` mapping (through the core's
authoritative builder), the Unicode helper, and a headless render pass across
tab and window sizes. The interactive UI needs a real terminal.

## Settings ▸ Preferences

`Settings ▸ Preferences` in the menu bar (or `p` at the shell) opens every
user-adjustable console setting — text boxes, on/off toggles, `‹cycle›` choices.
Persisted to `~/.config/ptorrent/gui.json`; `F10` saves, `Esc` backs out (asking
first if there are unsaved changes).

| Group | Settings |
|-------|----------|
| **Notifications** | master enable · channel (`bell` / `desktop` / `both` / `off`) · per-event toggles: job complete, job error, embargo lifted, access request received, grant received, vote received, phonebook entry stale/dead |
| **Section alarms** | the rule list (below) |
| **Display** | theme (`bios-blue` / `mono`) · sidebar (`auto` / `always` / `never`) · tooltips on by default · confirm on quit · Unicode glyphs (`auto` / `on` / `off`) |
| **Defaults for new .ptorrent** | politeness delay · User-Agent — pre-fill the wizard's Crawler tab |
| **Paths** | output directory · engine root · poll interval |
| | **Reset all to defaults** |

### Section alarms (heartbeats)

User-defined periodic / conditional alerts, evaluated against the live
`snapshot()` while the shell is attached to an engine (`--engine`). The shipped
rule **still-alive ping** dings once every 3 hours for as long as any job is
`RUNNING` — a 12-day download keeps telling you it is still going. `↵` on
*Alarm rules* opens the editor: `a` add · `d` delete · `↵` edit a rule.

Per-rule fields:

| field | meaning |
|-------|---------|
| `name` · `enabled` | label · on/off |
| `when` | `periodic_while_running` (ding every *interval* while any/each job runs) · `job_running_longer_than` (fire once past *threshold*, then every *interval* if `repeat`) · `job_idle_for` (progress not advancing for *threshold*) · `error_count_over` (job error items > *count*) · `all_done` (fire once when every job is DONE) |
| `every` (n, unit) | the interval — `minutes` / `hours` / `days` |
| `threshold` (n, unit) | the age / idle bound for the `longer_than` and `idle_for` conditions |
| `count` | the bound for `error_count_over` |
| `scope` | `any_job` (one ding for the fleet) or `each_job` |
| `action` | `bell` (terminal `\a`) · `desktop` (`notify-send` / `kdialog`) · `status` (status-line only) |
| `repeat` | keep firing on the interval, or once |

Alarm `action` and the notification `channel` compose: a `bell` action with
`channel: both` rings *and* pops a desktop notification.

---

# Screens and keys (moved here from the top-level README, 2026-11-30)

The top-level README is now a software manual and only summarises the console. The full screen mock-ups and key tables are below, unchanged.

## Curses GUI

The first face. Native `curses` (ncurses / PDCurses / the platform's own),
stdlib + the core, no other dependencies. Legacy‑BIOS layout — a field ladder on
the left, an *Item Specific Help* panel on the right that grows past ~170 columns
and collapses under 90. All geometry is a percentage of the terminal, so a
maximised window and an 80×24 one lay out from the same numbers. Every on‑screen
string is Unicode so maths reads on one line (`√(pmra² + pmdec²) / max(parallax,
0.001)`, `d⋆ ≤ J < 1`, `Σ|∇I| / Σ I`).

```sh
python3 -m ptorrent_gui [--engine DIR] [--out DIR] [--wizard]
```

Full skin docs: **[`releases/curses/README.md`](releases/curses/README.md)**.

### The shell

```
┌ File ─┬ Settings ─┬ Help ───────────────────────────────────────────────────┐
│                                                                             │
│  ┌ PTorrent ───────────────────────────────────────────────────────────┐    │
│  │                                                                     │    │
│  │   No job open.                                                      │    │
│  │                                                                     │    │
│  │   File ▸ New   —  build a .ptorrent through the four-tab wizard      │    │
│  │   File ▸ Open  —  preview an existing .ptorrent                      │    │
│  │                                                                     │    │
│  │   engine: attached  (~/.ptorrent)                                   │    │
│  │                                                                     │    │
│  └─────────────────────────────────────────────────────────────────────┘    │
│                                                                             │
│ F1 menu   n new   o open   p preferences   q quit                           │
└─────────────────────────────────────────────────────────────────────────────┘
```

`F1` opens the menu bar; `n` / `o` / `p` are direct hot‑keys. When launched with
`--engine`, the shell polls `snapshot()` / `events()` on the configured interval
and evaluates the section alarms (below).

### File ▸ New — the .ptorrent wizard

Rufus‑style: every option on screen, laddered, split across four tabs —
**Dataset · Crawler options · Cybersecurity · User information**.

```
┌ PTorrent — new .ptorrent ─────────────────────────────────────────────────────┐
│  1 Dataset   2 Crawler options   3 Cybersecurity   4 User information         │
├──────────────────────────────────────────┬───────────────────────────────────┤
│ Crawler options                          │ Item Specific Help                │
│  Resolution ladder ...:  ▸[×]declared_api │ Order tried per seed. Space        │
│                          [×]known_api     │ toggles a rung; the enabled set   │
│                          [ ]sitemap …     │ is tried left → right. 'api first' │
│  Follow links .........: ‹ none ›         │ = keep declared_api / known_api    │
│  Max pages ............: 500              │ on top.                           │
│  User-Agent ...........: Mozilla/5.0 (com…│                                   │
│  ── In-situ evaluation ──                 │ This reduction:                   │
│  Enable in-situ evaluat: [×] yes          │  Σ|∇I| / Σ I — total local        │
│  Algorithm / code block: ‹ img_entropy_r… │  contrast normalised by brightness│
│  fn params ...........: bins=64           │                                   │
│  Max records .........: 5000              │ d⋆ = 0.246   Ω_ZS = 0.56714…      │
│  Methodology .........: texture density   │ σ-face bands (J):                 │
│                                           │   d⋆ ≤ J < 1        ½  causality  │
│                                           │   1 ≤ J < 1/d⋆      1  Yang–Mills │
│                                           │   J ≥ 1/d⋆ + Ω_ZS   ∞  force ext. │
├──────────────────────────────────────────┴───────────────────────────────────┤
│ F8 check   F9 preview   F10 build   Tab section   t tooltips   ▲ 1 warning F8 │
└─────────────────────────────────────────────────────────────────────────────┘
```

The **Cybersecurity** tab self‑identifies what the data is; the answers derive
`classification` / `level` / `TLP` / `security.labels` live (shown in the
sidebar), re‑derived authoritatively by the core on `add()`. It also carries the
**auth‑provenance** table that ties each sensitive source to how it is
authenticated:

```
│ This data / its output …: ▸[×]crypto_exploitable  [ ]exploit_code  [ ]…       │
│ Attacker could build a w: [×] yes                                            │
│ Derived classification                                                      │  ← sidebar:
│ TLP marking (override) .: ‹  ›                                               │  dual-use · level 3 ·
│ Embargo until (YYYY-MM-D: 2027-06-03                                         │  TLP:AMBER+STRICT ·
│ Contact ORCID .........: 0000-0002-1825-0097                                 │  crypto-attack-vector
│ ── Auth provenance bindings ──                                               │
│ Source → provenance ...: [2 row(s)]  (↵ to edit)                            │
│      s3://stpubdata/         institutional   MAST                            │
│      /media/…/Datasets/      orcid-session                                   │
```

### Faults — handled, never fatal

A malformed field, a contradictory choice, an unparseable `j_expr`, a
`.ptorrent` that will not validate — none of it crashes the wizard. `F8` checks
on demand; `F10` checks first and **errors block the write, warnings do not**:

```
┌ ✖ .ptorrent faults — cannot build ──────────────────────────────────────────┐
│ ✖ [Dataset]        name           job name is empty                         │
│ ✖ [Cybersecurity]  embargo_until  Level-3 dual-use requires an embargo date  │
│ ▲ [Crawler]        j_expr_cols    j_expr uses columns not in j_expr_cols: c  │
│ ▲ [Dataset]        seeds          seed 0 URL has no http(s):// scheme        │
│                                                                             │
│ → YYYY-MM-DD                                                                 │
│ ↑↓ select fault    errors block the build — fix them                        │
│            [ Fix selected ]   [ Dismiss ]                                    │
└─────────────────────────────────────────────────────────────────────────────┘
```

*Fix selected* jumps straight to the offending tab and field. Each bad row also
carries a `✖` / `▲` marker; in **tooltip mode** (`t`) the field's faults appear
in a popup anchored to it:

```
  j_expr .............: a / c   ⟶  a / c                                       │
                       ┌──────────────────────────────────────────┐            │
                       │ safe arithmetic over column names        │            │
                       │ functions: sqrt abs log log10 exp max min│            │
                       │ ▲ j_expr uses columns not in j_expr_cols │            │
                       └──────────────────────────────────────────┘            │
```

### Settings ▸ Preferences

`Settings ▸ Preferences` (or `p`) opens every user‑adjustable console setting.
Text boxes, on/off toggles, and `‹cycle›` choices (radio‑equivalent) as
appropriate. Persisted to `~/.config/ptorrent/gui.json`.

```
┌ PTorrent — Settings ─────────────────────────────────────────────────────────┐
├──────────────────────────────────────────┬───────────────────────────────────┤
│ Preferences                              │ Item Specific Help                │
│  ── Notifications ──                     │ bell: terminal \a.  desktop:      │
│  Enable notifications .: [×] yes          │ notify-send / kdialog popup.      │
│  Channel .............: ‹ bell ›          │ both: ring and pop. off: neither  │
│  · on job complete ...: [×] yes           │ (status line only).               │
│  · on job error .....: [×] yes            │                                   │
│  · on embargo lifted .: [×] yes           │                                   │
│  · on access request .: [×] yes           │                                   │
│  · on grant received .: [×] yes           │                                   │
│  · on vote received ..: [ ] no            │                                   │
│  · on phonebook stale : [ ] no            │                                   │
│  ── Section alarms (heartbeats) ──        │                                   │
│  Alarm rules .........: [1 rule(s)] (↵)   │                                   │
│  ── Display ──                            │                                   │
│  Theme ...............: ‹ bios-blue ›     │                                   │
│  Help sidebar ........: ‹ auto ›          │                                   │
│  Tooltips on by defaul: [ ] no            │                                   │
│  Confirm on quit .....: [×] yes           │                                   │
│  Unicode glyphs ......: ‹ auto ›          │                                   │
│  ── Defaults for new .ptorrent ──         │                                   │
│  Politeness delay (s) : 1.0               │                                   │
│  User-Agent ..........: Mozilla/5.0 (com… │                                   │
│  ── Paths ──                              │                                   │
│  Output directory ....: .                 │                                   │
│  Engine root .........: ~/.ptorrent       │                                   │
│  Poll interval (s) ...: 1.0               │                                   │
│  [ Reset all to defaults ]                │                                   │
├──────────────────────────────────────────┴───────────────────────────────────┤
│ ↑↓ move   ←→/↵ change   F10 save   Esc back                                  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Section alarms (heartbeats)

User‑defined periodic / conditional alerts, evaluated against the live
`snapshot()` while the shell is attached to an engine. The shipped rule
**still‑alive ping** dings once every 3 hours for as long as any job is
`RUNNING` — so a 12‑day download keeps reminding you it is still going. `↵` on
*Alarm rules* opens the rule editor:

```
┌ Section alarms   a add · d delete · ↵ edit · Esc back ──────────────────────┐
│ name                on   when                     every     action         │
│ still-alive ping     yes  periodic_while_running   3h        bell           │
│ 12-day crawl watch   yes  job_running_longer_than  6h        desktop        │
│ error storm          yes  error_count_over         30m       desktop        │
└────────────────────────────────────────────────────────────────────────────┘

┌ alarm: still-alive ping   ↵ edit · Esc done ───────────────────────────────┐
│ name            : still-alive ping                                         │
│ enabled         : [×] yes                                                  │
│ when            : ‹ periodic_while_running ›                               │
│ every n         : 3                                                        │
│ every unit      : ‹ hours ›                                                │
│ threshold n     : 1                                                        │
│ threshold unit  : ‹ hours ›                                                │
│ error count     : 5                                                        │
│ scope           : ‹ any_job ›     (any_job | each_job)                     │
│ action          : ‹ bell ›        (bell | desktop | status)                │
│ repeat          : [×] yes                                                  │
│ when → ding every <interval> for as long as any/each job is RUNNING        │
└────────────────────────────────────────────────────────────────────────────┘
```

`when` conditions: `periodic_while_running` · `job_running_longer_than` ·
`job_idle_for` (progress not advancing) · `error_count_over` · `all_done`.
`action` is `bell` (terminal `\a`), `desktop` (`notify-send` / `kdialog`), or
`status` (status‑line only). `scope` fires for `any_job` or `each_job`.

### Keys

`F1` menu · `n` new · `o` open · `p` preferences · `q` quit. In the wizard:
`Tab` / `1`–`4` section · `↑↓` fields · `←→` change · `↵` edit · `Space` toggle ·
`s` sidebar · `t` tooltips · `F8` check · `F9` preview · `F10` build & save ·
`Esc` back.

---

