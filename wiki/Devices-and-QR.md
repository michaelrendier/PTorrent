# Devices, QR codes and the new-user wizard (web API)

**Status: BUILT in the web-api face (ptorrentd), 2026-11-29; the new-user wizard, hole punching and cross-daemon job lists are NOT built.** Agreed with Cody, Yoga Claude.

## Purpose
The web API is a fallback and remote monitor: from a browser or phone, watch and instruct the machines running PTorrent at home. One account, many devices. The on-box programs (curses, Android) stay the primary clients.

## Folders (user chooses; an install program or the wizard sets them later)
- **A)** the user chooses where the `PTorrent/` download folder goes (default `~/Downloads/PTorrent`; the files a `.ptorrent` names go in its `seeds/`).
- **B)** PTorrent asks permission to create `~/.ptorrent` (configuration, folder settings, `.ptorrent` locations, device records). The daemon refuses to create it without `--create-dir`.
- Settings keep both folders in the engine, not in a cookie: the engine touches the disk. A cookie or `localStorage` may hold per-browser conveniences only.
- A missing seed turns its entry red and pulls it from seeding; a dialog offers **Start**, **Remove from queue**, **Ignore**. The configuration only CHECKS for missing seeds; it never searches for them.

## Devices (`ptorrentd/devices.py`)
- The machine running the daemon is the `host` device (trusted by the daemon token file; `~/.ptorrent/profile/this_device.json` says who it is).
- A trusted device makes an **invite**: a one-time code (128 bits, ten minutes, single use, memory only) shown as a **QR code** carrying `<address>/#enroll=<code>&daemon=<id>`. The fragment never reaches a server log.
- The new device swaps the code for its **own long-lived credential** (256-bit random; the daemon keeps only the SHA-256). It stays `pending` until an already-trusted device approves it, naming the device and where the request came from.
- **Every device has its own QR** (its own invites); `introduced_by` and `approved_by` record who vouched for whom. Revoking one device leaves the others alone and takes effect at once.
- Enrolment guesses are rate-limited (10 failures a minute). The two enrolment doors (`device_enroll`, `device_enroll_status`) are the only paths without a session token.
- The advertised address (what the QR carries) is a setting. "Find my addresses" asks a public what-is-my-address service once, only when pressed (Mozilla user agent), and shows the LAN address too.
- A browser device keeps its credential in `localStorage` (a browser cannot write `~/.ptorrent`).

## Not built, agreed direction
- **New-user wizard** (choose the download folder, permission for `~/.ptorrent`, set the address, enrol the first devices).
- **Reaching the daemon from outside** (hole punching or a VPN) and the **daemon as the login machinery** that every device talks to; **jobs grouped by device category** across daemons, all visible from every device; **peer connections** after logins work.
- The download engine writing into the seeds folder (today it writes into its artifact store; Start only records the folder).

## Tailscale and the wizard (Cody, 2026-11-29)
Tailscale is an **optional way to reach the daemon**, offered by the new-user wizard (it took under a minute to join two devices), **not bundled** with PTorrent. Direct IPv6 where available, hole punching and Tailscale's relay as fallbacks; the QR carries a list of candidate addresses (the Tailscale name or `100.x` address, the global IPv6 address, the detected public IPv4 address, the local address) and the joining device tries them in turn. Tailscale's licensing for non-commercial use and what Tailscale does and does not see is recorded in `NOTICE`.

## Wizard: connecting every device to the primary machine (design, not built; Cody 2026-11-29)
Proven on the Yoga and the X1 Carbon on 2026-11-29: Tailscale joined two machines in under a minute, `tailscale ping` answered both ways (direct IPv6, 40-50 ms), SSH worked over the `100.x` addresses. The addresses are how every device reaches the **central daemon on the primary machine**.
Wizard steps, per machine and per device:
1. **Install Tailscale on that device** (the wizard shows the instructions for its platform and never bundles it; see NOTICE for the licence and the non-commercial terms): Linux (Debian/Ubuntu/Mint: the signed apt repository, or `curl -fsSL https://tailscale.com/install.sh | sh`), Windows and macOS (installer from tailscale.com/download), iOS and Android (the store app). Then sign in with the SAME Tailscale account on every device.
2. **Check it is connected:** `tailscale status` lists every device with its `100.x.y.z` address and name; on a phone, the app's machine list.
3. **Ping:** `tailscale ping <primary machine>` (or any ping to its `100.x` address) from each device; the wizard shows pass or fail and says what to check (same account, Tailscale running, the primary machine awake).
4. **Primary machine:** the wizard reads its Tailscale address and name (`tailscale ip -4`, `tailscale status --json`) and offers them as the "address devices use" (the QR candidate list, with IPv6 and other fallbacks).
5. **Join PTorrent:** each device scans the QR from a trusted device (see above); the primary machine's daemon approves it; the phone can then open the PTorrent page at the primary machine's tailnet address.
Installing software is a system change: the wizard asks permission first (same rule as creating `~/.ptorrent`). The daemon stays bound to loopback and the Tailscale interface, never the LAN or the open internet.
