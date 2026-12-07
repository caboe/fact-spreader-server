# Federation local acceptance for 0.2.0

**Result:** passed on 2026-12-07 as a documented deviation from the two-host gate. Both
instances ran on the development machine, each as its own Compose project with its own
Postgres, Redis, LightRAG, backend, workers and signing key, and each was exposed over a
public HTTPS Cloudflare quick tunnel. The production VPS was not touched: no candidate
image, test document, peer, API key or instance key reached it.

**Candidate:** `0.2.0`, commit `29c43c3`, image
`ghcr.io/caboe/fact-spreader-server/backend:0.2.0` built from that commit. The gate found one
bug; the image was rebuilt after the fix and the withdrawal path was repeated on the final
image (step 6 below).

**Why this deviation:** the operator wanted the VPS to stay clean for production. The
two-host check in `docs/FEDERATION_LIVE_CHECK.md` normally runs on two hosts with public
HTTPS. This run preserved the two independent stacks, two databases, two key pairs, real
HTTP, public TLS/DNS and the real worker, but used one physical host and one clock. The
operator accepted that limitation explicitly; see `DECISIONS.md` D116. This report is the
0.2.0 release record.

## Environment

| | Instance A | Instance B |
| --- | --- | --- |
| Compose project | `fs-fed-a` | `fs-fed-b` |
| Public URL (quick tunnel) | `https://placement-passes-weekends-lime.trycloudflare.com` | `https://assigned-appointments-architectural-quotes.trycloudflare.com` |
| Backend (loopback) | `127.0.0.1:18003` | `127.0.0.1:18001` |
| Local UI | `https://localhost:18446` | `https://localhost:18444` |
| Instance id | `inst_01M986RENZC5EP9CW4K7WW67MH` | `inst_01M986RFFVFSQYFR42E838J4BK` |
| Active key after rotation | `key_01M9876GQD3130094TY5TYPFH5` | `key_01M986RFHCH52DAXAERNF0DXTS` |
| Active fingerprint after rotation | `8974zg6PUu1S9ZxNc1yaYQ2c1P83F6ZG6j6xQTFKtNc` | `_5k8zS3MOoRZ4nAXJnbEf2fHze00vaYJRKsrPj6ChC4` |
| Peer record for the other instance | B: `peer_01M986TVFM1DVDM9N3TGM5B3QW` | A: `peer_01M986TWD8971H1PR6KQ50P7C1` |

Both instances were bootstrapped from the development `.env`; the bootstrap assigned the
optional `fs-summary` role to the chat model. Chat calls went to the configured provider;
embeddings went to the host's Ollama `bge-m3`. The local UIs used Caddy's internal
certificate; the federation path used the public tunnel URLs above. The tunnels are
ephemeral and are not part of the deployment.

### Setup notes that mattered

- `PUBLIC_BASE_URL` must be the instance's **public** origin. The verifier checks the
  `@authority` against it. With the shared development value `http://127.0.0.1:8000` the
  first sync returned `signature_invalid`; after setting each instance's tunnel URL and
  restarting backend and worker, the signed sync succeeded. This is set per instance in the
  Compose override.
- The two fresh stacks used the built `0.2.0` image with `--no-build`. They did not reuse
  the development stack: that stack holds 657 indexed documents and would have exported all
  of them to a new peer.
- The two projects used disjoint host ports (15433/15434/15435, 16380/16381/16382,
  18001/18002/18003, 18444/18445/18446, 19622/19623/19624) and their own named volumes.

## Checks

### 1. Fingerprints and registration

The active public keys were read from each `/v1/instance` document and hashed as the
operator console does (base64url-decode, SHA-256, base64url without padding). The
fingerprints were compared before registration:

- B: `_5k8zS3MOoRZ4nAXJnbEf2fHze00vaYJRKsrPj6ChC4`
- A: `m0Rxv8RcpVVl1vFYgDnfea0DAX0tCEro9ZH4_3Oumnk` (before rotation)

A registered B with that expected fingerprint, `trust_cap=B`, `approval_mode=review`,
`pull=true`, `serve=false`. B registered A with A's fingerprint, `trust_cap=B`,
`approval_mode=review`, `pull=false`, `serve=true`. Both registrations returned `active`,
and both cards displayed the expected fingerprint. For the reverse direction, A's peer B
was patched to `serve=true` and B's peer A to `pull=true`.

### 2. Full text A ← B

B submitted `doc_01M986WTYY8M05VCC6J3SXQF0K` (title "Local acceptance B document"),
approved it at `2026-12-07T12:15:53.032798Z` with `redistribution=full_text` and source
quality A, and the worker indexed it. A synced to cursor 1 and imported
`doc_01M986Y04GDXWAA0DM9C2PG5CC`:

- `state=ready`, `origin_instance_id=inst_01M986RFFVFSQYFR42E838J4BK`,
  `origin_version=1`, `peer_approved_at=2026-12-07T12:15:53.032798Z`
- `source_quality=B` with `source_quality_basis={"source":"peer_declared",
  "declared_grade":"A","trust_cap":"B","peer_instance_id":...}`
- `approval=null` before local review; warning `summary_unavailable` (the optional summary
  model was not reached on this first import; not a gate row)
- A approved it locally with source quality B at `2026-12-07T12:16:30.541542Z`; the import
  reached `indexed`.

### 3. Metadata-only refusal

B submitted and approved `doc_01M986YRAXW74AXSWXHBCJ1BTB` with
`redistribution=metadata_only`. A synced to cursor 2 and imported
`doc_01M986ZA6NDRPZ0KHJCPN1FKTX` in state `received`, with warning
`federation_no_content`. Approving it returned:

```
HTTP 409
{"code":"no_content","detail":"The document has no text to approve; it arrived as metadata only."}
```

### 4. Reverse direction B ← A

A submitted `doc_01M987501G19QAG7W9WS5A5X6D` (title "Local acceptance A document"),
approved it at `2026-12-07T12:20:11.326258Z`, and indexed it. B synced and imported
`doc_01M9875PDX33MRQ5JP0DJJZMJG` with the origin A, `origin_version=1`, declared grade A,
effective grade B and a peer summary. B approved it at `2026-12-07T12:20:40.258445Z`; the
import reached `indexed`.

### 5. Peer adoption

On A, B's peer record was switched to `auto` at `2026-12-07T12:17:15.189113Z` by A's admin
(`approval_mode_by=usr_01M986REP02KVWK46G44N3AKRX`). B approved
`doc_01M986ZQ7QN6HSKKE809BNB5BQ` at `2026-12-07T12:17:18.481045Z`; A synced and auto-adopted
the import `doc_01M9870AZQAK7KJ232DJX65J1F`:

- `state=indexed` after adoption
- `approval.method=peer_adoption`
- `approval.approved_by=usr_01M986REP02KVWK46G44N3AKRX` (the acting editor who enabled the
  policy)
- `approval.peer_instance_id=inst_01M986RFFVFSQYFR42E838J4BK`
- `peer_approved_at=2026-12-07T12:17:18.481045Z`

### 6. Withdrawal

B withdrew `doc_01M986ZQ7QN6HSKKE809BNB5BQ`; A's first sync of that tombstone failed with
`index_removal_unavailable` because the worker had called the sync without a LightRAG
client. The fix is commit `29c43c3` (worker passes the client; unit test
`backend/tests/unit/test_worker_federation.py`). After rebuilding and restarting, A synced
to cursor 4 and the import `doc_01M9870AZQAK7KJ232DJX65J1F` became `withdrawn`, with the
origin fields and peer approval kept.

The path was repeated on the final image: B's `doc_01M987BZSARDCX91ZJZ6656ZCV` was
imported by A as `doc_01M987CXV9XQJS3YCDDS6FHE7V`, indexed, then withdrawn on B and synced
by A to cursor 6. The import became `withdrawn` with the origin kept and no error.

### 7. Rotation and overlap

A rotated its key at `2026-12-07T12:21:00.781148Z`:

- old `key_01M986REQWN03K1WY4S3HYGE9G`, `retired_at=2026-12-08T12:21:00.781148Z`
- new `key_01M9876GQD3130094TY5TYPFH5`, active
- both keys published in `/v1/instance`

B refreshed A's key set on the next signed request and stored both keys. A request signed
with the **old** key to B's `/v1/federation/manifest` returned `200` inside the overlap
window. The final syncs from both sides were clean (`last_error=null`).

### 8. Spend

Estimated provider spend for the month at the end of the run:

- A: `$0.015828`
- B: `$0.021411`
- total: `$0.037239`

This is below the approved USD 1.00 check budget and far below the USD 2.00 hard stop.

### 9. Gate acceptance

The two-host prerequisite is not literally met. The operator accepted this local
two-instance run as the 0.2.0 gate on 2026-12-07, on the condition that the deviation is
recorded (D116 and this report). The production VPS remains empty until the release tag.

## What this covers and what it does not

Covered: two independent application stacks, two databases, two Redis instances, two
LightRAG instances, two worker pools, two Ed25519 identities, signed requests over public
HTTPS, DNS and TLS verification, registration with fingerprints, pull/serve flags, review
and auto approval, full text and metadata-only modes, summaries, tombstones, cursor
progress, key rotation with the 24-hour overlap, and independent spend accounting.

Not covered: two physical hosts, independent clocks/NTP (both used the host clock), an
independent firewall or network path, a host-level restart, and a production-like VPS
deployment. TLS terminated at Cloudflare; the last hop to the local backend was HTTP on the
loopback interface, as with a normal quick tunnel. The local Caddy UIs used an internal
certificate and were not part of the federation checks.

## Verification evidence

- `make verify-fast`: 221 unit tests passed (144 deselected), OpenAPI current.
- `backend/tests/unit/test_worker_federation.py`: regression test for the withdrawal bug.
- Both public `/v1/instance` documents reported `protocol_version=fcp-fed/1` and at least
  one key; both `/healthz` endpoints reported version `0.2.0`.
- Final no-op syncs: A `last_error=null`, cursor 6; B `last_error=null`, cursor 1.
- The final image was rebuilt from `29c43c3` after the fix; the final-image withdrawal in
  step 6 was run against it.

## Cleanup

The two public tunnels were stopped after the acceptance; the two Compose projects remain
running on loopback for local inspection. To remove them:

```bash
docker compose -p fs-fed-a -f docker-compose.yml -f .local/fed-a.compose.yml down -v
docker compose -p fs-fed-b -f docker-compose.yml -f .local/fed-b.compose.yml down -v
```

Ollama was started for the embeddings and may still run as the desktop app; quit it from the
menu bar if you do not need it. The `.local/fed-acceptance/` directory contains the local
API keys and admin data; delete it after inspection. Do not copy any of it to the production
VPS.

## Next step

The candidate is not tagged. After the operator reviews this report, tag the release
commit (the tested code is `29c43c3`; this acceptance commit adds documentation), push it,
and let the release workflow publish the images. Install the production VPS from those
images with fresh volumes; it never receives the local test data or keys.
