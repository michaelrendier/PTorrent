# Friend testing: notes and checklist

Started 2026-12-03. First between Cody's two laptops (independent users, not device-linked), later with a friend. Mark each line PASS / FAIL with the date and the exact message shown.
No email addresses, tokens or private IP addresses in this file (the repository is public).

## What each person needs
- [ ] PTorrent `web-api` installed and its daemon running (README §3, §4.1)
- [ ] Tailscale installed and both machines able to `tailscale ping` each other (for a friend: share the machine or join the tailnet; Tailscale only reaches members)
- [ ] A profile with a name and an email (a different one on each side)
- [ ] Friends page: "Also listen on the Tailscale address" on, daemon restarted
- [ ] Friends page: "My address" = own Tailscale address `:8801`

## Identity
- [ ] Verify with Google (needs a "Desktop app" client id in Settings ▸ Google; browser on the daemon's machine): envelope icon appears
- [ ] Sign in with ORCID (needs own ORCID API client in Settings ▸ ORCID): iD icon appears
- [ ] Not-verified profile shows neither icon

## Friends, presence, chat
- [ ] A sends a friend request by B's email and address; B sees it
- [ ] B approves; both show as friends; safety codes match when read aloud
- [ ] Decline path: a declined request never reappears
- [ ] Share box off: the friend sees only the public profile; on: sees contact fields
- [ ] Presence: green when in use, yellow when idle/unfocused, red after the app is closed (about 5 min)
- [ ] Chat both directions
- [ ] Chat while the other daemon is stopped: message waits, delivers on restart
- [ ] Remove friend: neither side can send

## Not built yet (do not test)
- Seeing or downloading each other's seeds (public catalog and download)
- Message requests from non-friends (500 characters, once)
- Showing ORCID verification to another daemon
- Direct IPv6 listener; hole punching for strangers

## Findings
| date | test | machines | result | exact message / note |
|---|---|---|---|---|
| 2026-12-03 | X1 setup from bundle | X1 | FAIL then fixed | `ImportError: cannot import name 'orcid_token'`: `.gitignore` `*_token*` had hidden the source file (fixed in 0101560) |
| 2026-12-03 | Tailscale path | Yoga ↔ X1, library Wi-Fi | PASS | first 4 pings timed out, retry about 7 ms direct over the LAN |
| 2026-12-03 | Public IPv6 | library Wi-Fi | not testable | neither laptop has a public IPv6 address |
| 2026-12-03 | Email by mailed link | Yoga | FAIL | outbound port 25 to Gmail timed out; the app still recorded "sent" |
