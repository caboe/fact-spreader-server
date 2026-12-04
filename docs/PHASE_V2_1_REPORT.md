# Federation Phase 1 report — one signed pull, one imported document

Date: 2026-12-04. Every Phase 1 `[agent]` check ran; the `[human]` check is still open. No
model call was made and no spend was incurred: the phase calls no model by design.

## What was built

- **Instance identity.** `instance_signing_keys` with one active Ed25519 pair, created at
  first start (or by the setup wizard/bootstrap), the private seed encrypted with the
  provider-key key, and the public key published in `GET /v1/instance` under
  `federation.keys` with `kid`, `created_at` and `retired_at` (PROTOCOL §17.2).
- **Signed peer requests.** RFC 9421 over `@method`, `@authority`, `@path`, `@query`; the
  verifier rebuilds the base from the header's verbatim `@signature-params` and compares
  `@authority` with `PUBLIC_BASE_URL`. `created` is limited to ±300 s, nonces live 600 s in
  Redis, and an unavailable Redis is a `503` (PROTOCOL §17.3).
- **Peer registry.** `POST /api/federation/peers` fetches `/v1/instance`, checks the
  `fcp-fed/1` major, verifies the optional `expected_fingerprint`, and stores the
  `instance_id`, base URL, flags and every published key. `GET`, `PATCH`, `verify`, `sync`
  and `DELETE` are in place with `federation:manage`; `trust_cap` and `approval_mode` are
  also settable by `documents:review`, and a device token can never carry
  `federation:manage` (PROTOCOL §17.5).
- **Export surface.** Signed `GET /v1/federation/manifest`, `/changes` and
  `/documents/{id}`, gated on the caller's `serve` flag. The change feed is append-only; a
  transaction-scoped advisory lock makes `seq` order equal commit order. Cursors are
  HMAC-bound to the caller and reject forgery or a position beyond the head (PROTOCOL
  §17.4, D107).
- **Import.** The `federation_sync` job walks one peer from its stored cursor and imports
  `metadata_only` bundles into the local queue as state `received`, with origin instance,
  origin version, `via_instance_id`, the peer approval time, the peer's summary, the
  declared-vs-effective grade basis and a `federation_no_content` warning. Approving such a
  document is `409 no_content`; rejecting or deleting it is allowed (PROTOCOL §17.6, D108).
- **Schema.** One additive migration: five nullable document columns, four tables, an
  `origin_version = version` backfill and a seed of the change log for existing exportable
  documents. No content was rewritten.

## What ran

| Check | Result |
| --- | --- |
| `make federation-check` (two apps, two databases, injected transport) | 6 passed |
| Unit tests for signatures, nonces, cursors, excerpt selection and the trust cap | 17 passed |
| `make test-integration` without the federation marker | 109 passed |
| Permission matrix over the new routes | 8 passed; all six `/api/federation` routes named, and a device token requesting `federation:manage` is `422` |
| Migration backfill and change-log ordering | 2 passed; `origin_version` 3 survived, only the local approved document was seeded |
| `make verify` (exit 0) | fmt, lint, mypy, 195 unit, 109 integration, 6 federation, migrate-check, OpenAPI, compose, web and site checks |
| `make site-check` | 127 and 157 internal links resolve |

The two-instance test proves the end-to-end path: A registers B for `pull`, B registers A
for `serve`, A syncs B's one `metadata_only` document, the document appears in A's queue
with origin, peer approval time and the no-content warning, approval returns `409 no_content`,
and a second sync imports nothing twice at the same cursor. The same test rejects unsigned
requests to all three export endpoints with `signature_invalid`, and rejects a wrong key,
unknown `kid`, stale `created`, replayed nonce, missing component, wrong authority and an
unavailable replay store with the codes of PROTOCOL §17.8.

## Deliberately not in this phase

Phases 2–3 keep the text modes, summaries, tombstones, licence narrowing, version upgrades,
duplicate handling, `approval_mode = auto`, four-eyes interaction and the UI. The Phase 1
importer stops with a visible error rather than mis-importing a bundle whose mode or version
it does not handle yet; the cursor does not advance past it. `make federation-check` covers
only `metadata_only`, as the approved plan states.

## Captured evidence

The harness's actual output on 2026-12-04, taken from the run that asserts the fields below
(ids abbreviated, one warning each):

```json
{
  "base_url": "http://b.test",
  "instance_id": "inst_01M90V02AGWBK90QJAERKE3WT1",
  "name": "Fact Spreader",
  "status": "active",
  "trust_cap": "B",
  "approval_mode": "review",
  "pull": true,
  "serve": false,
  "fingerprint": "pYBFgZNuxDJckSoWsO2n2cmyJqI2XF68Ofr-02Ah8uc",
  "keys": [{"kid": "key_01M90V02BR2WD7ZFG015DGSK32", "retired_at": null}],
  "last_sync_at": null,
  "cursor_position": null
}
```

```json
{
  "title": "Peer report",
  "publisher": "Peer Press",
  "source_quality": "B",
  "source_quality_basis": {
    "source": "peer_declared",
    "declared_grade": "A",
    "trust_cap": "B",
    "peer_instance_id": "inst_01M90V02AGWBK90QJAERKE3WT1"
  },
  "license": "CC-BY-4.0",
  "redistribution": "metadata_only",
  "origin_instance_id": "inst_01M90V02AGWBK90QJAERKE3WT1",
  "origin_document_id": "doc_01M90VZT4Y470JWQWE20C844VM",
  "origin_version": 1,
  "via_instance_id": "inst_01M90V02AGWBK90QJAERKE3WT1",
  "peer_approved_at": "2026-12-04T15:32:57.118859Z",
  "peer_summary": null,
  "state": "received",
  "size_bytes": 0,
  "warnings": [{"code": "federation_no_content", "message": "The peer shares metadata only; there is no text to approve or index."}],
  "submitted_by": null,
  "approval": null,
  "figures": []
}
```

The peer shows `pull: true` and `serve: false` because A is the pulling side; B's mirror
record (asserted in the same test) has `serve: true` and `pull: false`. The queue entry has
no version, no text, no submitter and no local approval; the effective grade is `B` although
the peer declared `A`, and the origin approval time is exposed while the local approval is
still `null`. Approving it through `POST /v1/documents/{id}/approve` returned
`409 no_content`.

## Human check

Open. The reviewer looks at the two-instance output and the queue entry, and accepts that
the pull direction, the `pull`/`serve` flags and the metadata-only behaviour match the
intent.
