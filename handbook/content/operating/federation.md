---
title: Federation
description: Exchange approved documents with another Fact Spreader instance, and review what arrives.
---

Federation lets two independently operated Fact Spreader instances share documents. One
instance publishes documents it has approved; the other pulls them into its own editorial
queue. Nothing is pushed, and a peer never writes to your database. Each side decides what
it shares and what it accepts.

This page covers the operator and editor workflow: registering a peer, the two direction
flags, the trust cap, the approval mode and what a blocked peer means.

## Before you start

- Both operators agree on the relationship. Federation is a pull, so one side must allow
  the other to read its export surface and the other must enable pulling.
- Both instances are reachable over HTTPS at a stable public address. The signed request
  covers the public host, so a reverse proxy must preserve the `Host` header.
- Both servers keep their clock synchronised with NTP. A signed request older or newer than
  five minutes is rejected, and the peer shows `signature_expired`.
- You have a way to confirm the peer's key fingerprint out of band, such as a signed
  message or a phone call. Do not skip this on first contact.

## Register a peer

Open **Admin → Federation** and register the peer's base URL, for example
`https://peer.example.org`. The instance fetches the peer's public instance document,
checks that it speaks the federation protocol, and stores its identifier and published
keys.

Before you save, confirm the fingerprint through the second channel and enter it in
**Expected fingerprint**. Registration refuses a mismatch instead of trusting the wrong
host. After registration, the peer's fingerprint stays visible on its card for later
comparison.

Set the initial **trust cap** and **approval mode** (see below), and choose the direction
flags.

## Direction: serve and pull

Two flags describe the relationship:

| Flag | Meaning |
| --- | --- |
| **Pull from this peer** | your instance syncs documents from the peer |
| **Let this peer pull from us** | the peer may sync documents from your instance |

A working relationship needs **serve on one side and pull on the other**. Registering a
peer alone transfers nothing, because both sides must agree. Serving is off by default.

A peer that pulls sees only documents you have approved and that your redistribution
setting allows it to receive. It never sees claims, reports, users, usage data or private
keys. Documents whose role is interpretation are also excluded by default. An export
request can set `include_interpretations=true` to include them; the setting is per
request and is not stored on the peer. Switching it on later starts from the current
cursor and does not replay earlier interpretation changes.

## The trust cap

The peer declares a source grade for each document. Your **trust cap** is the best grade
that peer may contribute. The effective grade is the worse of the two: a peer that declares
an A-grade document while your cap is B arrives as B.

The queue shows both grades and the stored basis (`peer_declared`, the declared grade, the
cap and the peer). A new peer starts at B, so it cannot contribute A-grade evidence until
an editor raises the cap deliberately. The cap is independent of the gate minimum. Raising
the cap later does not change documents you have already approved.

## Approval mode

Each peer has one of two policies:

- **Review each document** (default): imported documents wait in the editorial queue like
  local submissions. An editor approves or rejects each one.
- **Adopt peer approvals**: a document with content is approved when it arrives, indexed,
  and recorded with the method `peer_adoption`, the editor who set the policy and the
  peer's approval. It still shows in the queue and in the audit log.

Adoption is an explicit editorial policy for that peer, not an automatic default. Turning
it on needs `documents:review` or `federation:manage`, a note and a typed confirmation, and
the change is audited. It does not apply when:

- four-eyes approval is on for the instance;
- the bundle is metadata only and has no text;
- the document duplicates one you already hold;
- the effective grade is below the adoption floor: grade `B`, or the gate minimum if that
  is stricter. Adoption keeps its own floor, so lowering the gate minimum below `B` does
  not auto-admit peer documents.

If you turn four-eyes on later, adoption is suspended with a warning on the peer card;
nothing is approved retroactively. It resumes when four-eyes is turned off.

Adoption never overrides a local editorial decision: a document you rejected or withdrew
returns to the queue for a human instead of being re-approved, and a document whose import
carries the injection warning is not adopted. A peer summary that does not fit the summary
schema is ignored (the document still arrives), and an invalid origin identifier skips only
that document instead of blocking the sync.

## What arrives

An imported document carries an **origin badge** in the queue, the peer's approval date,
the declared and effective grades, and the peer's policy. Its provenance keeps the origin
instance and document, so a report that cites it shows where it came from.

When the peer shares text, the mode depends on its redistribution setting:

| Peer setting | What you receive |
| --- | --- |
| metadata only | the metadata, no text; the document can be rejected or deleted, never approved |
| excerpts only | one contiguous excerpt within 1,500 characters and 10 % of the document, plus a summary |
| full text | the full Markdown, plus a summary |

Your instance may accept less than the peer offers, never more. A `FEDERATION_MAX_IMPORT_REDISTRIBUTION` setting can cap imports at metadata only or excerpts only. The value is stored on each imported document and shown in the queue.

An editor can change the redistribution of an approved document in the editorial queue, with a recorded reason. A change applies to future exports; copies a peer already received cannot be recalled. An imported document can be narrowed this way but never widened.

A **peer description** (the generated summary) is shown as a labelled description. It is
never a quotation, never document text and never evidence. The document text below it is
what becomes citable after approval and indexing.

Registration refuses a peer that publishes your own instance identifier, and it refuses to
reuse the identifier of a deleted peer while documents imported from it still exist. Both
would let a peer address your locally authored documents. Remove the old peer's imported
documents first if you deliberately want to reuse its identifier.

A peer withdrawal arrives as a tombstone and withdraws the imported document through the
normal path: indexed content leaves the corpus, affected claims are re-checked and the
provenance stays. A change to interpretation is exported as such a withdrawal for
default peers. Removing a peer does not delete the documents it delivered; withdraw them
normally if you want them gone.

## Verify, sync and block

**Verify identity** re-reads the peer's instance document. If the instance identifier
changed, or a key that was active disappears without a rotation entry, the peer is blocked
with `peer_identity_changed`, an audit entry is written and its card shows the reason.
Blocking stops future pulls; imported documents stay. A key that was published as retired is
never made active again by a later refresh, and a failed key refresh keeps the block: the
peer has to be re-registered by an operator. A sync that is running when you block the peer
stops before its next page instead of importing the rest.

A blocked peer is not unblocked automatically. Check with the peer operator what happened,
confirm the new fingerprint, remove the registration and register the peer again. The new
registration starts a fresh walk; imported documents are matched by origin, so nothing is
duplicated.

**Sync now** queues an immediate sync, and the worker otherwise syncs every 15 minutes
(`FEDERATION_SYNC_INTERVAL_MINUTES`). Both pull evidence documents only. An operator who
wants interpretation documents for one run can call
`POST /api/federation/peers/{id}/sync?include_interpretations=true` (or pass
`include_interpretations=True` to `enqueue_sync`): the job then requests and fetches
interpretations from that peer too. This flag applies to that run only and is never
stored on the peer. Starting from the current cursor, interpretation changes skipped
earlier are not replayed (§17.4 of the protocol); a document that was withdrawn on your
instance by the peer's evidence-to-interpretation role change returns to the local review
queue when the following interpretation change is pulled. A failing peer shows its last error and a consecutive
failure count; the imported documents already held are unaffected. If fetching one bundle
fails with a temporary error, that document stays before the cursor and the next sync
retries it; a document is not lost because the peer answered `503` once. After five consecutive
failures the peer's circuit breaker pauses outbound calls for five minutes (`circuit_open`),
then allows one attempt. A peer answers `429 rate_limited` when you exceed its limit; the
sync client honours `Retry-After` and retries twice more on server errors or timeouts.

## Rotate your signing key

Open **Admin → Federation → Signing keys** and tick the confirmation, then choose **Rotate
key**. The instance creates a new active key immediately and keeps the previous key
published for 24 hours, so peers can still verify requests signed just before the change.
A peer that has not refreshed its copy re-reads your instance document on the first request
with the new key and accepts it only if the previous key is still published. After the
24-hour overlap the old key is rejected with `signature_unknown_key`. Rotate during a quiet
period and tell the peer operator.

## A peer on a private network

A peer base URL must use HTTPS, and the host must resolve to a public address. Private,
loopback, link-local and cloud-metadata addresses are refused by default. If both instances
run on one LAN, add the peer's exact CIDR to `FEDERATION_ALLOWED_PRIVATE_CIDRS` (comma
separated, empty by default). The allowlist is not a general bypass: it admits only the
CIDRs you name. Redirects are never followed, so the registered address must answer
directly.

## Troubleshooting

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `signature_expired` | the clocks differ by more than five minutes | check NTP on both hosts |
| `peer_unavailable` | the peer is down or its address changed | check the base URL and the peer's health |
| `export_disabled` | the peer has not enabled **serve** for you | ask the peer operator to enable it |
| `peer_blocked` | the identity changed or the peer was blocked | verify the fingerprint and re-register |
| nothing new for days | the peer has no approved documents, or shares metadata only | check the peer's approved count and redistribution |
| a document is metadata only | the peer's redistribution is `metadata_only` | ask the peer to share text if the licence allows it |

## Security notes

Every request between instances is signed with Ed25519, so a proxy cannot impersonate a
peer. The private key never leaves the instance and is encrypted at rest. Requests carry a
short validity window and a one-time nonce. Your instance never re-exports a document it
received, and a summary is never used as evidence.
