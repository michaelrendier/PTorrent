# PTorrent TODO

---

## 1. Dataset Phonebook — PRIORITY #1

PTorrent as a dynamically-current, nearly exhaustive, interdisciplinary index
of publicly available datasets — not the datasets themselves, but where they
live, what format they use, whether an API exists, and whether bulk dumps are
available. One .ptorrent file per dataset. Machine-readable. Community-maintained.
Crawled and verified automatically.

Offloading dataset traversal to an LTE device frees the desktop to keep working.
A phone or tablet running PTorrent crawls and evaluates datasets in the background
at LTE speeds. The desktop never stalls. The Phonebook is the directory that makes
this possible at scale — without it, every researcher rediscovers the same datasets
from scratch.

See wiki/dataset_phonebook_seed_list.md for the manual seed catalogue (400+ entries).

- [ ] `phonebook` type in .ptorrent format spec — see spec/ptorrent-format-v1.md
- [ ] Meta-crawler: Kaggle API → auto-generate .ptorrent phonebook entries
      (~250,000+ datasets; batch via kaggle.com/api/v1/datasets/list)
- [ ] Meta-crawler: HuggingFace Hub API → auto-generate phonebook entries
      (huggingface.co/api/datasets — NLP, vision, multimodal, audio)
- [ ] Meta-crawler: Zenodo REST API → academic cross-disciplinary deposits
      (zenodo.org/api/records?type=dataset — biology, physics, social science)
- [ ] Meta-crawler: Figshare API → research data repository
- [ ] Meta-crawler: data.gov API → US federal open data (~300,000 datasets)
- [ ] Meta-crawler: data.europa.eu → EU open data portal
- [ ] Meta-crawler: World Bank Open Data API → economic/development indicators
- [ ] Meta-crawler: OpenAlex API → bibliometric + dataset provenance graph
- [ ] Meta-crawler: Papers With Code API → ML benchmarks + linked datasets
- [ ] Meta-crawler: IEEE DataPort API → engineering datasets
- [ ] Meta-crawler: OpenML API → 20K+ ML datasets with structured metadata
- [ ] Meta-crawler: UCI ML Repository API (2023+) → classical ML datasets
- [ ] Specialty crawlers (hand-curated, high-value):
      LMFDB — number theory, L-functions, modular forms (already a ptorrent)
      UniProt — protein sequences and annotations
      ENCODE — functional genomics
      NCBI/GenBank — nucleotide sequences
      NASA Earthdata — satellite, climate, atmospheric
      USGS — geophysical, hydrological, seismic
      SPARC — galaxy rotation curves (dark matter)
      SDSS SkyServer — astronomical survey
      ClinicalTrials.gov — medical trial registry
      PubChem — chemical compound database
      ChEMBL — bioactivity data for drug discovery
      OpenStreetMap Geofabrik dumps — geospatial
      Common Crawl — index entry (dump location only, not the data)
      LAION — image-text pairs (index entry + dump location only)
      The Pile sources — cross-reference with EleutherAI source list
      SEC EDGAR — financial filings
      PACER / CourtListener — legal, where accessible
      USPTO PatentsView — patent text and citations
      arXiv bulk access — scientific preprints
      Project Gutenberg — literary canon
      Internet Archive — open-access collections
      Academic Torrents — existing BitTorrent research dataset distribution
- [ ] Standards & Specifications crawler (see Corpus & Crawler section)
- [ ] Phonebook .ptorrent schema fields (add to spec):
      dataset_url, api{type,endpoint,auth,rate_limit,docs_url},
      dumps[{url,size_gb,format,update_freq,last_verified}],
      license (SPDX), citation (DOI), domain_tags, size_records,
      maintainer, last_dataset_update, last_verified_by_ptorrent
- [ ] Verification crawler: re-crawl all phonebook entries on a schedule
      Check: API alive? Dump URL returns 200? Schema changed?
      Update last_verified field. Flag stale entries.
- [ ] Phonebook browser: read-only APK mode showing the full index
      Filter by domain_tag, format, API availability, dump availability
      One-tap: "seed this dataset" — converts phonebook entry to active job
- [ ] Phonebook distribution: the phonebook itself seeds via PTorrent
      All .ptorrent phonebook files bundled as a meta-ptorrent
      Peers share the phonebook the same way they share bins
- [ ] Community submission: PR-based workflow for adding new phonebook entries
      Lint check: required fields present, URL reachable, license valid SPDX

---

## 2. PTorrent Protocol — Full BitTorrent Seeding

- [ ] Full BitTorrent seeding of corpus bins and datasets
      Once a device builds a monad checkpoint, it becomes a seed.
      Trained .bin files propagate peer-to-peer — no adb pull required.
      DHT peer discovery for trained .bin distribution.
      Tracker support in .ptorrent files (trackers[] field).
      Multi-peer bin download + merge (β weighted average, A-matrix union).
      Seeder reputation: word_count + BAO proximity as quality signal.
      "Seed what you trained" — contribute compute, receive community bins.
      Cross-device field convergence toward shared corpus ground state.
      Full BitTorrent protocol compliance: piece hashing, choking, rarest-first.
      libtorrent Python bindings via Chaquopy — evaluate feasibility on ARM64.

---

## 3. Corpus & Crawler

- [ ] ADS client: NASA ADS literature graph traversal
- [ ] ASCL client: Astrophysics Source Code Library → Fortran code discovery
- [ ] GitHub client: zero-scope PAT (PTOL_SEED_TOKEN) → Fortran source traversal
- [ ] FortranParser: extract subroutine names, PARAMETER constants, comments
- [ ] TAP client: IVOA Table Access Protocol for VizieR, Gaia, SIMBAD
- [ ] Language ptorrent type: see_text() training path → psi2 language geometry bin
- [ ] psi2 persistence: add psi2 + label_map to save_session / load_checkpoint
- [ ] WordNet → Mind's Eye: map WordNet synset geometry into psi2 label_map
- [ ] Standards & Specifications corpus:
      IETF RFCs (datatracker.ietf.org/doc/html — all public, 9000+ documents)
      W3C Recommendations (w3.org/TR — HTML, CSS, XML, SVG, WebAssembly, etc.)
      ECMA Standards (ecma-international.org — ECMAScript/JS, JSON, C#, Dart)
      Python PEPs (peps.python.org — all public, definitive Python spec)
      IEEE Xplore open-access standards (partial — many paywalled; target open subset)
      NIST publications (nvlpubs.nist.gov — FIPS, SP 800-series cybersecurity, etc.)
      NIST DLMF (dlmf.nist.gov — Digital Library of Mathematical Functions)
      OpenGroup / POSIX (pubs.opengroup.org — Single UNIX Specification)
      ISO/IEC freely available standards (standards.iso.org/ittf/PubliclyAvailableStandards)
      Unicode Standard (unicode.org/versions/latest — 1900+ page specification)
      ANSI/INCITS open publications (where publicly released)
      WHATWG Living Standards (html.spec.whatwg.org, fetch, streams, encoding)
      OpenAPI Specification (spec.openapis.org — REST API description standard)
      JSON Schema (json-schema.org/specification)
      Protocol Buffers / gRPC spec (protobuf.dev)
      OGC Standards (ogc.org/standards — geospatial: WMS, WFS, GeoJSON, KML)
      OASIS Standards (docs.oasis-open.org — MQTT, AMQP, SAML, XLIFF, LegalXML)
      OMG Standards (omg.org/spec — UML, BPMN, CWM)
      ASHRAE Standards summaries (ashrae.org — HVAC, building energy, ventilation)
      ASTM freely available standards (subset — astm.org/sitemap)
      ASME open publications (asme.org — mechanical engineering codes)
      ASCE open publications (assce.org — civil engineering standards)
      Actuarial Standards of Practice / ASOP (actuarialstandardsboard.org — all public)
      SAE open standards (sae.org — automotive: J1979 OBD-II, J1772 EV charging)
      USB-IF public specifications (usb.org/documents — USB 3.2, USB4, USB-C)
      Bluetooth SIG core spec (bluetooth.com/specifications/specs — partial public)
      WiFi Alliance specifications (wi-fi.org — summary docs public)
      MPEG/ISO IEC JTC1 working documents (some public via MPEG site)
      PDF Reference / ISO 32000 (pdfa.org and adobe.com/devnet — PDF spec)
      DICOM Standard (dicomstandard.org/current — medical imaging interchange)
      HL7 FHIR (hl7.org/fhir — healthcare data exchange, fully public)
      OpenEHR specifications (openehr.org/programs/specification)
      FIX Protocol (fixtrading.org/standards — financial messaging)
      SWIFT MT/MX message standards (swift.com — financial; partial public)
      AUTOSAR Classic/Adaptive (autosar.org — automotive embedded, partial)
      CAN bus / ISO 11898 (partial public via Bosch original spec PDF)
      NMEA 0183/2000 (nmea.org — GPS/marine data sentences; partial)
      IEC 61850 summary (substation automation; partial public)
      OpenDocument Format / ODF (oasis-open.org/standards — office document format)

---

## 4. Dataset Traversal

- [ ] Dataset ptorrent runner: source adapter dispatch (tap/rest/file_list/zip/stream)
- [ ] SPARC rotation curve test kernel: mind_eye.see() encoding for (r, V_obs, V_bar)
- [ ] Output formats: CSV, FITS, VOTable, HDF5, Parquet, BibTeX, MRT
- [ ] Model hook: Anthropic API integration (fire on page_studied / checkpoint / complete)
- [ ] Model hook: OpenAI-compatible endpoint
- [ ] Model hook: MCP tool call (claudecode type — inject results into Claude Code session)

---

## 5. APK — Features

- [ ] MCP server: integrate Ktor embedded HTTP server on configurable port
      JSON-RPC 2.0 at /mcp — tools: ptorrent_run, ptorrent_status,
      ptorrent_inject, ptorrent_abort, pull_bin, field_query, field_health
- [ ] MCP server: ADB forward documentation + auto-discovery on local WiFi (mDNS)
- [ ] Cloud sync: Google Drive upload on corpus completion (Play Services OAuth2)
- [ ] Cloud sync: Dropbox (dropbox-core-sdk OAuth2)
- [ ] Cloud sync: OneDrive (MSAL + Microsoft Graph)
- [ ] Cloud sync: iCloud WebDAV (experimental, Apple ID app-specific password)
- [ ] Cloud sync: Samsung Cloud (conditional on Build.MANUFACTURER == "samsung")
- [ ] Settings: folder picker intent for custom output/tmp/inbox directories
- [ ] SD card auto-detection: grey out SD options when no SD card present
- [ ] API credentials: EncryptedSharedPreferences for GitHub/ADS tokens
- [ ] Inbox watcher: FileObserver on /sdcard/Ptolemy/ptorrents/ for MTP-dropped files
- [ ] Progress bar: gradient fill (red→cyan→blue) via ClipDrawable + LinearGradient
- [ ] Torrent list: add vertical ScrollView/RecyclerView so job list scrolls independently
      of the rest of the UI — currently truncates when job count exceeds screen height
- [ ] Status section: separate panel below the torrent list, with its own scrollbar,
      showing per-job live status (bytes fetched, URL count, errors, ETA)
      — decoupled from the job list so both scroll independently
- [ ] Status section: completions list is foldable (ExpandableListView or animated
      visibility toggle), collapsed by default — tap header to expand full list of
      finished jobs with their output paths and byte counts
- [ ] File location: tap any completed job to open its output .bin in Android Files
      (ACTION_VIEW with FileProvider URI); show the /sdcard/PTorrent/bins/ path
      inline in the status panel so the user always knows where the data landed

---

## 6. Platforms

- [ ] Desktop runner: ptorrent CLI tool (Python, uses same corpus.py)
- [ ] PTorrent daemon: long-running desktop service with socket API
- [ ] iOS: evaluate Swift/Objective-C port of monad.c (PtolC PTOL binary compatible)

---

## 7. Responsible Disclosure Open Protocol (RDOP)

PTorrent implements the RDOP — a formally-specified open protocol for
responsible disclosure of security vulnerabilities discovered during research.
Full specification: wiki/Responsible-Disclosure-Protocol.md

### 7.1 Protocol Formalization

- [x] CLASSIFY chain transaction — security classification with embargo enforcement
- [x] NOTIFY chain transaction — agency notification record (committed before send)
- [x] ACKNOWLEDGE chain transaction — researcher consent with warning_hash
- [x] DISCLOSE chain transaction — embargo lift with classification downgrade
- [x] REVOKE chain transaction — access withdrawal
- [x] FLAG chain transaction — malicious file block
- [x] EVALUATE chain transaction — data transversal result with parallel semantics
- [x] security block in .ptorrent format — classification, level, embargo_until
- [x] disclosure section in .peval format — chain references in evaluation output
- [ ] Automatic DISCLOSE on embargo_until date (scheduled chain job)
- [ ] CNA (CVE Numbering Authority) application — PTorrent as a CNA

### 7.2 Agency Interface

- [x] NIST NVD adapter — CVE database query (check_cve_exists)
- [x] CISA KEV adapter — Known Exploited Vulnerabilities catalog
- [x] STIX 2.1 builder — vulnerability/CoA/report/bundle (pure Python)
- [x] Notifier — NIST, CISA, MITRE, CERT/CC, NCSC, ENISA dispatch
- [x] TAXII 2.1 client — CISA AIS machine-readable submission
- [ ] CISA AIS endpoint configuration — contact CISA for researcher TAXII access
- [ ] NIST NVD structured intake — contact NIST for RDOP-format intake channel
- [ ] MITRE CNA registration — apply to become CVE Numbering Authority
- [ ] CERT/CC formal partnership — integrate CERT/CC Vince platform
- [ ] Bidirectional: receive CISA advisories as ptorrent phonebook entries
      (CISA publishes advisories as JSON — auto-generate phonebook entries)

### 7.3 APK Disclosure UI

- [ ] Level 3 acknowledgment screen — full-screen interstitial, ORCID entry required
- [ ] Disclosure status card — shows NOTIFY tx history for classified files
- [ ] Embargo countdown — days remaining displayed on classified corpus cards
- [ ] Auto-DISCLOSE notification — APK notifies researcher when embargo date reached
- [ ] Agency response tracking — record CVE numbers, advisory IDs in chain notes

### 7.4 F-Droid and GNU Compliance

- [ ] Replace Chaquopy with process-separated Python runtime (MCP socket bridge)
      Chaquopy is proprietary — required for F-Droid inclusion
      Architecture: SeedService.kt → Unix socket → seed_runner.py (separate process)
      Python component: embed CPython 3.12 ARM64 as asset, load via JNI
      Benefit: removes commercial dependency, enables F-Droid distribution
- [ ] F-Droid metadata file (fastlane/metadata/android/)
      title, short_description, full_description, changelogs
      screenshots, feature graphic
- [ ] F-Droid reproducible build — deterministic APK from source
- [ ] GNU makefile for desktop components
- [ ] CERN OHL consideration for any hardware designs distributed via PTorrent
- [ ] GNU AGPL evaluation — should PTorrent server components be AGPL?
      (network use provision — AGPL ensures server-side modifications share back)

### 7.5 User Profiles and ORCID

- [ ] UserProfileActivity.kt — ORCID entry, verification, profile storage
- [ ] UserProfileManager.kt — ORCID API verification, EncryptedSharedPreferences
- [ ] Seeding gate in SeedService — isProfileComplete() check before any corpus starts
- [ ] peer_id reform: ORCID:xxxx-xxxx-xxxx-xxxx@device_hash format throughout
- [ ] GitHub username linking via ORCID public profile
- [ ] Profile display in ChainActivity — researcher identity per seeder

### 7.6 Blockchain Live Seeds Face

- [ ] ChainActivity.kt — dedicated blockchain state screen
      Live seeders list with ORCID identity and seeding status
      Recent transactions timeline (ANNOUNCE/SEED/EVALUATE/NOTIFY/DISCLOSE)
      Chain health: tip_hash, block count, last commit
      Per-file seeder count with contact links
      Anonymous seeder warnings (no-profile peers flagged)
- [ ] Chain sync — share chain state between devices over LAN/WiFi
- [ ] Conflict resolution — longest-valid-chain rule for divergent chain states

### 7.7 Security Data Corpus

- [ ] monad_security.bin — train on security vocabulary:
      NIST NVD CVE descriptions (public, free via NVD API)
      CISA KEV entries (public, free download)
      MITRE ATT&CK matrix (public, JSON download)
      MITRE CWE list (public, XML download)
      NIST SP 800-series publications (public PDF)
      CERT/CC vulnerability notes (public)
      NIST FIPS publications (public)
- [ ] security.ptorrent — corpus descriptor for monad_security.bin
- [ ] Sedenion mapping of CVE vocabulary documented in wiki

### 7.8 RDOP Open Standard Outreach

- [ ] Submit RDOP to OASIS Open for consideration as a TC contribution
      (STIX TC or a new Vulnerability Disclosure TC)
- [ ] Present RDOP at FIRST (Forum of Incident Response and Security Teams)
      FIRST annual conference — primary international CSIRT/CERT venue
- [ ] IEEE S&P / CCS / USENIX Security — workshop paper on RDOP
- [ ] Contact ENISA about EU-wide RDOP adoption (NIS2 directive context)
- [ ] Contact NCSC (UK) — their vulnerability reporting team
- [ ] ISO/IEC 29147 alignment — map RDOP to international standard
- [ ] security.txt (RFC 9116) — add .well-known/security.txt to PTorrent GitHub

---

## 8. IP — Patents, Trademarks, Copyright

Goal: defensive protection. Prevent enclosure of the RedBlue Geometries and
SMMIP/Ainulindale framework by third parties after publication. The goal is
NOT exclusivity — it is ensuring the knowledge remains permanently open.

### 8.1 Patent (Defensive — Software Implementations)

- [ ] Engage IP attorney — patent prosecution counsel with CS/mathematics depth
      Priority candidates: Fish & Richardson (fr.com), Quinn Emanuel (quinnemanuel.com)
      Ask specifically for partner with algebra/cryptography background
      Explore contingency / equity arrangement for initial prosecution costs
- [ ] Patent applications — specific software implementations (not the mathematics itself):
      [ ] LSHS engine architecture (Lagrangian Self-Adjoint Hyperindexing Speaking Model)
          σ-face evaluation method (J_ratio buoyancy table, stratum assignment)
      [ ] PTorrent chain protocol — RDOP transaction types as a disclosure protocol
      [ ] RedBlue Geometry evaluation engine — H_hat_RB computational method
      [ ] UDEO locus computation — secp256k1 GF(2) nilpotency scan (secp256k1_locus.py)
- [ ] Issue patent pledge post-grant:
      "These patents will never be enforced against non-commercial, academic,
       open-source, or security research uses." (Tesla/IBM open patent model)
- [ ] Prior art protection (automatic, free — no attorney required):
      IACR ePrint submission post-2026-12-02 = global prior art on the mathematics
      No one can patent RedBlue Geometries or the T_n/GF(2) Frobenius result
      after that date. Publication IS the protection for the mathematical content.

### 8.2 Trademark

- [ ] "RedBlue Geometries" — trademark application (USPTO, class 42: scientific research)
      Prevents any third party from calling their product "RedBlue Geometries"
      Does NOT restrict the science — restricts the brand name only
- [ ] "PTorrent" — trademark application (USPTO, class 42 + class 9: software)
- [ ] "LSHS" / "Lagrangian Self-Adjoint Hyperindexing Speaking Model" — evaluate
- [ ] "Ainulindale" — evaluate (note: Tolkien Estate may have prior claim on the word)
      Consider: "Ainulindale Conjecture" as the scientific term (fair use for science)
      Do NOT trademark the word itself — risk of conflict with Tolkien Estate

### 8.3 Copyright

- [ ] Copyright registration (US Copyright Office) for:
      The UDEO paper (post-embargo, post-IACR publication)
      The Ainulindale Conjecture papers (D-CS, D-M, D-P, D-CHEM) as published
      The PTorrent chain protocol specification document
      monad.py source code (automatic copyright, but registration strengthens enforcement)
- [ ] License audit — ensure consistent licensing across repos:
      TuringStack: MIT + responsible disclosure notice (done)
      PtolemyHolcus: MIT (current) — evaluate GPL/AGPL for F-Droid compliance
      Ainulindale: MIT (current) — papers are CC-BY on publication

### 8.4 Domain IP Alignment

- [ ] thewanderinggod.tech — PTorrent / LSHS product site
- [ ] michaelrendier.com — researcher personal/academic site
- [ ] michaelrendier.info — real-world impact work (Erika Schafer collab, D-CHEM)
- [ ] michaelrendier.online — personal tracker / Manfred Macx mode
- [ ] Ensure all domain WhoIs records are consistent with trademark registrations

---

## 9. σ-face Evaluation Suite — Bug Fixes

*From 2026-06-08 evaluation run. 10 datasets evaluated: 6 complete, 4 offline/broken.*

### 9.1 Code Fixes in evaluate_σface.py

- [ ] eval_planck(): add `mask = ells >= 50` before `scipy.signal.find_peaks`
      Bug: l<50 Sachs-Wolfe plateau has local max near l≈6, misidentified as acoustic peak.
      Current result: λ_fit = 20.83, inconclusive. After fix: test D5 prediction l_n = γ_n × λ.

- [ ] eval_2mass(): use magnitude-based color ratio, not raw flux ratio
      Bug: raw K/J flux ratio systematically < 0.246 for normal stars → 99.4% σ=∞ (wrong).
      Fix: `J_ratio = 10**((row['j_m'] - row['k_m']) / 2.5)`
      Expected result after fix: most stars σ=1 (Yang-Mills), hot O/B stars σ=½.

### 9.2 Offline Dataset Access Paths

- [ ] EHT M87* — Zenodo record 3836989 returning 404
      TODO: Find current EHT Data Release 1 archive location.
      Check: https://eventhorizontelescope.org/for-astronomers/data
      Update eval_eht() URL in evaluate_σface.py.

- [ ] JWST NIRSpec — MAST S3 key format unknown
      Stephan's Quintet: program ID jw02114, NIRSpec IFU s3d products.
      Candidate prefix: s3://stpubdata/jwst/public/jw02114001001/
      TODO: Confirm key prefix via MAST Portal with auth, then update eval_jwst().

- [ ] Breakthrough Listen — all known URLs broken
      blpd14.ssl.berkeley.edu: SSL hostname mismatch; GCS seti-public: 403 Forbidden.
      TODO: Find current BL open data access via breakthroughinitiatives.org.
      Update eval_seti() in evaluate_σface.py.

- [ ] Vera Rubin LSST — RSP OAuth2 required for live 40B-object TAP
      Current peval uses published DR2 statistics as fallback.
      TODO: Obtain RSP account at data.lsst.cloud for full TAP run.
      The .ptorrent spec is correct; only auth credential is missing.

---

## 10. .ptorrent Format Spec v1.1

*Issues found during 2026-06-08 evaluation run. J_ratio formula portability, retry policy, fallback URLs.*

- [ ] Add `j_ratio_formula` field to .ptorrent evaluation section
      J_ratio formula should be declarative in the spec, not buried in evaluate_σface.py.
      Portable: any evaluator reads the formula from the spec, not hard-codes it.

- [ ] Add `fallback_urls: []` field for mirror access paths
      Planck IRSA/Lambda mirrors and EHT fallback URLs belong in the spec, not the evaluator.

- [ ] Add `retry_policy: {on_network_offline: true}` field
      NETWORK_OFFLINE peval files currently have no retry mechanism in the spec.

- [ ] Add `peval_version: "1.0"` field to all peval output files
      Schema version needed for future compatibility tracking.

- [ ] Add `data_mode: "live_query" | "published_constants"` field
      DESI BAO used hardcoded published values — spec should distinguish access modes explicitly.

- [ ] Write `PTorrent/spec/ptorrent-format-v1.1.md` documenting all new fields

- [ ] Update all 10 existing .ptorrent files in ptorrents/ to v1.1 format

---

## 11. Seed access hardening (2026-08-26, Cody)

*Raised alongside a security audit of VAPMIP's daemon (real command-injection
bug found and fixed same session, PtolC/search.c). Two separate, real gaps
in the seed-access path — neither is the `security.level`/`classification`
gating, which already exists and works; both are about the download/access
step itself.*

- [ ] **Password-protected seeds, human-vetted access.** Beyond the existing
      `requires_credential`/`acknowledge_required` fields (which gate on
      possessing an ORCID credential type), add a real human-in-the-loop
      step: a requester has to actually reach the researcher (Cody, or
      whoever seeded the file) and get a yes before the password/seed
      unlocks. Cody: *"any researcher can verify if there is good enough
      reason to let someone have access."* Not an automated policy check —
      a real conversation gate, for content where that matters.

- [ ] **Virus-scan-before-download, report-don't-block.** Scan a seed's
      file against a well-known scanning service (e.g. VirusTotal) before
      handing it to a downloader, and show the result — but do NOT block
      the download on a positive hit. Cody: *"regular old data doesn't use
      obfuscation or direct exploits...failed virus scan shouldn't block
      download — some of this is computer, internet and cloud security
      engineers...they want data like that."* The goal is informed consent
      for the downloader (a security researcher legitimately wants the
      flagged sample), not gatekeeping — the scan result is a label
      attached to the file, not a gate on it. Distinct from the
      `security.level` dual-use classification already in the spec: this
      is about the bytes themselves (does curl/download-time scanning
      catch an actual RAT/malware payload), not about who's allowed to see
      classified research content.

---

## Web face (`releases/web`, branch `web-api`) — open items, 2026-11-30

Built and tested (283 web tests): right-click queue menu; seed encryption (AES-256-GCM, `.ptenc`); `~/.ptorrent/ptorrent.settings` + default copy; four themes; contact
fields tied to ORCID; introductions outbox sent through PHP `mail()` -> sendmail; Help page; background seal. What is NOT done or NOT verified:

**Unverified**
- [ ] Headless-browser test of the right-click menu, the encrypt/decrypt dialog and the profile contact fields (today only the JavaScript syntax was checked)
- [ ] ORCID sign-in end to end (needs a Public API client id and secret in Settings)
- [ ] Chrome Private Network Access from the https Pages origin (already noted in `releases/web/README.md`)
- [ ] Postfix deliveries to external addresses (only local delivery was tested; a home connection is often rejected, so a `relayhost` may be needed)
- [ ] The live service on localhost must be restarted (`systemctl --user restart ptorrentd`) and `PTOL_MAIL_FROM` set in its unit; then re-probe `/api/settings_file`, `/api/seed_crypt`, `/api/introductions_api`

**Not built**
- [ ] Window decorations "PTorrent: Ptolemy Seeder" (title tabs redrawn as SVG from `Ptolemy2/Pharos/Interface.py` `title()`), Ghost in the Shell styling
- [ ] What the background seal does on mouseover (decision pending); `create.html` (framed) still has an opaque background so the seal does not show behind it
- [ ] Node-to-node serving: serve `Profile.verified_view()` to a verified-ORCID peer; the trigger that queues an introduction when a seed is downloaded from another researcher
- [ ] Encryption in the core: `RED` forces encrypt-at-rest, decrypt on grant, ciphertext in the seeding path (core and spec work; only the web layer has it today)
- [ ] Introductions for other notifications (access request, grant, job finished) through the same outbox and `send_outbox.php`
- [ ] Settings page: SMTP/mail readiness panel (`/api/introductions_api` already reports `mail.problems`)

**Phonebook freshness (found 2026-11-30 while answering "does it update constantly or periodically?")**
- [x] Scheduled re-verification (2026-11-30): the daemon verifies due entries every 15 min (`ptorrentd/phonebook_refresh.py`). Still open: per-host politeness across entries that share a host, and a settings page control for the interval
- [ ] `STALE` is unreachable: `urllib.request.urlopen` raises on any HTTP 4xx/5xx, so `engine.py` `phonebook_verify` records those as `DEAD`; the `status < 400 ... else "STALE"` branch never runs. Decide what STALE means (for example: last verified more than N days ago) and implement it
- [ ] The manual `phonebook_verify("all")` runs synchronously in the request (8 s timeout each; 400+ entries would take about an hour): make it a background job with progress
- [ ] The seed-list catalogue (`wiki/dataset_phonebook_seed_list.md`) is not converted to `phonebook` `.ptorrent` files yet

**Known core issues found while building the face**
- [ ] No list-of-artifacts query in the core (Seeding only finds artifacts a job names)
- [ ] Preflight blocks jobs with "[charging] job requires the device to be charging" on a laptop on battery (a phone-era rule)
- [ ] `core.build` ignores the curses crawler fields (resolution, max_pages, delay, UA, ...)

**Prime Directive lists (`aggregators/prime_directives`, 2026-11-30)**
- [ ] Review the finished `out/pd1_foundations.ptorrent`, `pd2_meaning.ptorrent`, `pd3_war_NNN.ptorrent` and decide which to add as jobs (the builder never writes into `ptorrents/`)
- [ ] `status` lists every page that failed or came back empty and every candidate URL that was not included: work through them
- [ ] Gutenberg text URLs returned 503 on 2026-11-29: re-run `update` later and check
- [ ] Decide whether PD II gets its own Absurdity tag (suggested in `VAPMIP/PRIME_DIRECTIVES_FOR_THE_NEXT_MONAD.md`, not yet Cody's decision)
- [ ] Fetch the texts: run the `.ptorrent` crawl (5 s per host) for PD III parts; a 10,000-seed part is about 14 hours of requests

**Julius Caesar corpus (`aggregators/caesar_corpus`, 2026-11-30)**
- [ ] Confirm the three tier weights: 3.0 (Caesar), 2.0 (Cicero, Cato), 1.0 (everyone else) are ASSIGNED placeholders for Cody's order; set them in `sources.py` `WEIGHT`
- [ ] Caesar's own words quoted inside other people's books (a slightly lower weight than his own works): a later step, extraction not download
- [ ] English for the works Perseus lacks it for (Bellum Hispaniense, 16 Cicero works, Florus, Valerius Maximus, Nepos): public-domain translations with their licences checked, or Cody's own machine translation
- [ ] Dio's Greek (First1KGreek holds a 17 KB stub); Velleius Paterculus, Eutropius, Orosius, Varro and Cicero's *De Legibus* are not in the Perseus repositories: find other sources
- [ ] Optional authors considered and left out: Catullus, Aulus Gellius (quotes Caesar's lost works), Augustus (*Res Gestae*), Tacitus, the elder Pliny
- [ ] The Thayer pages' public-domain statement is the site's own: check the copyright status independently before any redistribution

**Documentation**
- [ ] ContextPlease: confirm the `claude/hist_prime/PTorrent/` and `hist_wiki/PTorrent/` paths named in the README
- [ ] A wiki page for the web face (architecture of `ptorrentd`, the seal build, the mailer)



## Friends and chat: open items (2026-12-01)
* Not yet tried across the real internet: only loopback (two daemons on one machine) and the fake network. First real test: Yoga (100.127.152.4) with a friend's daemon over Tailscale, and a public ip:port.
* The daemon listens on loopback only; for friends on other machines turn on "Also listen on the Tailscale address" (Friends page) and restart, or put `tailscale serve --https` in front.
* From an https page (Pages) a browser refuses plain http to a non-local address: remote use needs an https daemon address. Chrome's private-network prompt is UNTESTED.
* Presence is lost when the daemon restarts (a manual lock too); a friend who is offline sees queued messages only after the 30 s retry finds them reachable.
* No forward secrecy in chat (long-lived keys); chat history is plain text on each daemon's disk. A group chat and file sending were not asked for.
* ORCID cross-check needs the iD signed in; ORCID lists only public emails.
* No invitation-by-email for someone without an address yet: the friend's daemon address must be known.


## tap_adql adapter: open items (2026-12-01)
* The 2MASS "all-sky" file asks for `max_rows` 1,000,000 of a 470-million-source catalogue with no ordering or region: the service returns ITS first million (a subset, flagged TRUNCATED in the result), so the result must not be read as all-sky. A real all-sky evaluation needs the query split into sky regions (ra/dec bands, or HEALPix) with a result per region; not built.
* Sync mode still restarts from zero when its stream breaks (3 attempts): a repeated capped query is not reproducible, so rows cannot be skipped. Async mode resumes exactly (tap_mode auto = async above 100,000 rows). Chunked queries by sky region (the item above) would make even sync runs resumable.
* VOTable BINARY/BINARY2 answers are refused (ask for CSV); a service that ignores MAXREC is cut off at max_rows by the adapter; services whose async jobs return their result at a different address than `/results/result` (a few do) are not handled.
* The `σ_face_multiband` handler (J = 10^((K−J)/2.5)) and the file's `prediction` text are the existing evaluator and file contents; they were not examined or tested here.

## Crawler (2026-12-05)
- [ ] Intermittent: `releases/web/tests/test_downloads.py::test_automatic_trigger_runs_once_...` failed once in a full run (data state still EVALUATING after the test's 10 s wait); passed 6 times alone and 3 full runs after. Not diagnosed further.
- [ ] War Corpus part 1 holds 3 pages stored still compressed before the fix (encyclopedia.ushmm.org: the-nazi-persecution-of-asocials, the-2nd-infantry-division, aryan-1); why their unzip failed then is not reproduced. The file is kept as it is.

## Android (`ptorrent-android`, 2026-12-12)
The APK was rewritten as a daemon client (`android/PTorrentApp`; see `android/BRANCH.md`); §5 above describes the old Chaquopy app (`android/PtolemySeeder`, superseded). Done: all windows as cards with a Back stack, QR enrolment with the device's own credential, editor with Sanitize, wizard, 4 themes, unit + instrumented tests.
- [ ] Not run on a real phone: a Moto G 5G (2024) was attached by USB during the build and was NOT touched (tests run on the emulator only). Install and try with Cody's OK.
- [ ] "Join with a picture of a QR" (the daemon's `qr_decode`) for a phone whose camera is unusable; today: scan, or paste the invite link.
- [ ] Notifications (job finished / failed / access request) and a foreground service: the app stops listening when it is in the background (graceful stopping), so nothing tells the owner when a job ends. Needs a design (poll with WorkManager? ntfy/UnifiedPush for F-Droid? the daemon pushing?).
- [ ] F-Droid: metadata (`fastlane/metadata/android/`), reproducible build, no proprietary dependency left (zxing-android-embedded is Apache-2.0, security-crypto is Google's Apache-2.0 library: check F-Droid's rules).
- [ ] The phone as its own node (a daemon on the phone, the C daemon cross-compiled with the NDK) once the C daemon exists; today the phone only views another machine's daemon.
- [ ] HTTPS: the manifest allows cleartext because the daemon speaks plain HTTP on loopback/tailnet; a network security config limiting cleartext to private/tailnet ranges, and a certificate story for a public address.
- [ ] Tablet layout: list and details side by side (LibreTorrent's `details_pane_start_margin`); today one card at a time.
- [ ] Release signing and versioning policy (the old project signed release with the debug keystore).
- [ ] Light theme card outline is the web page's `#c9d5e8` on white: 1.4:1, faint on a phone. The dark themes meet the web's documented 3:1. Cody to decide whether Android's Light outline stays as the web has it or gets stronger.

