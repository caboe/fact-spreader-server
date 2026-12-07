# Federation Phase 4 report — hardening, operations and the release gate

Date: 2026-12-04. Every Phase 4 `[agent]` check ran. The live two-host check that is the
release gate was open at the time: this environment is one host. No live model call was made
and no spend was incurred; the evaluation ran in recorded mode and Schemathesis only reads
the public API.

> **Update 2026-12-07:** the 0.2.0 gate was accepted as a local two-instance run on one host
> with two public HTTPS tunnels; see `docs/FEDERATION_LOCAL_ACCEPTANCE.md` and D116. The
> two-host check remains the default for later releases. The candidate is still untagged.

## What was built

- **Key rotation.** `GET /api/federation/keys` lists the instance keys and
  `POST /api/federation/keys/rotate` creates a new active key, gives the previous key a
  `retired_at` 24 hours in the future and audits the rotation. The federation page shows the
  keys with fingerprints and requires a confirmation before rotating. A peer that receives a
  request with an unknown `kid` re-reads that instance's document once, accepts the new key
  set only when the previously active keys are still published or carry a `retired_at`,
  stores it and verifies the request. A retired key is `401 signature_unknown_key` after the
  overlap; an invalid key set blocks the peer with `peer_identity_changed`.
- **Rate limiting.** Each peer is limited to 300 requests per minute on the export surface;
  a refused request is `429 rate_limited` with `Retry-After`. The limiter is Redis-backed and
  fails open if Redis is unavailable, because it protects capacity, not authentication.
- **Retries and circuit breaker.** The sync client retries three times with exponential
  backoff and jitter on `5xx`, timeout and connection errors, and honours `Retry-After` for
  `429`; other `4xx` responses are final. Five consecutive failures open a per-peer circuit
  breaker for five minutes, then allow one half-open attempt. A failing peer leaves its last
  error and failure count on the peer record and never a partial document.
- **Outbound address guard.** A peer URL must be HTTPS; its host is resolved once and the
  request is sent to the checked address with the public `Host` header and TLS SNI. Private,
  loopback, link-local and metadata addresses are refused unless an exact CIDR is listed in
  `FEDERATION_ALLOWED_PRIVATE_CIDRS`; redirects are never followed.
- **Blocked-peer notification.** A blocked peer is reported on the federation card with the
  reason and by a banner in the editorial queue, and the block writes an audit entry. V2 has
  no e-mail channel; the in-app banner and the audit row are the editor notification.
- **Contract fix.** `GET /v1/config/audit/export` documents `text/csv` as well as JSON,
  which Schemathesis had reported as an undocumented content type.
- **Peer-document validation.** A published key list with a missing or duplicate key id is
  rejected before any key row is written, and an IPv6 base URL keeps its brackets in the
  stored URL and the signed `Host` header.

## What ran

| Check | Result |
| --- | --- |
| `make federation-check` | 35 passed (23 two-instance, 8 summary, 2 change-log/migration, 2 identity) |
| Unit suite | 215 passed (including 15 federation client/net/peer tests) |
| Integration suite without the federation marker | 109 passed |
| `make eval-recorded` | reproduces the committed baseline (accuracy 0.640, macro-F1 0.625, no live call) |
| `make schemathesis` | **408 / 408 checks passed, 47 operations**, against the live stack |
| `make migrate-check` | up/down/up and drift check passed, including the new peer-actor migration |
| `make compose-check` | pinned images, no Docker socket, no host network |
| `make site-check` | 183 internal links in 10 pages resolve |
| Full Playwright suite | 35 passed, 12 skipped (live/TOTP); the federation tests include the rotation flow and the blocked-peer banner |

The live stack was rebuilt with the working tree (`backend` and `worker`, image tag 0.1.1)
on the existing database. The entrypoint applied the three v2 migrations without error,
`GET /v1/instance` answered with `fcp-fed/1` and one key, and an unsigned
`GET /v1/federation/manifest` answered `401 signature_invalid`. Schemathesis exercised the
three new `/v1/federation` operations through that surface; the two-instance harness covers
the signed happy path and asserts the unsigned `401` for all three.

## Release gate

The plan's release gate is a human live check on **two hosts**: confirm the fingerprint out
of band, import one document each way, exercise `review` and `auto`, and accept the result
inside the approved budget (USD 1.00, hard stop USD 2.00). This environment provides one
host, so that check is not run and the release is not tagged. The exact commands and the
acceptance table are in `docs/FEDERATION_LIVE_CHECK.md`. The project's own stack stays a
single instance (D101). The two-instance harness remains the automated evidence.

## Release candidate

`VERSION`, the package metadata, Compose and the OpenAPI document are at 0.2.0, and
`CHANGELOG.md` has the 0.2.0 section. `make release-check` passes for 0.2.0 and reports
"not tagged". The exact two-host commands and the acceptance table are in
`docs/FEDERATION_LIVE_CHECK.md`; nothing is tagged until that table is accepted.

## Human check

Resolved for 0.2.0: the operator accepted a local two-instance demonstration on
2026-12-07 (one host, public HTTPS via two tunnels; see
`docs/FEDERATION_LOCAL_ACCEPTANCE.md`). The two-host acceptance remains the default for
later releases. The tag is still pending operator review.
