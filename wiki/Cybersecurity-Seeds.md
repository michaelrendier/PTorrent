# Cybersecurity Seeds: disclosure hold, CVE check, and the law

**Status: DESIGN agreed with Cody 2026-11-29 (Yoga Claude); the core fields, the check and the create page are being built from this page.**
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

> **Correction recorded.** The understanding "MITRE said not to share it until it gets a CVE" is **not found as a program rule** in the sources above. It may be the
> wording of MITRE's reply to the request itself (not seen by this page's author) or of the vendor's policy. What the sources do say: do not use the *request* (CAN)
> number publicly; an *assigned* ID must be disclosed or rejected; MITRE publishes only what is public. The design below does not depend on the stronger reading.

**CVE Record Format [READ]** (https://raw.githubusercontent.com/CVEProject/cve-schema/main/schema/CVE_Record_Format.json): `cveMetadata.state` is `PUBLISHED` or
`REJECTED`; `RESERVED` is a program concept, not a state of a published record. `datePublic` is "the date/time the vulnerability was disclosed publicly".
`credits[]` carries `lang`, `value` (free text, 1 to 4096 characters), `type` (`finder`, `reporter`, `analyst`, `coordinator`, ...) and an optional `user` (a UUID in
the CVE User Registry). **There is no ORCID or other external identifier field.**

**Public lookup [TESTED 2026-11-29].** `GET https://cveawg.mitre.org/api/cve/<CVE-ID>` needs no authentication. A published record returns 200 with
`cveMetadata.state` `PUBLISHED`, `assignerShortName`, `datePublished`, `containers.cna.credits`, `containers.cna.references`. An unknown ID returns 404
`{"error":"CVE_RECORD_DNE"}`. **A reserved, unpublished ID was not available to test**, so PTorrent cannot tell "reserved, awaiting disclosure" from "never
assigned": both read as "not published yet".

## 3. What PTorrent does

### 3.1 Two new fields in `security` (additions to spec v1.2; old files stay valid)

```json
"security": {
  "track": "cybersecurity",
  "disclosure": { "status": "in_progress", "cve_id": "", "reported_on": "2026-11-20",
                  "checked": { "at": "...", "state": "PUBLISHED", "match": "orcid" } },
  "jurisdiction": { "researcher_country": "US", "acknowledged": true },
  "level": 3, "classification": "dual-use", "labels": { "tlp": "AMBER+STRICT" }, "contact_orcid": "0000-0002-1825-0097"
}
```

* `track`: `general` (default) or `cybersecurity`. Chosen on the Basics page.
* `disclosure.status`: `not_applicable`, `in_progress` (responsible disclosure under way: **the file is held**), or `released`.
* `jurisdiction`: the researcher's country (ISO 3166-1 alpha-2) and an explicit acknowledgement that applicable law was considered. A recorded acknowledgement, not legal clearance.

### 3.2 Rules (enforced by the core at parse, mirrored by the create page)

1. `track: cybersecurity` **requires** an explicit `security.labels.tlp`, a `disclosure.status`, and `jurisdiction` with a country and `acknowledged: true`. The page makes these questions mandatory.
2. `disclosure.status: in_progress` **blocks** pre-flight (job start) and `seed()` with `E_EMBARGO`. `embargo_until` keeps working unchanged as a date backstop.
3. `disclosure.status: released` requires a `cve_id` and a recorded check whose `state` is `PUBLISHED`.
4. `cve_id` must match `CVE-YYYY-NNNN+` (already checked in `labels`; `security.disclosure.cve_id` is checked the same way).

### 3.3 The check (Check CVE)

Shown when "responsible disclosure in progress" is ticked and a CVE id is entered. It does exactly this, with a Mozilla user agent, 15 s timeout, 2 MB cap, and only
two fixed hosts (the id and the iD are validated before any request, so a user cannot steer it elsewhere):

1. `GET https://cveawg.mitre.org/api/cve/<id>`. **404 or not PUBLISHED: still waiting, the hold stays.** PUBLISHED: continue.
2. Match the researcher to the record, strongest first:
   * **orcid**: a DOI or URL in the record's `references` also appears in the ORCID public **works** list of the profile's iD (`https://pub.orcid.org/v3.0/<iD>/works`).
     Two independent public statements agree; this is the only match that uses ORCID, because the CVE record has no ORCID field.
   * **name**: the profile name appears in `credits[].value`. Weak (free text), recorded as such.
   * **none**: no match: the hold stays, with the reason shown.
3. On `orcid` or `name`: `disclosure.checked = {at, state, match}` and `status` becomes `released`; the seed is allowed. The match level is recorded so a stricter profile (Legal) can require `orcid`.

**Limits, stated plainly.** The file is JSON: a determined author can edit `status` by hand, exactly as a date embargo can be edited. The hold is a declared, checkable
safety state, not a lock; a receiving node re-runs the check. It protects against accidental early release and gives an auditable trail (the release is a signed
`DISCLOSE` once the custody chain v2 exists). The name match can be fooled by a common name.

### 3.4 Relation to RDOP v1.0 (to review with Cody; RDOP not edited here)

* RDOP's state machine (CLASSIFIED, NOTIFIED, embargo, DISCLOSED, PUBLIC) stays. This page changes what **ends** the embargo: CVE publication plus a match, instead of a calendar date.
* RDOP §5.1 lists `cve@mitre.org`, `vuln@cisa.dhs.gov`, `nvd@nist.gov`, `vulnreport@cert.org` as submission addresses. MITRE's current CNA-LR page directs requests to
  its **web form**, so that row needs re-checking against each agency's current page before anyone relies on it.
* RDOP Appendix A cites "NIST IR 8388" as a vulnerability disclosure guide. That number was **not checked** here; the NIST disclosure guideline actually read for this page is **SP 800-216** (below). Confirm the citation.
* RDOP §5.2 says MITRE "holds in RESERVED state during embargo". That matches 4.2.4/4.5.1.4 only in outline: an assigned ID obliges disclosure, and publication follows disclosure.
* **One-click CVE submission (next task):** an individual researcher has no API to *request* an ID from MITRE; the route is the web form. A one-click function can
  prepare and pre-fill the submission and keep the evidence, not submit as a CNA. To be confirmed when it is designed.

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

1. Does "waiting for CVE posted" mean the **hold status in the file** (what is built) or also a **public notice** in the phonebook with the researcher's ORCID? The second needs the phonebook to carry a hold marker.
2. Name-only match: allow release, or require `orcid`? Built as: allow, recorded; the Legal profile requires `orcid`.
3. A reserved-but-unpublished ID cannot be seen through the public API: confirm with a real reserved ID, ideally the one Cody is waiting on.
4. The country table: lawyer review; add Canada, Australia, Japan, India and others once sourced.
5. The RDOP corrections in 3.4.

*Sources fetched or read 2026-11-29:* CNA Rules v4.2.1 PDF; RBP Policy v2.0.0 PDF; NIST SP 800-216 PDF; cveawg.mitre.org API responses; CVE Record Format JSON; MITRE CNA-LR pages (via fetch agent). Search-result sources are marked [SEARCH] above and are listed by name there.
