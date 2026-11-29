# Custody Chain Profiles

**Status: DESIGN, nothing here is built.** Agreed in discussion with Cody (2026-11-28, Yoga Claude). The code that exists today is
`core/python/ptorrent_core/chain.py` (chain version 1.1); this page describes version 2.0 and how it replaces it. Nothing is built
until Cody says go.

## 1. What the chain is for

PTorrent seeds are passed between researchers. The custody chain lets a researcher **point to where the work came from**: who
acquired it, from where, when, with what tool, who evaluated it and how, and who handed it to whom. The default purpose is
**citation grade**. Some work needs more (cybersecurity, an investigation, a court case) or less (a private file), so the chain
has **profiles**: one chain format, four levels of strictness.

All information is **captured automatically** by the engine. The user does not see it, fill it in or manage it. The only
user-facing choices are the default profile (Profile page) and a per-seed override when a `.ptorrent` is created.

Scope for the first build: **telescope data** and **coin / appraisal images** (training sets for CNNs and similar).

## 2. What is wrong with version 1 (measured 2026-11-28)

Two tests against `chain.py` as it stands, kept here as the baseline (Prime Directive #2: failures stay with their diagnosis).

```
merkle [a,b,c] == [a,b,c,c]:                    True    # odd layers copy the last hash: two different lists, one root
history rewritten, chain still valid:           True    # edit an old actor, recompute every hash forward: valid_chain() passes
```

- **It can be rewritten undetected.** The `sig` field is plain text inside the hash, the proof of work is two hex zeros, and the
  timestamp is the local clock. The chain proves it is internally consistent, not that it is the original.
- **The Merkle root is ambiguous** (duplicate-last-leaf), the same flaw as CVE-2012-2459 in Bitcoin.
- **Floats and `json.dumps`** are the serialisation: not canonical across implementations.
- It has `ACKNOWLEDGE` but no two-sided `TRANSFER`, no access or fixity events, and no collection manifests.

## 3. Principles

1. **Signed, hash-chained, timestamp-anchored log.** Not a mining blockchain. Signatures and external time anchors carry the
   weight; proof of work stays only as a spam-cost setting.
2. **Failures stay.** A failed verification becomes a `FLAG` entry. Nothing is deleted or tidied.
3. **History is never rewritten.** Version 2.0's first entry cites version 1's tip hash; old chains remain readable.
4. **Algorithms are named in every record** (`alg` fields), so a primitive can be replaced later without breaking old entries.
5. **The chain cannot forget.** What goes on it stays. So the profile (§6) is chosen **before** the first entry for an object.
6. **Nothing here is legal advice.** The Legal profile is *designed to meet the technical requirements* of the standards in §9. It
   is not certified, and admissibility is decided by a court.

## 4. Primitives

| Use | Default (Researcher, Proprietary) | Legal (courtroom standard) |
|---|---|---|
| Object / entry / block hash | **BLAKE2b-256** | BLAKE2b-512 **and SHA-256** (SHA-256 is what courts and forensic tools expect; Cody: Legal gets the courtroom standard regardless of his own hash rules) |
| Legacy cross-reference (MD5, SHA-1) | not recorded | **off by default**; an option, labelled "for matching old tool output, never relied on" |
| Signature | RSA-PSS, 2048-bit | RSA-PSS, 3072-bit |
| Time anchor | OpenTimestamps (batched, background) | RFC 3161 timestamp authority **and** OpenTimestamps |
| Serialisation | RFC 8785 canonical JSON; time as integer nanoseconds | same |
| Merkle tree | leaf prefix `0x00`, node prefix `0x01`; an odd node is carried up, never copied | same |

- The hash is **BLAKE2b, not SHA, by default** (Cody's decision; the UDEO paper concerns SHA-1 only, and Cody withholds any other
  result on hashes in active use pending the CVE process).
- RSA is a signature and key-wrapping primitive, not a hash. An RSA-PSS signature hashes the message internally, so a hash is
  never avoidable. The signature algorithm is a recorded field; whether public keys appear in every entry or only in separate
  `KEY` entries is **open** (§10).
- **RSA-2048 is retired by NIST after 2030**; a long-lived record should not rely on it, hence 3072 for Legal. Quantum computers
  break all RSA; the `alg` field is how that is handled later.

## 5. Entries and blocks

An **entry** (a record of one event) holds:

| Field | Meaning |
|---|---|
| `v`, `type`, `profile` | format version, event type (§7), the profile in force |
| `time` | integer nanoseconds (UTC); also the monotonic counter and clock source |
| `actor` | `orcid:…@device-id`, or `anon:<device-id>`; device id is a random UUID, never the hostname |
| `object` | hash(es) of the thing the entry concerns; `parent` for lineage; `prev` for the previous entry of the same object |
| `facts` | the event's own fields (§7), profile-dependent |
| `alg` | the algorithm used for each hash and the signature |
| `entry_id` | BLAKE2b of the canonical bytes of everything above |
| `sig` | the actor's signature over `entry_id` |

A **block** batches entries: a Merkle root over `entry_id`s, the previous block's hash, a node signature, and any time-anchor
receipts. **Cross-witnessing:** when two nodes connect they record each other's tip hash, so a node that quietly rewrites its
history disagrees with its peers.

Large collections (an archive pull of thousands of files): **one `COLLECTION` entry** whose `facts` hold a Merkle root over all file
hashes and the file count; any single file is proved against that root with an inclusion proof.

Large files: hashed in 1–4 MiB chunks with a Merkle root over the chunks, so a resumed or partial copy is verified chunk by chunk.

## 6. The four profiles

| | **Researcher** (default) | **Legal** | **Proprietary** | **Private** |
|---|---|---|---|---|
| Purpose | citation: where did this work come from | evidence: investigations, cybersecurity, court | intellectual property | the user's own files |
| On the chain | all automatic fields (§7) | all of Researcher's, with more required | a **salted commitment** `BLAKE2b(salt ‖ content)`, never the plain hash; the owner keeps the salt | **nothing**: no entry, no hash, no broadcast |
| Identity | ORCID if present; anonymous allowed | verified ORCID (OAuth, when built) | ORCID of the owner | n/a |
| Transfer | recorded one-sided as "unacknowledged" if the peer is offline | **refused unless both sides signed** | both sides signed, with the license/NDA terms | refused: Private is never seeded |
| Time | OpenTimestamps | RFC 3161 + OpenTimestamps | OpenTimestamps (priority date) | none |
| Extra | export as W3C PROV | purpose of every access, scheduled re-hash (fixity), original and working copy kept separate and chained, signed court-readable report (PAdES/CAdES), standalone verifier script, mapping to ISO/IEC 27037, NIST SP 800-86, SWGDE; key custody events (§8) | ownership statement, license and NDA reference, access grants with terms and expiry, a "reasonable measures" log | **no VirusTotal lookup** (a hash lookup would leak the file's identity) |

Rules:
- The profile is declared in an object's **first** entry and may only be **tightened** afterwards (Researcher → Legal is allowed;
  Legal → Researcher is refused; the core already enforces no-silent-downgrade for markings).
- **Private** must be chosen **before** anything is recorded. If something was already on the chain, a later switch can only
  *retire* the object; it cannot erase it.
- Later profiles, not in the first build: **Cybersecurity / dirty data** (on top of Legal: TLP, NIST/MITRE labelling, disclosure
  clock through RDOP, export-control flag), **Human subjects** (consent and IRB references; erasure rights versus an append-only
  chain: only commitments go on the chain), **Archival** (scheduled fixity, PREMIS-style preservation events), **Source-protected**
  (pseudonymous but consistent key).

## 7. What is recorded automatically

| Event | Recorded by the engine (user does nothing) |
|---|---|
| `ACQUIRE` | source URL and redirect chain; HTTP status, `ETag`, `Last-Modified`, length; TLS certificate fingerprint; robots.txt status; user agent; license (from the `.ptorrent`); the object's hash and size (chunk Merkle root for large files); PTorrent and core versions; OS |
| `COLLECTION` | a Merkle root over the files of a pull, the file count, the manifest's own hash |
| `EVALUATE` | a **hash reference** to the evaluation code (the code itself is never run on another machine), its parameters and versions, input hashes, output hash |
| `SEED` / `UNSEED` | listed or unlisted, profile in force |
| `TRANSFER_OUT` / `TRANSFER_IN` | exchanged during the peer handshake; each side signs; `TRANSFER_IN` cites the sender's entry |
| `ACCESS` (Legal) | who opened it and the stated purpose |
| `VERIFY` | a re-hash result; **a mismatch becomes a `FLAG`** and stays |
| `DERIVE` | a derived object (a trained model from a dataset version, a working copy from an original) with parent links |
| `KEY` / `KEY_GRANT` / `REVOKE` | public keys, key handoffs (§8), key revocation and rotation (cross-signed by the new key) |
| `FLAG`, `RETIRE`, `UPDATE`, `MERGE`, `CLASSIFY`, `ACKNOWLEDGE` | as in version 1, now signed |

## 8. Encryption sandbox (containment at rest)

Some seeds (malicious code, dirty data, dangerous samples) are stored encrypted. An encrypted file cannot execute, cannot be
previewed, and cannot be detonated by accident. This is an **encryption sandbox: containment at rest and in transit**. It ends at
decryption, and PTorrent also uses other kinds of sandbox (the per-seed HAL sandbox of SECURITY.md) that cover the running
stage. The seed's construction (cipher, key wrapping) is outside this page; what matters to the chain:

- **Two hashes for a dangerous seed:** the **ciphertext** (what was transferred) and the **plaintext** (what was analysed). Legal
  records both. Researcher records the ciphertext hash and a salted commitment to the plaintext.
- **Decryption happens inside the destination sandbox**, never on the host that downloaded it; receiver-side scanning therefore
  runs *after* decryption, inside it.
- **The key never travels with the file.** The owner wraps the seed key to one requester's public key (a grant). Each hand-off is a
  `KEY_GRANT` entry, so **key custody is chained like the data**.

## 9. Standards this is designed against (Legal profile)

ISO/IEC 27037 (identification, collection, acquisition, preservation of digital evidence), NIST SP 800-86, SWGDE good practice,
RFC 3161 (trusted timestamps), RFC 8785 (canonical JSON), W3C PROV (Researcher export), US Federal Rules of Evidence 901 and
902(13)/(14) (authentication; self-authenticating electronic records certified by a qualified person). The Legal export is a
signed report plus a **standalone verifier** so an expert can check it without PTorrent's software. *Designed to meet the
technical requirements; not certified; admissibility is a court's decision.*

## 10. Open points

1. Whether public keys appear in every entry or only in separate `KEY` entries (Cody: "it shouldn't point to RSA" was about the UDEO
   paper, not the chain; the chain's signature algorithm stays a recorded field).
2. ORCID OAuth: the core has `identity_begin` / `identity_complete` stubs; the token exchange is not implemented. Legal's verified
   identity waits for it.
3. Which time-anchor services are used by default (OpenTimestamps calendars; which RFC 3161 authorities) and their offline
   behaviour.
4. How v1 chains migrate: the bridge entry cites v1's tip, v1 stays readable.
5. Where this lands in the code: a new chain version in `ptorrent_core`, with the daemon and the web page reading it unchanged.

## 11. Source of the baseline

The two failing results in §2 were produced on 2026-11-28 by calling `ptorrent_core.chain.merkle_root` and by editing a committed
transaction in a temporary chain and re-linking the blocks. The Mobile Revelator 2.2.5/2.2.7/2.2.9 trees were examined for custody
practice: its public source is scripts and configuration only (the engine is a compiled binary), so it gave field names (examiner,
case number, evidence number) and no chain implementation.
