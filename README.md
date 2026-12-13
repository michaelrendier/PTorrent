# PTorrent

**User and administrator manual** · version 1.2 of the `.ptorrent` format · licence LGPL-3.0-or-later

PTorrent finds, fetches, evaluates and shares research datasets directly between researchers, with no tracker and no central
server. This manual tells you how to install it, run it, use it and configure it, and where each part of the source lives.

> *Anyone who has ever had to both aggregate and then evaluate complex datasets...*
> *This is my present to knowledge acquisition for You All.*

*Code compiled and built by [Claude Code](https://claude.ai/code).* Inspired by BitTorrent (Cohen, 2003).

> **Status: testing.** PTorrent has four faces (the browser, the terminal, a Linux desktop app and an Android app). All four are at
> **version 0.5**, on purpose: the number says they are still in their testing phase, not that anything is finished. The daemon
> they all talk to, `ptorrentd`, is Python today; a **C daemon** will get a branch of its own later and serve the same API.

## Security: attack vectors are being engineered against

Seeds move between researchers' machines, so PTorrent is designed against privilege escalation, remote-access trojans,
key and credential theft (including full-disk-encryption keys from a running machine), passive-content attacks that need
no file to be run, supply-chain poisoning and tampering. Evaluation code is never executed on another researcher's
machine; the chain of custody is required; every seed is scanned on arrival and opened in a sandbox. **Some of this is
built and some is not yet**; [SECURITY.md](SECURITY.md) says exactly which. **Until the scanning and sandbox are in place,
do not open seeds from people you do not trust.**

**Report a vulnerability or an attack vector you found in your own work: [https://github.com/michaelrendier/PTorrent/security/advisories/new](https://github.com/michaelrendier/PTorrent/security/advisories/new).** Please do not
open a public issue for a vulnerability.

---

## Contents

1. [Introduction](#1-introduction)
2. [Prerequisites](#2-prerequisites)
3. [Installing](#3-installing)
4. [Running PTorrent](#4-running-ptorrent)
5. [Concepts](#5-concepts)
6. [The `.ptorrent` file](#6-the-ptorrent-file)
7. [Using the web interface](#7-using-the-web-interface)
8. [Using the console interface](#8-using-the-console-interface)
9. [Privacy, encryption, introductions and friends](#9-privacy-encryption-and-introductions)
10. [Security classification and disclosure](#10-security-classification-and-disclosure)
11. [Configuration reference](#11-configuration-reference)
12. [Command-line reference](#12-command-line-reference)
13. [Using the core as a library](#13-using-the-core-as-a-library)
14. [Troubleshooting](#14-troubleshooting)
15. [Source layout and branches](#15-source-layout-and-branches)
16. [Testing](#16-testing)
17. [Contributing, licence, references](#17-contributing-licence-references)

---

## ContextPlease — the context library for this repository

**ContextPlease** (https://github.com/michaelrendier/ContextPlease, a sibling repository: `../ContextPlease` in
ThePlace) is the *Manual Transmission Context Continuity* library: the versioned record that lets a new human
or AI agent pick up this project without rediscovering it. Nothing in it is loaded automatically; whoever works
here chooses which file to read and when. Its `README.md` is the entry point and the rule set (no fitted parameters;
failures stay in the code and data; read before you edit).

| Where in ContextPlease | What it is for this repository |
|---|---|
| `claude/.clauderc_context_1` (`## PTorrent`) | the current state of this repository, one overwritten entry |
| `claude/.clauderc_context_2` | an append-only dated log of what happened and why |
| `claude/hist_prime/PTorrent/` | every context primer written about this repository |
| `claude/hist_wiki/PTorrent/`, `claude/hist_todo/PTorrent/` | point-in-time **copies** of this repository's wiki and TODO |
| `claude/references/INDEX.md` | the ledger of every third-party work downloaded, with title-page verification |
| `claude/skills/` | the project's skills (for example `cs-paper-code-conventions`) |

**Authority.** This repository's own files, dated, outrank the ContextPlease copies of them (the `hist_*` directories are
snapshots and can lag). The current statement of the author outranks both. Where the two disagree, the disagreement is a bug
to be recorded, not resolved by guessing.

---

## 1. Introduction

### 1.1 What PTorrent does

A `.ptorrent` file is a declarative job written in plain JSON. There are four verbs:

| Verb | `.ptorrent` type | What happens |
|------|------------------|--------------|
| **find** | `phonebook` | records *where a dataset lives*: canonical URL, API, bulk-dump location, licence, verification date. Every `add()` of any job also checks its dataset into the phonebook. |
| **fetch** | `corpus` / `dataset` | an API-first, robots-compliant crawl (`declared_api → known_api → sitemap → feed → html`) writes artifacts locally. |
| **evaluate in situ** | `evaluation` | a researcher-defined J-ratio reduction runs against each record as it streams past; the bytes are fetched, reduced and discarded. The output is a `.peval`. |
| **seed** | any | a device that holds an artifact can announce and serve it peer to peer. |

Every action is a transaction on a hash-linked **chain of custody**: ORCID-attributed, append-only, exportable to CASE/UCO,
STIX 2.1 and AFF4.

### 1.2 Interfaces (faces)

The core has no user interface. Each interface is a *face* and lives in its own directory and its own branch. **Every face is a client of the daemon `ptorrentd`**
(one engine per machine, JSON-RPC and server-sent events on `127.0.0.1`, a token in `X-PTorrent-Token`), so the same jobs, seeds, friends and chain show in all of them,
and a face can be closed without stopping a download or a seed.

| Face | Where | Branch | Version | What it is |
|------|-------|--------|---------|------------|
| **Web** (browser) | `releases/web/` | `web-api` | 0.5 (testing) | the most complete face and the map for the others: every window below exists here first |
| **Terminal** (curses) | `releases/curses/` | `linux-curses` | 0.5 (testing) | keyboard only, no mouse; for a terminal left open, over SSH, on a console. Navigation after lynx: the arrow keys move between items, Right/Enter opens, Left goes back |
| **Linux desktop** (PyQt6) | `releases/linux-pyqt6/` | `linux-pyqt6` (tag `linux-pyqt6-v0.5.0`) | 0.5.0 (testing) | native widgets, cards with a Back stack, a tray icon that keeps the daemon alive, an installer; runs standalone or inside PtolemyDesktop's PGui |
| **Android** | `android/PTorrentApp/` | `ptorrent-android` (tag `android-v0.5.0`) | 0.5.0 (testing) | Material cards with a Back stack; a phone enrols by QR and keeps its own credential; no Python inside. The old `android/PtolemySeeder` (Chaquopy) is superseded |
| macOS, Windows | planned | one branch each | | Qt (C++ over the same API); **no .NET, ever** |
| **C daemon** | planned | its own branch, later | | a C implementation of `ptorrentd`, checked against the Python daemon (the reference) on the same inputs; faces will not change |
| iOS | planned | | | |

The windows every face aims at (the web page's map): **Jobs, Seeding, Phonebook, Custody, Requests, Friends** (with chat), **Users** (ORCID, identity, devices, 2FA),
**Profile, Create / edit** (the `.ptorrent` editor with its Sanitize step), **Settings, Log, Help**, and a first-run **setup wizard**. A detail (one job, one chat, one
request) opens as a card on top of its window and Back returns to it.

### 1.3 Architecture

```
                       ┌──────────────── core/c/libptorrent ─────────────────┐
   the inner core:     │  .ptorrent parse + validate   j_expr compile+eval   │
   ABI-stable, no I/O  │  σ-face classify + tally      dependency-free JSON  │
                       │  [TAG] URL list: cursor / dedup                     │
                       └───────────────────────┬────────────────────────────┘
                                               │  (ctypes, or the pure-Python
                                               │   fallbacks in core/python)
                       ┌───────────────────────┴────────────────────────────┐
   the runtime core:   │              core/python/ptorrent_core             │
   the I/O + orchestr. │  robots-compliant api-first crawler + scheduler    │
                       │  network gate · BinaryArtifactStore · .peval       │
                       │  phonebook (sqlite) · ORCID identity + access gate │
                       │  thumbs voting · hash-linked custody chain         │
                       │  ─────────────── Engine surface ────────────────   │
                       │  snapshot() · events(since_seq) · command verbs    │
                       │            ≡  schema/v1.json (co-equal)            │
                       └───────────────────────┬────────────────────────────┘
                                               │  inside ptorrentd (Python today, C later)
                                       ┌───────┴────────┐
                                       │   ptorrentd    │  JSON-RPC + SSE on 127.0.0.1, one token per device
                                       └───────┬────────┘
                    ┌──────────┬───────────┬───┴──────┬───────────┬──────────┐
                 terminal    Linux       Android   browser    macOS / Windows (Qt)
                 (curses)   (PyQt6)
```

Nothing below `Engine` knows a face exists, and no face holds an engine of its own: two engines on one engine directory must never run at once, so every face talks to the one daemon. The C core obeys the hardest target (iOS): C ABI only, opaque handles, no
struct-by-value across the boundary, no callbacks into the caller (progress is polled), the core never owns the process, no
ambient paths.

---

## 2. Prerequisites

| Needed for | Requirement |
|------------|-------------|
| everything | Linux, macOS or Windows with Python **3.11 or newer** (tested on 3.12.3, Linux) |
| web face | a current Firefox or Chrome |
| terminal face | a terminal (any, down to the Linux console), Python's standard `curses`; nothing else |
| Linux desktop face | `PyQt6` (in `requirements.txt`; GPL v3) |
| Android face | the Android SDK (platform 35, build-tools 35), JDK 17+; to run the tests an emulator (`bash android/scripts/run_android_tests.sh`) |
| the daemon `ptorrentd` | Python packages `cherrypy`, `cryptography`, `segno`, `pycountry`, `pillow`, `zxing-cpp` (all listed in `requirements.txt`) |
| the C core (optional) | a C99 compiler and `make` (`sudo apt install build-essential`) |
| sending introduction emails (optional) | `php-cli` and a system `sendmail` (Postfix: `sudo apt install php-cli postfix`); PHP's `mail()` hands each message to it (§9.3) |
| ORCID sign-in (optional) | a free ORCID Public API client from orcid.org ▸ Developer tools |

Use the repository's own virtual environment. Do not use the system Python.

---

## 3. Installing

```sh
git clone https://github.com/michaelrendier/PTorrent.git
cd PTorrent
git checkout main                          # the core, the web face and the Linux desktop face; the other faces are on their own branches (§1.2)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e core/python       # the core (ptorrent_core), editable
```

To build the optional C core:

```sh
cd core/c && make                          # static + shared library + tests; needs only a C99 compiler
```

PTorrent keeps all of its per-user state in one directory, the **engine directory** (default `~/.ptorrent`). It holds your
settings, profile, keys, database and the custody chain, so PTorrent never creates it without permission: the daemon refuses to
start if it is missing until you add `--create-dir` (§12.1).

---

## 4. Running PTorrent

### 4.1 Web interface

```sh
cd releases/web
../../.venv/bin/python -m ptorrentd --engine ~/.ptorrent --create-dir --port 8801
```

The daemon prints an address. Open it with the session token it printed after `#token=`:

```
ptorrentd: http://127.0.0.1:8801/  (open it with #token=<the token it printed>)
```

The token is different on every start (or is kept with `--keep-token`). The page moves it out of the address bar into the
browser tab. The daemon listens on `127.0.0.1` only; nothing is reachable from another computer unless you turn that on in the
setup wizard (§7.9).

On a first run the page offers the **Setup wizard**: *this is my first PTorrent machine*, or *I already have a primary machine*.
You can skip it and bring it back from File ▸ Setup wizard.

### 4.2 Console interface

```sh
cd releases/curses
../../.venv/bin/python -m ptorrent_gui          # finds ptorrentd (or offers to start it); --classic keeps the earlier in-process shell
```

### 4.2a Linux desktop face (PyQt6) and Android

```sh
python releases/linux-pyqt6/install.py     # no root: makes ~/.ptorrent and ~/Downloads/PTorrent, seats ptorrentd as a systemd user unit,
                                           # writes the menu entry and the login entry that opens the tray icon
.venv/bin/python -m ptorrent_qt            # the window (cd releases/linux-pyqt6 first); closing it leaves the daemon and your seeds running
```

Only the tray icon's **Exit** stops the daemon. Details: `releases/linux-pyqt6/BRANCH.md`.

Android: build with `cd android/PTorrentApp && ./gradlew assembleDebug` (or take the APK from the GitHub pre-release `android-v0.5.0`) and install it. On first
start scan the QR code that a trusted device shows (**Users ▸ New device QR**; set the address devices use first) or type the daemon's address and token. A phone
reaches your computer over Tailscale, so turn on *Also listen on the Tailscale address* in Friends or the setup wizard. Details: `android/BRANCH.md`.

### 4.3 Running the daemon as a service

`releases/web/deploy/` holds the unit files used on the development machine:

| File | Purpose |
|------|---------|
| `ptorrentd.service` | a systemd **user** unit that keeps `ptorrentd` running (token in `~/.config/ptorrent/ptorrentd.token`, mode 600; `Environment=PTOL_MAIL_FROM=…` makes introduction emails sendable) |
| `ptorrent.conf` | Apache (loopback only) proxying `http://localhost/PTorrent/` to the daemon; Server-Sent Events unbuffered |
| `python-sites.conf`, `pyhello_app.wsgi` | the general `mod_wsgi` pattern for other Python sites |

The shipped unit is the development machine's: engine directory `~/.ptorrent`, downloads in `~/Downloads/PTorrent`, token kept across restarts, and a `--public-url` of
`https://127.0.0.1/PTorrent/` (the Apache proxy). On another machine change the repository paths and `PTOL_MAIL_FROM`, create the engine directory first (run §4.1 once), and
drop `--public-url` if there is no Apache.

---

## 5. Concepts

| Term | Meaning |
|------|---------|
| **`.ptorrent`** | a small JSON file describing one job (§6) |
| **Job** | one `.ptorrent` being worked on. Statuses: `QUEUED`, `PREFLIGHT` (checking it is allowed), `RUNNING`, `PAUSED`, `DONE`, `ERROR`, `BLOCKED` (a rule stopped it; the reason is shown) |
| **Seed** | the file(s) a job names, held in your seeds folder, which you may offer to others. A *crawl seed* is a different thing: a start URL |
| **Artifact** | a stored file with a hash, recorded on the custody chain before anything downstream uses it |
| **ORCID** | a researcher's permanent ID. *Verified* means the owner proved it by signing in at orcid.org |
| **Custody chain** | the numbered, linked record of every action. If an old entry is altered the chain reports `INVALID` |
| **TLP** | Traffic Light Protocol: `CLEAR` anyone · `GREEN` verified researchers · `AMBER` only with a grant from the owner · `AMBER+STRICT` a grant per request, not transferable · `RED` named people only, encrypted at rest |
| **Grant** | the owner's recorded *yes* to an access request |
| **Phonebook** | the directory of where datasets live |
| **σ-face** | the band a J-ratio falls in (§6.2) |

---

## 6. The `.ptorrent` file

### 6.1 Example

A UTF-8 JSON object. A minimal corpus job:

```json
{
  "ptorrent_version": "1.2",
  "type": "corpus",
  "name": "Wave mechanics",
  "bin": "monad_waves.bin",
  "primary_tags": ["PHYSICS"],
  "color": "cyan",
  "description": "Wave equation, resonance, standing waves.",
  "crawl": {
    "seeds": [ { "tag": "WAVES", "url": "https://en.wikipedia.org/wiki/Wave_equation" } ]
  }
}
```

Copy an existing file from `ptorrents/` and change the name and URLs rather than starting from nothing. Examples of finished
outputs are in `peval/`.

### 6.2 Field reference

The full reference (`crawl`, `distribution`, `security.labels`, `evaluation` reductions, the J-ratio priority order, the σ-face
table) is **[`spec/ptorrent-format-v1.2.md`](spec/ptorrent-format-v1.2.md)**. The custody transaction format is
[`spec/ptorrent-chain-v1.md`](spec/ptorrent-chain-v1.md); the external-code handoff is
[`spec/ptorrent-handoff-v1.md`](spec/ptorrent-handoff-v1.md).

---

## 7. Using the web interface

### 7.1 Window layout

Menu bar (File, Job, Tools, View, Help) · toolbar (New, Open, + Job | Start, Pause, Abort | Seed | Inspector) · sidebar · main area ·
status bar. The page never scrolls: each pane scrolls on its own. Every page has a collapsed one-line *what is this page?*
strip at the top.

### 7.2 Jobs

The sidebar's **Transfers** list filters the queue (All, Running, Queued, Paused, Done, Error / blocked). Select a row to see its
details underneath: Overview, Items, Evaluation, Custody, Security. **Right-click a row** for the actions below.

| Action | Key | Effect |
|--------|-----|--------|
| Start… | `s` | starts the job (asks where its seeds are saved if not yet set) |
| Pause / Resume | `Space` | |
| Stop (abort) | `Del` | |
| Encrypt seed… / Decrypt seed… | | §9.2 |
| Move Seed… | | also in the **Tools** menu: moves the job's seed files to another folder and points the job at it; on another drive each file is copied and its sha256 checked before the original is removed; nothing is overwritten; not while the job runs; progress is shown (`/api/seed_move`) |
| Set location… | | where this job's files are now; nothing is moved |
| Remove from queue… | | the job leaves the queue; no file on disk is touched |

Row colours: light red = downloading, light blue = finished, red = its files went missing.

### 7.3 Creating a `.ptorrent`

File ▸ **New** (`n`) opens a form. **Check** asks the core to build and preflight the file, so a green check means the engine will
accept it. Errors block the build; warnings do not. File ▸ **Open** (`o`) edits an existing file; the previous version is kept
when you save. File ▸ **Add .ptorrent as a job** queues a file without starting it. File ▸ **Add all .ptorrents from the
download folder** adopts a whole folder.

### 7.4 Seeding, Phonebook, Custody chain

| Page | Use |
|------|-----|
| Seeding | artifacts you hold; seed as *off*, *anonymous* or *identified*; unseed. A finished job that is being seeded shows the status **SEEDING** (back to DONE when unseeded). Seed by hand: right-click a DONE job ▸ **Seed** (▸ **Stop seeding**); or tick Settings ▸ **Auto-seed** and a job that finishes with an artifact starts SEEDING at once (default: manual). A refused seed (TLP:RED, held disclosure, identity not verified) leaves the job DONE and says why |
| Phonebook | search datasets; filter has-API / has-dump; verify an entry; vote |
| Custody chain | height, validity, every transaction; export as native, CASE, STIX or AFF4 |

### 7.5 People

**Access requests** lists incoming and outgoing requests with their thread, the requester's country and the decision. A grant
records your acknowledgement and is written to the chain. **Users & identity** sets and verifies your ORCID. **Friends** is the
researchers you know (§9.4).

### 7.6 Profile

Your profile is stored only on this computer (`~/.ptorrent/profile.settings`, picture beside it as `avatar.*`).

| Field | Notes |
|-------|-------|
| Name, discipline, institution, country, ORCID, social links, about | shared with peers if you tick *share* |
| Email(s) | **required** (at least one) |
| School / institute mailbox, phone number | optional |
| Introductions | §9.3 |

Emails, school mailboxes and phone numbers are **never public**. A researcher with a verified ORCID sees one only if you ticked
*share* beside it. Contact fields start unshared.

### 7.7 Settings

| Group | Contents |
|-------|----------|
| Display | theme: Red & Blue, Darker Blue, Darker Red, Light (saved in `ptorrent.settings`; *Reset to defaults*) |
| ORCID | your own ORCID API client id, secret (stored mode 600, never shown again) and redirect address |
| Folders | the `.ptorrent` folder and the seeds folder; each job can override its own |
| Jurisdiction | the country this machine is in; import and activate a rules pack (§10.3) |
| Engine config | the raw configuration (`config` / `config_set`) |

### 7.8 Event log and Help

The **Event log** lists everything the engine did, failures included. **Help & getting started** is a plain-language guide inside
the page (`releases/web/site/js/help.js`).

### 7.9 Setup wizard and devices

First machine or additional device; Tailscale status and ping; listening on the Tailscale address only when asked; folders;
profile name; two-factor authentication (TOTP with eight single-use recovery codes); add a device by QR code, which is read by
camera or from a picture. Each device gets its own credential, approved by a trusted device.

### 7.10 Keyboard

`↑ ↓ PgUp PgDn Home End` move · `s` start · `Space` pause/resume · `Del` abort · `n` new · `o` open · `i` inspector · `/` search ·
`F1` menu.

---

## 8. Using the console interface

The terminal face is a keyboard-only client of the `ptorrentd` daemon (no engine in its process; the daemon and your seeds keep running when you quit). Start it with
`.venv/bin/python -m ptorrent_gui` from `releases/curses`: it finds the daemon, or asks before taking over the screen whether to start one. It has the twelve windows of the web page, in
its order (Jobs, Seeding, Create / edit, Phonebook, Custody chain, Access requests, Friends, Users & identity, Profile, Settings, Log, Help). The mouse is never used.

Keys, after lynx: `Down`/`Up` move between items · `Right`/`Enter` open · `Left` goes back to the same item and place · `g` go to a window (or `1`–`9`) · `/` find · `?` help ·
`k` the key map of this window · `F1` menu · `q` quit (the daemon keeps running). Every window's own commands are in the footer. The four-tab wizard (Create / edit ▸ `c`), the console
preferences and the section alarms are kept; the earlier in-process shell is `--classic`. The windows, keys and package layout are in
**[`releases/curses/README.md`](releases/curses/README.md)**.

---

## 9. Privacy, encryption and introductions

### 9.1 Where your data lives

Everything is under the engine directory and your seeds folder. The web page talks only to the daemon on `127.0.0.1` and makes no
other network call. Every outbound request the engine makes carries a Mozilla user agent, and a login or paywall page stops a
fetch.

### 9.2 Encrypting a seed

Right-click a job ▸ **Encrypt seed…** and choose a passphrase of at least 12 characters.

* Each present seed file becomes `<name>.ptenc` beside it (AES-256-GCM in 1 MiB chunks; a fresh random key per file, wrapped by a
  key derived from your passphrase with scrypt).
* A wrong passphrase, a truncated file, swapped chunks or a flipped byte are all detected; nothing partial is left behind.
* Your plain files are **kept** unless you tick *remove the plain files afterwards*, and then they are removed only after the
  encrypted copy has been decrypted back and matched the original's SHA-256.
* Existing files are never overwritten. Decrypt restores a file only if its plain name is free.
* The events `SEED_ENCRYPTED` and `SEED_DECRYPTED` record names and hashes, never the passphrase.
* **There is no passphrase recovery.**

A sealed job shows as *encrypted (locked)*, not *missing*. An encrypted seed cannot be evaluated until it is decrypted.
Implementation: `releases/web/ptorrentd/seedcrypt.py`; API `/api/seed_crypt`.

### 9.3 Introductions between researchers

When a researcher downloads a seed from another researcher, both can receive one email that introduces them to each other, to
encourage collaboration.

* Both people need a **verified ORCID**, **at least one email**, and **Introductions ticked** in their profile (it is on by
  default; untick it any time).
* Only each person's **first email** is used. School mailboxes and phones are not part of the introduction.
* One introduction per pair per seed; a person is never introduced to themselves.
* **Behind ORCID:** the outbox lists other researchers' addresses and sending speaks for you, so `/api/introductions_api` shows the outbox and sends only while *this* node's ORCID is verified (Users & identity); otherwise it answers `orcid_required` / 403. The sender's ORCID is recorded on each sent message.
* Messages are written to `~/.ptorrent/outbox/` first and kept after sending. They are sent by `releases/web/mail/send_outbox.php`, a
  command-line-only PHP script that calls PHP's `mail()`, which hands the message to the system `sendmail`. **Sending needs PHP,
  a `sendmail` program and `PTOL_MAIL_FROM`** (§11.3); until all three are present the message stays `queued`, and
  `/api/introductions_api` lists exactly what is missing. `sent` means sendmail accepted the message; a bounce returns to `PTOL_MAIL_FROM`.
* On the development machine Postfix is installed send-only (`inet_interfaces = loopback-only`, IPv4), so it does not accept mail from outside.
  Mail sent directly from a home connection is often rejected or marked as spam by the receiving server; to relay through a provider
  instead, set Postfix's `relayhost` (or install `msmtp-mta`) without changing anything in PTorrent.
* The trigger is a completed peer-to-peer download. Node-to-node serving is not built yet, so nothing queues an introduction
  today. Implementation: `releases/web/ptorrentd/introductions.py`.

---

### 9.4 Friends, presence, verified email and chat

**The app and your daemon.** The app is served from GitHub Pages (`https://michaelrendier.github.io/PTorrent/app/`) as well as by your own daemon.
The Pages copy has no daemon of its own: the first time it asks where *your* daemon is (`127.0.0.1:8801` on the same computer, its Tailscale
address, or a public `ip:port`) and for its session token. The address is remembered in the browser; the token only in that tab. A page on
https may call plain `http` only on the same machine; for another device give the daemon an https address (for example
`tailscale serve --bg --https=443 http://127.0.0.1:8801`). Install the daemon once per machine; a researcher needs nothing else.

**Presence** is the light under the profile button: green **ONLINE** (the window is focused and used), yellow **PASSIVE** (open but not in
use), red **OFFLINE** (the app is closed). It is automatic; a click cycles red, yellow, green, then back to automatic. Two settings
(Settings ▸ Presence, in minutes): *Passive after* (idle time, default 5) and *Offline after* (no heartbeat from the page, default 5).
Friends ask your daemon for it, so a colour you lock is what they see; an unreachable daemon shows as red.

**Verified email.** Profile ▸ *Verify…* mails a link with a random one-time token to that address (the PHP `mail()` path of §9.3). Opening it
makes the daemon record the address as verified, shown as a blue check. The link works once and stops after 24 hours; only its hash is stored;
the page that asked never sees it. When you are signed in with ORCID, *Check against my ORCID record* compares each verified address with the
public emails on your ORCID record: a second mark says it is also there. ORCID lists only emails their owner made public, so "not public" means
exactly that.

**Friends.** Add a researcher by **email** (the identifier), with an optional ORCID iD (a *claim*; *Search ORCID ↗* opens orcid.org's search in a
new tab) and the address of their daemon. They must approve. Each friend has a **Share** box, off by default: ticked, that friend can read your
emails, school mailboxes, phone numbers, links and bio; unticked, only your public profile. Declined and removed friendships stay on record.

**Chat** is text only, one window per friend, sent directly from your daemon to theirs with nothing in the middle. Each daemon has an Ed25519
signing key and an X25519 key (`profile/peer_keys.json`, mode 600). A request carries the public keys; the answer must repeat a secret request
id, and the keys are then pinned. Every later call is signed and checked for freshness and replay; messages are sealed with AES-256-GCM under a
key from the X25519 shared secret. Compare the **safety code** beside a friend (by voice or in person) to rule out a swapped key. A message to
an unreachable friend waits in your queue for up to 14 days, then shows as EXPIRED. Honest limits: the keys are long-lived (no forward secrecy),
and each daemon keeps its own plain-text chat log (`profile/chats/`, mode 600).

## 10. Security classification and disclosure

### 10.1 Labels

The `security` block of a `.ptorrent`, with its `labels` sub-block, normalises **TLP 2.0**, **STIX 2.1 data markings**, **CSAF**,
**MITRE CWE / CAPEC / ATLAS** and **CVSS / EPSS / SSVC** into one marking that rides every custody transaction and cannot be
silently lowered (a lowering needs a signed `DISCLOSE`). Classification levels: `0` public · `1` sensitive (ORCID verified) ·
`2` restricted (ORCID + contact ORCID; `embargo_until` is a hard block, surfaced as `E_EMBARGO`) · `3` dual-use (ORCID
acknowledgement, no override).

### 10.2 Responsible Disclosure Open Protocol (RDOP)

A formally specified protocol for coordinated disclosure of security findings made during research: the transaction sequence
`CLASSIFY / NOTIFY / ACKNOWLEDGE / DISCLOSE`, ORCID-attributed; STIX 2.1 bundle generation; TAXII 2.1 submission to CISA AIS. See
[`wiki/Responsible-Disclosure-Protocol.md`](wiki/Responsible-Disclosure-Protocol.md),
[`wiki/Security-Classification.md`](wiki/Security-Classification.md) and [`wiki/Agency-Interface.md`](wiki/Agency-Interface.md).

**We invite NIST and CISA to evaluate PTorrent as a machine-readable, ORCID-verified, provenance-tracked researcher disclosure
intake channel.** To report a vulnerability in PTorrent itself, use
<https://github.com/michaelrendier/PTorrent/security/advisories/new>. Until scanning and the sandbox exist, do not open seeds from
people you do not trust.

### 10.3 Jurisdiction

A restricted seed is judged on **both ends and the road between**: where it sits (this machine's country) and where it is going
(the requester's country). The rules are a *pack* kept by a legal reviewer: the strictest rule wins; no rule means no door; only a
reviewed rule can allow anything; an unreviewed rule can only hold or refuse; a pack is never overwritten (a change needs a new
version); every grant requires a recorded acknowledgement. Implementation: `core/python/ptorrent_core/jurisdiction.py`.

### 10.4 The Dataset Phonebook

An index of *where* public datasets live, not the data. **The daemon re-verifies it on a regular schedule, and it also changes when something triggers it:**

| Part | How it changes | Constant or periodic? |
|------|----------------|-----------------------|
| Verification (`LIVE` / `DEAD`, with the date) | **the daemon, by itself**: every 15 minutes it verifies up to 20 entries that were never verified, have status `UNKNOWN`, or were last verified 7 or more days ago (never-verified first, then the oldest). Each is one HEAD request (8 s timeout) recorded as a custody-chain transaction. **Verify now** / **Verify all** in the Phonebook page do the same on demand | periodic (default every 900 s) |
| An entry in the engine's phonebook | created when any job is added (`add()` checks its dataset in) | on that event only |
| `wiki/dataset_phonebook_seed_list.md` (the 400+ entry catalogue) and the example `.ptorrent` files in `ptorrents/` | edited by hand (the list was last changed 2026-06-02) | no |
| The page's job list, events and counts | pushed to the browser as server-sent events | constant, while the page is open |
| Automatic evaluation triggers | checked by the daemon every 30 s | periodic |

The schedule is set with `--phonebook-interval SECONDS` (0 switches it off), `--phonebook-batch N` and `--phonebook-max-age-days N` (§12.1); the Phonebook page shows
when the last pass ran and how many entries are due, and `/api/phonebook_schedule` reports the same. At 20 entries per 15 minutes a 400-entry phonebook is fully re-checked in
about two days, and no host is hit in a burst. Implementation: `releases/web/ptorrentd/phonebook_refresh.py` (the core is unchanged).

Meta-crawlers (Kaggle, HuggingFace, Zenodo, Figshare, data.gov and others) and the peer sync that rebuilds a phonebook from the custody chain are **planned, not built**
(see `TODO.md`). Advertising *yourself* as a live seed source for an entry is opt-in (`distribution.seed_listing`, default `off`).

------|----------------|-----------------------|
| An entry in the engine's phonebook | created when any job is added (`add()` checks its dataset in) | on that event only |
| Verification (`LIVE` / `DEAD`, with the date) | **Verify now** / **Verify all** in the Phonebook page (`phonebook_verify`): one HEAD request per entry, 8 s timeout, in sequence; each result is a custody-chain transaction | manual only; nothing re-verifies by itself |
| `wiki/dataset_phonebook_seed_list.md` (the 400+ entry catalogue) and the example `.ptorrent` files in `ptorrents/` | edited by hand (the list was last changed 2026-06-02) | no |
| The page's job list, events and counts | pushed to the browser as server-sent events | constant, while the page is open |
| Automatic evaluation triggers | checked by the daemon every 30 s | periodic |

Meta-crawlers (Kaggle, HuggingFace, Zenodo, Figshare, data.gov and others), scheduled re-verification and the peer sync that rebuilds a
phonebook from the custody chain are **planned, not built** (see `TODO.md`). Advertising *yourself* as a live seed source for an entry is
opt-in (`distribution.seed_listing`, default `off`).

---

## 11. Configuration reference

### 11.1 Files

| Path | Contents |
|------|----------|
| `~/.ptorrent/ptorrent.settings` | display settings (theme). `ptorrent.settings.default` beside it is restored if the file is deleted; a damaged file is kept aside as `.bad-<time>` |
| `~/.ptorrent/profile.settings`, `avatar.*` | your profile and picture (mode 600) |
| `~/.ptorrent/profile/` | credentials: ORCID client, identity, devices, TOTP, `downloads.json` |
| `~/.ptorrent/outbox/` | introduction emails, queued and sent |
| `~/.ptorrent/ptorrents/` | the library the web page can list, open and save into |
| `~/.ptorrent/custody_chain.json`, `ptorrent.db` | the custody chain and the engine database |
| `~/Downloads/PTorrent/` | default `.ptorrent` folder; `seeds/` holds the data jobs name |
| `~/.config/ptorrent/gui.json` | console preferences |
| `~/.config/ptorrent/ptorrentd.token` | daemon token for the service (mode 600) |

### 11.2 The settings file

```json
{ "version": 1, "theme": "red-blue" }
```

`theme` is one of `red-blue`, `darker-blue`, `darker-red`, `light`. A bad value is refused; a hand-edited bad value falls back to the
default without rewriting your file. Implementation: `releases/web/ptorrentd/settings.py`; API `/api/settings_file`.

### 11.3 Environment variables

| Variable | Used for |
|----------|----------|
| `PTOL_ORCID_CLIENT_ID`, `PTOL_ORCID_CLIENT_SECRET` | ORCID API client (or set them in Settings) |
| `PTOL_MAIL_FROM` | the From address for introduction emails (required to send; bounces return to it) |
| `PTOL_PHP`, `PTOL_SENDMAIL` | optional: the `php` program, and a `sendmail` to use instead of php.ini's `sendmail_path` |
| `PTOL_NIST_API_KEY`, `PTOL_VIRUSTOTAL_KEY` | vulnerability and hash lookups |

Never put these in a `.ptorrent` file, a repository or a URL.

---

## 12. Command-line reference

### 12.1 `ptorrentd`

`python -m ptorrentd [options]` (run from `releases/web`)

| Option | Default | Meaning |
|--------|---------|---------|
| `--engine DIR` | `~/.ptorrent` | the engine directory |
| `--create-dir` | off | permission to create the engine directory; without it a missing directory is an error |
| `--port N` | `8801` | TCP port on `127.0.0.1` |
| `--threads N` | `8` | worker threads |
| `--allow-origin URL` | | another origin that may call `/api` (repeatable) |
| `--token-file PATH` | | write the session token here (mode 600) instead of printing it |
| `--keep-token` | off | reuse the token in `--token-file` across restarts |
| `--ptorrent-dir DIR` | `<engine>/ptorrents` | the `.ptorrent` library the page can list and save into |
| `--download-dir DIR` | `~/Downloads/PTorrent` | default folder for a job's files |
| `--phonebook-interval SECONDS` | `900` | seconds between the daemon's regular phonebook re-verification passes; `0` = off |
| `--phonebook-batch N` | `20` | entries verified per pass (never-verified first, then the oldest) |
| `--phonebook-max-age-days N` | `7` | an entry is due for re-verification after this many days |
| `--public-url URL` | | the address the page is reached at if not `http://127.0.0.1:PORT/` |

### 12.2 `ptorrent_gui`

`python3 -m ptorrent_gui [--daemon URL] [--token-file FILE] [--start-daemon ask|no|service|seat|private] [--out DIR]` — the terminal face over ptorrentd;
`--classic [--engine DIR] [--wizard]` keeps the earlier in-process shell.

### 12.3 HTTP API (summary)

All calls need the session token (`X-PTorrent-Token`) and an allowed `Origin`. JSON-RPC 2.0 is at `/api/rpc`; its methods are the
`Engine` verbs of `core/python/ptorrent_core/schema/v1.json`. Server-sent events are at `/api/events` (event id = sequence number;
a reconnect replays). Other endpoints: `/api/downloads_status`, `/api/library_list`, `/api/library_file`, `/api/evaluate_api`,
`/api/seed_crypt`, `/api/settings_file`, `/api/introductions_api`, `/api/phonebook_schedule`, `/api/profile`, `/api/profile_public`, `/api/orcid_*`,
`/api/devices_api`, `/api/presence_api`, `/api/friends_api`, `/api/chat_api`, `/api/email_api`, `/api/files/<hash>` (answers `Range`), `/api/selfcheck`.
Two routes need no session token: `/api/email_confirm?token=` (the one-time link in a verification email; its own token is the credential) and
`/peer/<call>` (what another researcher's daemon may ask: friend requests and signed calls, §9.4; it sends no CORS headers, so a web page cannot call it). Each one's behaviour is in the docstring of its method
in `releases/web/ptorrentd/app.py`.

---

## 13. Using the core as a library

```python
from ptorrent_core import Engine

e = Engine("~/.ptorrent")                        # the host injects every filesystem root
r = e.add("physics.ptorrent", start=True)        # -> {job_id, phonebook_key, quarantine, preflight}

seq = 0
snap = e.snapshot()                              # jobs, phonebook, chain, identity
for ev in e.events(seq): ...                     # durable, replayable by monotonic seq
```

The verb names are the JSON-RPC methods. The module map and the full surface are in
**[`core/python/README.md`](core/python/README.md)**; the C library in [`core/c/README.md`](core/c/README.md).

---

## 14. Troubleshooting

| Symptom | Cause and remedy |
|---------|------------------|
| `ptorrentd: <dir> does not exist` | add `--create-dir` to let it create the engine directory |
| *Missing or wrong session token* / *Your session token is missing or out of date* | the daemon does not accept this tab's token (it was started without `--keep-token`, or the tab is new). Open the address it printed (it ends in `#token=…`), or run `releases/web/tools/open_app.sh`, which reads the token file and opens the app with it without printing the token |
| A job is red or `BLOCKED` | select it; Overview ▸ Error gives the reason in words. Failures are kept in the Event log |
| Files shown as missing | Job ▸ Set location… and point it at the folder they are in now; nothing was deleted |
| *Encrypted (locked)* | the files are sealed: right-click ▸ Decrypt seed… |
| *wrong passphrase (or the header was altered)* | the passphrase is wrong or the `.ptenc` file was changed; there is no recovery |
| Introduction stays `queued` | the mailer is not ready (`/api/introductions_api` ▸ `mail.problems`: PHP, `sendmail` or `PTOL_MAIL_FROM` missing), or a party lacks a verified ORCID, an email, or has Introductions off |
| Preflight blocks with *requires the device to be charging* | a phone-era rule on a laptop on battery; a known issue |
| Theme resets | the settings file was deleted; it is restored from `ptorrent.settings.default` |

---

## 15. Source layout and branches

```
PTorrent/
├── COPYING  COPYING.LESSER        LGPL-3.0 (GPL-3.0 base + Lesser additional terms)
├── README.md  AUTHORS  ChangeLog  NEWS  INSTALL  BRANCH.md
├── core/
│   ├── c/                         libptorrent: the ABI-stable inner core (C99, no deps)
│   └── python/ptorrent_core/      the runtime core (py >= 3.11); schema/v1.json is the API contract
├── spec/                          .ptorrent format v1 and v1.2, custody chain, handoff, evaluation template
├── ptorrents/  peval/             example job files and evaluation outputs
├── aggregators/medical/           standalone PubMed / ClinicalTrials aggregator
├── aggregators/prime_directives/  builds the Prime Directive I / II / III corpus lists (cost of war, testimony) and their .ptorrent files
├── aggregators/caesar_corpus/     builds the Julius Caesar corpus: one .ptorrent per author, explicit pinned links, Latin/Greek then English
├── wiki/                          architecture, disclosure, classification, jurisdiction, phonebook seed list
├── releases/
│   ├── web/                       ptorrentd (CherryPy daemon) + site/ (the browser face) + tests/ + deploy/
│   ├── curses/                    ptorrent_gui (the terminal face)
│   └── linux-pyqt6/               ptorrent_qt (the Linux desktop face) + install.py + tests/
└── android/
    ├── PTorrentApp/               the Android face (Kotlin; a client of ptorrentd)
    ├── tools/  scripts/           the throwaway test daemon and the emulator test runner
    └── PtolemySeeder/             the old Chaquopy app, superseded and kept
```

One branch per interface: `main` holds the core, the spec and the format (and the faces once released); `web-api` the browser face; `linux-curses` the terminal face;
`linux-pyqt6` the Linux desktop face; `ptorrent-android` the Android face. (`curses-ui` is the earlier, stale terminal branch and is left as it is.) A branch for the
**C daemon** will be added when that work starts, and later one per operating system (macOS, Windows). Changes to `core/`, `spec/` or the format go to `main` first and
are merged into the face branches. Releases are tagged (`linux-pyqt6-v0.5.0`, `android-v0.5.0`). See `BRANCH.md` and each face's own `BRANCH.md`.

---

## 16. Testing

```sh
.venv/bin/python -m pytest releases/web/tests -q            # web face and daemon
.venv/bin/python -m pytest core/python/tests -q             # runtime core
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest releases/linux-pyqt6/tests -q   # Linux desktop face (needs a throwaway daemon: the tests start one)
bash android/scripts/run_android_tests.sh                   # Android: unit tests + instrumented tests on the EMULATOR at two screen sizes
cd core/c && make test                                      # C core, if built
```

Every face is tested against a real daemon in a temporary engine directory, never against `~/.ptorrent`. Every scrolling pane in every face must pass the same
**viewport test** (clamp, flush, thumb, sweep: skill `nes-viewport`), and every face stops its threads gracefully.

In the browser, View ▸ *Run viewport self-test* (or `?selftest=1`) checks that every scrolling pane clamps, flushes, sizes its
thumb and sweeps its whole content.

---

## 17. Contributing, licence, references

### 17.1 Contributing

The bar is low and the scope is narrow.

- **C:** the network gate, `Range:` resume, the `.peval` writer, more `tests/`
- **Python:** meta-crawlers, `known_apis.json` entries, evaluation `fn` reductions, adapters (FITS / HDF5 / TAP)
- **Protocol:** `.ptorrent` signing and checksums, a lightweight discovery tracker
- **Curation:** new `phonebook` `.ptorrent` descriptors: simple JSON, lint-checked

Fork, branch, add your name to `AUTHORS`, open a PR describing what and why. All contributions stay LGPL-3.0-or-later; original
attribution is preserved. *Original code goes with style.*

**Contact:** Cody Michael Allison <the.wandering.god@gmail.com>

### 17.2 Related projects

| Project | Description |
|---------|-------------|
| [VAPMIP](https://github.com/michaelrendier/VAPMIP) | Ptolemy LSHS engine: the primary consumer of PTorrent bin files |
| [Ainulindale](https://github.com/michaelrendier/Ainulindale) | The mathematical framework (σ-face constants d*, Ω_ZS) |
| [ValaQuenta](https://github.com/michaelrendier/ValaQuenta) | Derivation engine: mathematics, physics, cosmology |

### 17.3 Licence

PTorrent is free software: you can redistribute it and/or modify it under the terms of the **GNU Lesser General Public License**
as published by the Free Software Foundation, version 3 of the License, or (at your option) any later version.

Distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY. See `COPYING` (GPL-3.0 base) and `COPYING.LESSER` (Lesser
additional permissions), or <https://www.gnu.org/licenses/lgpl-3.0.html>.

**Original author:** Cody Michael Allison. **Original code goes with style.** Attribution is non-negotiable.

### 17.4 References

- Cohen, B. (2003). *Incentives Build Robustness in BitTorrent.* Structural ancestor.
- McMahan et al. (2017). *Communication-Efficient Learning of Deep Networks from Decentralized Data.* AISTATS. The federated-learning paradigm PTorrent supersedes.
- Li et al. (2014). *Scaling Distributed Machine Learning with the Parameter Server.* OSDI. The architecture PTorrent replaces.
- FIRST. *Traffic Light Protocol (TLP) 2.0.* The handling label carried in `security.labels`.
- OASIS. *STIX 2.1*, *CSAF 2.0.* Data markings and machine-readable advisories.
- MITRE. *ATLAS.* Adversarial-ML taxonomy for poisoned or adversarial datasets.
- LMFDB Collaboration (2024); Baker et al. (2000). Sources of shipped example descriptors.
- Transmission 4.0.5 (transmissionbt.com). The window layout of the web face follows its web client.
- OWASP. Password Storage Cheat Sheet. The scrypt cost used for seed encryption (N = 2^17, r = 8, p = 1) is the floor named in `releases/web/ptorrentd/seedcrypt.py`; not independently re-checked against the current sheet.
