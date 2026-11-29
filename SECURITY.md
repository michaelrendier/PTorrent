# Security policy

> **We are engineering against the attacks listed below, and we are telling you where that work stands.**
> PTorrent is pre-release. Some protections exist in the code today; others are designed but **not built yet**. The table
> in [What exists today](#what-exists-today-and-what-does-not) says which is which. Until the scanning pipeline and the
> per-seed sandbox exist, **do not open seeds from people you do not trust.**

## Report a vulnerability
**Report link: [https://github.com/michaelrendier/PTorrent/security/advisories/new](https://github.com/michaelrendier/PTorrent/security/advisories/new).** It is a private reporting channel (GitHub's private vulnerability reporting, and
PTorrent's own [Responsible Disclosure Open Protocol (RDOP)](wiki/Responsible-Disclosure-Protocol.md)).
**Do not open a public issue for a vulnerability.** We welcome reports of attack vectors that researchers find in their own
work, not only in PTorrent: a new route into a researcher's machine through data is exactly what this project wants to
know about. Disclosure follows RDOP: private first, public after a fix or an agreed embargo date.

## Why PTorrent needs this
PTorrent moves research data sets and the evaluations of them between researchers' machines ("seeding", torrent style).
Anything that travels between machines can carry an attack, and research machines hold things attackers want: private
keys, credentials, unpublished work, and, for cybersecurity researchers, live malware samples handled under the laws for
"dirty data".

## The attacks we are designing against
1. **Code execution from a seed:** a malicious script or binary inside a seed; escape from a sandbox; **privilege escalation**.
2. **Remote access and persistence:** remote-access trojans (**RATs**), backdoors, anything that outlives the session.
3. **Key and credential theft:** private keys (SSH, GPG, TLS), API and ORCID tokens, browser and keyring stores, and
   **full-disk-encryption keys taken from a running machine** while the volume is unlocked (BitLocker, LUKS and FileVault keys sit
   in memory while a volume is open).
4. **Passive-content attacks, where nothing is "run" on purpose:** a bug in a parser or a preview triggered just by indexing,
   thumbnailing or opening a file (FITS, HDF5, PDF, images, archives). The precedent is Stuxnet's USB spread
   (CVE-2010-2568): Windows displaying the icon of a crafted shortcut file was enough to execute its code.
5. **Supply chain:** dependencies a seed asks for; typosquatted or poisoned packages. We have a live example on record: a
   stray package named `ok`, a fork of pytest, silently shadowed pytest in this project's own environments for two months
   (found and removed 2026-11-28).
6. **Poisoned data:** dirty, infected or adversarial data sets (MITRE ATLAS).
7. **Tampering and impersonation:** forged seeds, altered artifacts, a rewritten history.
8. **Attacks on the local daemon:** a hostile web page calling `ptorrentd`, DNS rebinding, server-side request forgery
   through seed URLs, archive path traversal ("zip slip"), decompression bombs.

## How PTorrent is designed against them
**1. Evaluation code never runs on another researcher's machine.** A seed carries an evaluation's *results* and, as a
reference, the evaluation code (in any language: Python, Fortran, …). The receiving app records that code as a hashed
entry in the chain of custody; it does not execute it. The general track, telescope and other science data, therefore
moves data and results, not programs.

**2. The chain of custody is explicit and required.** Every action on an artifact or a seed (acquire, classify, scan,
seed, request, grant, deny) is a transaction, hashed and stored in an append-only blockchain (hash-linked blocks, a Merkle
root per block, a light proof of work, an integrity hash per transaction). A seed whose chain does not verify is refused.
This weeds out single-layer attacks that come in through commonly used, known vectors: a tampered file no longer matches its
recorded hash.

**3. Every seed is scanned on the receiving machine, layer by layer.** The receiver never relies on the sender's scan.
Findings are graded **block** (a known-malware signature), **warn** or **info**, and each scan is itself a chain transaction.
| layer | what it does |
|---|---|
| built-in static checks | entropy, encoded blobs, dynamic execution (`eval`, `exec`, `compile`, `marshal`), packers, obfuscated scripts, suspicious capabilities (network, process spawning, reads of key and credential stores, raw device or memory access) |
| ClamAV | signature engine, Linux / Windows / macOS |
| YARA | named families (public rule sets such as Neo23x0's *signature-base*, under its licence) **plus our own rules** for RAT behaviour, key and credential theft, and full-disk-encryption key access |
| Microsoft Defender (Windows) | `MpCmdRun.exe` scanning, and AMSI for script content just before it would run; strong at naming code families beyond obfuscation |
| VirusTotal (free public API) | **hash lookups by default**: a sha256 reveals nothing new. A file is **uploaded only with the owner's explicit consent and only if it is TLP:CLEAR**, because uploaded files become available to the service's subscribers: uploading proprietary, embargoed or dangerous material would be disclosure |

**Obfuscation produces a warning, never a failure on its own.** Cybersecurity work legitimately ships obfuscated code;
the warning is shown on the seed and recorded in its labels so the receiver decides with the facts.

**4. Seeds are stored inert.** Nothing in a received seed is previewed, thumbnailed, indexed or parsed until it has been
scanned (attack 4 above). Archives are unpacked with path, symlink and size checks.

**5. A sandbox around each seed, through a hardware abstraction layer.** One interface, `open this seed sandboxed`, over each
platform's isolation (Linux namespaces / bubblewrap / nsjail, Windows AppContainer / Windows Sandbox, the macOS sandbox, or a
virtual machine), so every face (console, web, Android, desktop) gets the same protection. Ordinary users are encouraged to
leave it on.

**6. Two tracks.**
- **General research** (telescope data and the like): low threat by nature. Data and results move; evaluation code is a
  reference only. Anonymous seeding is allowed.
- **Cybersecurity research and dirty data**: handled under the laws that apply to such data and under NIST and MITRE
  practice (CVSS / CWE / CAPEC / ATLAS labels, TLP 2.0, STIX 2.1, CSAF). It requires the proper tooling to be **installed and
  verified** on the machine, and an **ORCID** with a paper trail. Dangerous seeds are encrypted at rest, never executed,
  never previewed, and open only with keys the owning researcher passes on personally; that researcher, a human, judges
  each request for access. See [Security Classification](wiki/Security-Classification.md) (levels 0 to 3).

## What exists today, and what does not
| protection | status (2026-11-28) |
|---|---|
| `j_expr` evaluated by our own parser, never `eval()` | **in the code** |
| preflight and quarantine on `add()` | **in the code** |
| TLP / security labels that cannot be silently downgraded; embargo enforced (`E_EMBARGO`) | **in the code** |
| custody chain: hash-linked blocks, Merkle root, proof of work, per-transaction hash | **in the code** |
| `ptorrentd` bound to 127.0.0.1, session token, Origin allowlist | **in the code** (branch `web-api`) |
| refusing seeds whose chain does not verify; chains exchanged between peers | designed, **not built** |
| scanning pipeline (built-in checks, ClamAV, YARA, Defender, VirusTotal hash lookups) | designed, **not built** |
| inert seed store; safe unpacking | designed, **not built** |
| per-seed sandbox through the hardware abstraction layer | designed, **not built** (evaluations run in-process today, with import hooks only) |
| signing of `.ptorrent` files and seeds | designed, **not built** |
| node-to-node seed transfer | **not built** |

## Independent testing
Independent adversarial testing of the seeding system is planned, on isolated test systems, focused on privilege
escalation, remote-access trojans and key theft. Findings will be handled through the reporting channel above.

## Scope
In scope: the core (`core/c`, `core/python`), `ptorrentd`, every face (console, web, Android, and the platform builds), the
`.ptorrent` format and The Red Pages (https://github.com/michaelrendier/RedPages). Out of scope: third-party archives and
services that PTorrent reads from (report those to their owners).
