# Cybersecurity Seeds: disclosure hold, CVE check, and the law

**Status: BUILT 2026-11-29 (Yoga Claude) in the core (main), the web daemon and the Create/Profile/Seeding pages (branch web-api, not pushed); the design is Cody's, section 3 is what was built.**
Amends [Responsible-Disclosure-Protocol.md](Responsible-Disclosure-Protocol.md) (RDOP v1.0) and [Security-Classification.md](Security-Classification.md); it does not replace them.
**Nothing here is legal advice.** It records what the cited sources say, how well each was verified, and what PTorrent does about it. Check the
law that applies to you, in the country you are in, with counsel.

Source quality marks used below: **[READ]** the primary document was fetched and read on 2026-11-29; **[TESTED]** the behaviour was exercised on 2026-11-29;
**[SEARCH]** taken from search-result summaries, primary not read; **[UNVERIFIED]** not retrieved.

## 1. What was asked

1. Once a CVE is assigned it can be seen online by a quick lookup. If the researcher on the CVE and the profile on PTorrent match, through ORCID where possible, a
   "waiting for CVE" status can be posted.
2. A **"responsible disclosure in progress"** checkbox. Ticking it shows a **Check CVE** button; a successful check allows the seed.
3. **Cybersecurity** becomes a choice on the Basics page. Choosing it makes the security questions **required** before a `.ptorrent` can be created.
4. Follow the law, NIST and MITRE, **and the rules of the researcher's country of origin**.

## 2. What the CVE Program actually says

**CNA Operational Rules v4.2.1, effective 2026-10-20 [READ]** (https://www.cve.org/Resources/Roles/Cnas/CNA_Rules_v4.2.1.pdf):

| Rule | Text (short quote) | Consequence for PTorrent |
|---|---|---|
| 3.2.6 | "The CVE Program itself does not follow or require a specific Vulnerability disclosure policy." An embargo period is listed as a *common element of a CNA's own policy*. | There is **no program-wide rule** "do not share until a CVE exists". Embargo and timing are set by the researcher, the vendor and the CNA's policy. |
| 4.2.4 | "If a CNA assigns a CVE ID, the Vulnerability MUST be Publicly Disclosed by the CNA or another party, or the CNA MUST reject the CVE ID." | An assigned ID is a **commitment to disclose**. A hold that waits for the CVE is waiting for the disclosure itself. |
| 4.2.5 | CNAs MUST NOT assign IDs for vulnerabilities they do not intend to disclose, unless already or expected to be public. | The same, from the assigning side. |
| 4.5.1.4 | CNAs MUST publish the CVE Record "within 72 hours of Publicly Disclosing" the ID. 4.5.1.3: SHOULD within 24 hours. 4.5.1.6: SHOULD within 72 h of learning a third party disclosed it. | After public disclosure the record appears within about 72 hours. |

**Reserved but Public Policy v2.0.0, approved 2026-08-13 [READ]** (https://www.cve.org/Resources/General/Policies/RBP-CVE-IDs-Policy.pdf): an ID in the
"Reserved" state that is referenced publicly but has no published record is "Reserved but Public"; the Program "does not condone any unnecessary, intentional, or
routine delay" between public disclosure and record publication.

**MITRE CNA-LR pages, as read by the fetch agent [READ, secondary extraction]** (https://mitre.github.io/mitre-cve-roles/CNA-LR/ and .../cve-id-request/):
"The MITRE CNA-LR does not publish CVE Records for vulnerabilities that are not publicly disclosed"; a request "does not make it a Coordinator in a CVD"; the request
form's step 5 says "please do not use the CAN number as a public vulnerability ID"; step 6: after acceptance "You can share that CVE ID number".
Requests are made on the web form (cveform.mitre.org).

> **Recorded from Cody (2026-11-29).** The CVE submission site asked him **not to share the submission's content until a CVE is assigned**. That is the
> submission site's request. It is not a CNA Operational Rule (§3.2.6: the Program has no disclosure policy of its own), and it is **not an embargo date**: there is
> no date, only the wait for assignment. Older documents that mention an embargo date are historical and are not the current position. The design below honours
> the request. What the sources add: do not use the *request* (CAN) number publicly; an *assigned* ID must be disclosed or rejected (§4.2.4); MITRE publishes only what is public.

**CVE Record Format [READ]** (https://raw.githubusercontent.com/CVEProject/cve-schema/main/schema/CVE_Record_Format.json): `cveMetadata.state` is `PUBLISHED` or
`REJECTED`; `RESERVED` is a program concept, not a state of a published record. `datePublic` is "the date/time the vulnerability was disclosed publicly".
`credits[]` carries `lang`, `value` (free text, 1 to 4096 characters), `type` (`finder`, `reporter`, `analyst`, `coordinator`, ...) and an optional `user` (a UUID in
the CVE User Registry). **There is no ORCID or other external identifier field.**

**Public lookup [TESTED 2026-11-29].** `GET https://cveawg.mitre.org/api/cve/<CVE-ID>` needs no authentication. A published record returns 200 with
`cveMetadata.state` `PUBLISHED`, `assignerShortName`, `datePublished`, `containers.cna.credits`, `containers.cna.references`. An unknown ID returns 404
`{"error":"CVE_RECORD_DNE"}`. **A reserved, unpublished ID was not available to test**, so PTorrent cannot tell "reserved, awaiting disclosure" from "never
assigned": both read as "not published yet".

## 3. What PTorrent does (as built, 2026-11-29)

**The split (Cody's decision):** creating a `.ptorrent` only **assigns labels**. The **seeding engine** holds the seed and releases it. Nothing is tracked
over time: there is no polling and no disclosure state machine in the file; the engine confirms once, when the researcher asks to seed.

### 3.1 Labels in `security` (additions to spec v1.2; old files stay valid)

```json
"security": {
  "track": "cybersecurity",
  "disclosure": { "status": "in_progress", "cve_id": "CVE-2026-12345", "reported_on": "2026-11-20" },
  "jurisdiction": { "researcher_country": "DE", "acknowledged": true },
  "labels": { "tlp": "GREEN" }
}
```

* `track`: `general` (default) or `cybersecurity`, chosen on the Create page's Basics step.
* `disclosure.status`: `not_applicable` or `in_progress`. **A file can never say `released`**: the parser refuses it, because release is the engine's decision.
  `cve_id` and `reported_on` are written only while a disclosure is in progress; the CVE id is added when the CVE Numbering Authority assigns one.
* `jurisdiction`: the researcher's country (ISO 3166-1 alpha-2) and an acknowledgement that applicable law was considered. A record that the researcher did so, not legal clearance.

### 3.2 Rules

1. **At creation and at parse** (`ptfile`, mirrored by the Create page): `track: cybersecurity` **requires** an explicit `security.labels.tlp`, a `disclosure.status`, and a
   `jurisdiction` with a valid country and `acknowledged: true`. The page makes these answers mandatory and will not save without them. The cybersecurity track can
   only **raise** a marking (the strictest of the chosen TLP and what the hazard questions derive), and never lowers a loaded file's block.
2. **At seeding** (`Engine.seed`): a seed whose job's file says `in_progress` is refused with `E_EMBARGO` until released. **Pre-flight and `add` are not affected**:
   the researcher can still add the file and run their own evaluation. The existing date embargo (`embargo_until`) is unchanged.
3. **Release** (`Engine.disclosure_check(file_hash, name)`): the engine runs the check below; on success it records the release in its **own table**
   (`disclosure_releases`), deliberately not in the user-editable `config` store (a `config_set` could otherwise forge one), and emits `DISCLOSURE_RELEASED`.
   The release survives a restart. A failed check keeps the hold and says why.

### 3.3 The check (the Check CVE button on the Seeding page)

Mozilla user agent, 15 s timeout, 2 MB cap, two fixed hosts only (the CVE id and the ORCID iD are validated against strict patterns **before** they are placed in a URL):

1. `GET https://cveawg.mitre.org/api/cve/<id>`. 404 or not `PUBLISHED`: **still held**, with the reason (reserved-awaiting-disclosure and never-assigned cannot be told apart).
2. Match the researcher, strongest first:
   * **orcid**: a DOI or URL in the record's `references` also appears in the public **ORCID works** of the engine's identity (the CVE record has no ORCID field).
   * **name**: the profile name (family name plus given name or initial) appears in one `credits[].value`. Weak; recorded as `name`. If the ORCID list cannot be read the check says so and still tries the name.
   * **none**: the hold stays: "nothing links it to you".
3. `orcid` or `name` on a `PUBLISHED` record releases the seed.

**Tested 2026-11-29 against the real public service:** an id that does not exist stays held; a real published record with no link to the researcher stays held; a
name that appears in the record's credits releases (match `name`). The ORCID-works path is covered by tests with recorded shapes, not yet by a real researcher's record.

**Assignment versus publication (built 2026-11-29).** The request being followed is to wait for *assignment*, not publication. An assigned-but-unpublished ID has no public record,
so the verified check above is stricter than the request. The researcher can therefore also release on *assignment* as an **attestation**:
`Engine.disclosure_attest(file_hash, cve_id)` (the **I have a CVE ID** button on the Seeding page). It takes the assigned id from MITRE's notice, makes **no network call**, validates
the id, requires it to equal the file's id if the file records one, and records `match: attested`: not verified, because the portal that shows an assignment needs the researcher's own login.
**A rejection or refusal also releases** (Cody, 2026-11-29): if the CVE request is rejected or refused, nothing is left to wait for. `disclosure_attest(file_hash, outcome="rejected", note=...)`
releases on the researcher's word (no id needed; a request or reference number may be noted; recorded as `attested`, outcome `rejected`), and a public CVE record whose state is
`REJECTED` releases by **verification** (`match: rejected`). On the Seeding page all three ways are one **Release…** dialog: a CVE ID was assigned / the request was rejected or
refused / check the public record. An attestation **never replaces a verified release**; a later successful Check CVE **replaces an attested one** with a verified one; a failed check (the usual case just after assignment:
not published yet) leaves the attested release in place. A file that predates the assignment can be verified later with the attested id.

**Limits, stated plainly.** The file is JSON and the engine is local software: a determined owner can edit either, exactly as a date embargo can be bypassed. The hold is a
declared, checkable safety state with an audit trail (a signed `DISCLOSE` on the custody chain once v2 exists), not a lock. The name match can be fooled by a common name.

### 3.4 Country

* The **Profile** has a country drop-down (ISO 3166-1). Choosing one **assigns its Unicode flag**: the flag is derived from the code (each letter becomes the matching
  regional-indicator letter) and is **never stored**, so it cannot disagree with the code. The country is shared with peers by default and can be hidden.
* The Create page prefills the researcher's country from the Profile and shows a short reading note for it (section 5) beside the acknowledgement.
* **"Officially confirmed, depending on the country of origin" (Cody, last instruction):** the check today confirms against the CVE Program's public record, which every
  country's CNAs publish to, and MITRE is the CNA of last resort for all. It states in its result that whether a *national* body must also confirm is not decided and is not
  checked. Which authority counts as official for which country is an open decision (section 6).

### 3.5 Relation to RDOP v1.0 (to review with Cody; RDOP not edited here)

* RDOP's state machine (CLASSIFIED, NOTIFIED, embargo, DISCLOSED, PUBLIC) stays as the long-form protocol. What is built here is narrower: labels in the file, one confirmation at seeding.
* RDOP §5.1 lists `cve@mitre.org`, `vuln@cisa.dhs.gov`, `nvd@nist.gov`, `vulnreport@cert.org` as submission addresses. MITRE's current CNA-LR page directs requests to its **web form**, so that row needs re-checking against each agency's current page before anyone relies on it.
* RDOP Appendix A cites "NIST IR 8388" as a vulnerability disclosure guide. That number was **not checked** here; the NIST disclosure guideline actually read for this page is **SP 800-216** (section 4). Confirm the citation.
* RDOP §5.2 says MITRE "holds in RESERVED state during embargo". That matches 4.2.4/4.5.1.4 only in outline: an assigned ID obliges disclosure, and publication follows disclosure.
* **One-click CVE submission (next task):** an individual researcher has no API to *request* an ID from MITRE; the route is the web form. A one-click function can prepare and pre-fill the submission and keep the evidence, not submit as a CNA. To be confirmed when it is designed.

## 4. NIST and the standards

* **NIST SP 800-216**, *Recommendations for Federal Vulnerability Disclosure Guidelines*, May 2023 [READ, text extracted] (https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-216.pdf).
  Written for **federal agencies** under the IoT Cybersecurity Improvement Act of 2020; aligned with ISO/IEC 29147 and 30111; names "embargo and publication
  timelines" as part of a disclosure plan. It is guidance for agencies, not a statute binding a private researcher.
* **ISO/IEC 29147** (disclosure) and **30111** (handling) [named in 800-216; texts not read].
* NIST SP 800-218 (SSDF), FIPS 186-5: named in RDOP; unchanged.

## 5. By country: pointers, not clearance

The Create page asks for the researcher's country and shows the note for it. Notes are short and each carries its source and mark. **The table needs a lawyer's review before anyone treats it as more than a reading list.**

| Where | What the sources say | Mark |
|---|---|---|
| **United States** | DOJ's May 2022 CFAA charging policy: federal prosecutors "should decline prosecution" of *good-faith security research* (access solely for good-faith testing, investigation or correction of a flaw); it does not bind courts, state law or civil claims, and mixed motives or extortion fall outside it. | [SEARCH] (Jones Day, Greenberg Traurig, Lawfare) |
| | DMCA §1201: statutory exemptions (1201(f) reverse engineering, (g) encryption research, (j) security testing) plus the regulatory security-research exemption 37 CFR 201.40(b)(11) (from the 2018 rulemaking). **Whether the 2024 rulemaking renewed or changed it was not established.** | [SEARCH]; check eCFR |
| | Export controls: BIS cybersecurity rule (Oct 2021, effective 2022): ECCN 4A005 / 4D004 (intrusion software tools), 4E001.c (technology for developing them) with a carve-out for **vulnerability disclosure** and incident response; License Exception ACE; revised May 2022. | [SEARCH] (Wiley, WSGR, Akin Gump, Federal Register) |
| **European Union** | NIS2 Art. 12: each Member State designates a CSIRT as the coordinator for coordinated vulnerability disclosure (anonymous reporting possible); ENISA runs a European vulnerability database. Implementation differs by state. | [SEARCH] (ENISA, Advisera) |
| | Cyber Resilience Act: ENISA's Single Reporting Platform went live 2026-09-11 with manufacturer reporting duties for actively exploited vulnerabilities and severe incidents; main requirements apply from 2027-12-11. Concerns manufacturers and stewards, not every researcher. | [SEARCH] (ENISA, law-firm notes; scope wording differs between sources) |
| | Dual-Use Regulation (EU) 2021/821 and the intrusion-software entries: **not retrieved**. | [UNVERIFIED] |
| **Germany** | §202c StGB ("hacker paragraph") criminalises preparatory acts such as producing or distributing suitable tools; a reform proposal reported by heise would protect disclosing researchers who document intent and leave §202c itself unchanged. **Enactment and dates not confirmed.** | [SEARCH] (heise) |
| **United Kingdom** | Computer Misuse Act 1990 has no good-faith research exception; government has said it intends to reform it. **No confirmation that a defence has passed.** | [SEARCH] (HackerOne, Dark Reading) |
| **Belgium** | National safe-harbour framework for ethical hackers, run with the national CSIRT, conditional on notification and strict requirements (reported in force 2024). | [SEARCH] (HackerOne, PortSwigger) |
| **Netherlands** | Prosecution policy (public prosecutor does not prosecute responsible disclosure within guidelines) rather than a statutory exemption. | [SEARCH] |
| **Portugal** | Cybercrime law amended in 2025 to create a safe haven for good-faith security research. | [SEARCH] (HackerOne) |
| **Malta** | Researchers were formally charged under the Computer Misuse Act over a reported flaw: protections are not uniform even inside the EU. | [SEARCH] |

**Two things the table cannot show:** the law of the country a *seeder* is in, and of every country a seed passes through, can differ from the researcher's. The Create page
records the researcher's country and asks the researcher to confirm they considered it; it does not and cannot clear a seed for a recipient's country.
Export-control review is explicitly outside PTorrent (RDOP §1.2; Security-Classification: "no Level 4").

## 6. Open points

0. ~~Assignment, not publication~~ **Settled and built:** an attested assignment releases, recorded as `attested` (see 3.3). Still open: whether the Legal profile should refuse `attested`.
1. **What counts as "officially confirmed" for each country** (Cody): the CVE record only, or also a national CSIRT / coordinator confirmation (NIS2 Art. 12 states) that is not public and so cannot be checked online? If the latter, a confirmation reference the researcher holds can only be an attestation, not a verification.
2. Does "waiting for CVE posted" also mean a **public notice** in the phonebook (with the researcher's ORCID)? Built: the hold label in the file and in the artifact view only.
3. Name-only match: allow release (built, recorded as `name`) or require `orcid`? The Legal profile should require `orcid`.
4. A reserved-but-unpublished ID cannot be seen through the public API: confirm with the real reserved ID being waited on.
5. The country table (section 5): lawyer review; more countries once sourced; a seeder's own country is not covered.
6. The RDOP corrections in 3.5.
7. The engine verb exists in the core; curses and Android faces do not call it yet.

*Sources fetched or read 2026-11-29:* CNA Rules v4.2.1 PDF; RBP Policy v2.0.0 PDF; NIST SP 800-216 PDF; cveawg.mitre.org API responses; CVE Record Format JSON; MITRE CNA-LR pages (via fetch agent). Search-result sources are marked [SEARCH] above and are listed by name there.

## 7. Jurisdiction: both ends and the road between (built 2026-11-30)

The researchers are international: a seed sits in one jurisdiction and is going to another. Something legal to hold in the EU may be refused in the US. A transfer is therefore judged on **both ends and the corridor**:
the country that **holds** the seed (this node, setting `node.country`, Settings ▸ Jurisdiction), the country the **recipient** is in (`requester_country` on the access request), and **pair** rules for a corridor such as EU → US.

**The rules are data, not code.** A *rules pack* (JSON, `format: 1`) is maintained by a legal reviewer and imported by the owner. The engine ships an **unreviewed baseline that only restricts**.
A pack is versioned, validated fail-closed, and **never overwritten** (an old pack stays; a changed pack needs a new version). Fields: `groups` (for example `EU` with the 27 member states), `rules[]`
(`id`, `side` = `from` | `to` | `pair`, `where` or `from`/`to`, `classes` = the hazard classes, `effect` = `allow` | `conditional` | `hold` | `refuse`, `conditions`, `citation`, `note`,
`status` = `unverified` | `reviewed`, and for `reviewed` the `reviewed_by` and `reviewed_on`), `defaults` (`unknown_location` and `unlisted`, each `hold` or `refuse`: a default can never allow).

**Principles (each is a test).**
1. *Strictest wins.* refuse > hold > conditional > allow, over every matching rule on both ends and the corridor.
2. *No rule, no door.* Every hazard class must be covered by a rule on each end; a class with no rule for that country, or an unknown location, is **HOLD** (a human decides), never allow.
3. *An unreviewed rule can only close doors.* An `unverified` allow or conditional counts as hold. Only a **reviewed** rule (a named reviewer and a date) can open anything.
4. *REFUSE cannot be overridden.* HOLD and CONDITIONAL need an explicit **recorded acknowledgement** (`jurisdiction_ack`, a chain entry naming the countries, the decision and the pack version) before a grant; it counts only for that request, that decision and that pack version.
   Conditions must be confirmed in the note ("conditions met").
5. Ordinary data (no hazard class, not the cybersecurity track) is not touched.

**Where it applies.** `jurisdiction_check(file_hash, to_country)` is read-only and shown on the Security tab ("Where can this go?") and on every access request; `grant_access` calls the same gate. The grant's chain entry carries `jurisdiction=<decision>:<pack>:<from>-><to>`.

**What is not covered yet (for the reviewer).** The baseline holds a handful of pointers (US export controls on intrusion software, DE §202c, UK CMA, EU NIS2) as **unverified holds**; none was checked against statute text. The data-protection classes (`pii`, `phi`, `financial-records`) have **no rules at all**
(GDPR Chapter V transfers, HIPAA, and others are for the reviewer), so they are held everywhere. Countries beyond those named have no notes. Signing of packs (so an update can be verified as the reviewer's) is not built. This is a mechanism, not legal advice: what the rules say is for the lawyers to write.
