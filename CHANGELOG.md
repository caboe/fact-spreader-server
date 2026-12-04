# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html). The release workflow publishes
the section whose version matches the tagged `VERSION` (`docs/RELEASING.md`).

## [Unreleased]

### Added

- Federation (v2) Phase 1: the instance Ed25519 identity published in `GET /v1/instance`,
  signed peer registration and verification, the signed export surface (manifest, change
  feed, document bundle), an append-only change log with HMAC cursors, and a
  `federation_sync` job that imports `metadata_only` documents into the review queue.
  `make federation-check` runs two instances against each other.
- Federation Phase 2: full-text and excerpt import with hash verification, receiver-side
  narrowing, generated summaries through the optional `fs-summary` role with a versioned
  cache, version upgrades that reset approval, and peer withdrawal tombstones that withdraw
  an imported document through the normal path.
- Federation Phase 3: the per-peer `approval_mode` with a recorded acting editor and
  four-eyes suspension, duplicate imports that stay visible without entering the corpus, the
  `/admin/federation` page for operators and editors, an origin filter and peer summary in
  the editorial queue, and the federation handbook page.
- Federation Phase 4: operator-triggered key rotation with a 24-hour overlap and peer
  self-healing, per-peer rate limiting, retries and a circuit breaker, the private-address
  guard with an exact CIDR allowlist, a blocked-peer alert in the editorial queue, and the
  CSV content type documented for the audit export.

## [0.1.1] - 2026-12-04

Documentation-only patch: no API, contract or schema change.

### Added

- Operator handbook page "Install on a Linux server": a released instance with Docker
  Compose, the production Caddyfile for a hostname or an IP address (Let's Encrypt
  shortlived or Caddy's internal CA), the Compose override that publishes 80/443 and keeps
  the Caddy state volumes, the setup wizard, a first check, backup/retention and a release
  update.

### Changed

- `docs/OPERATING.md` and `handbook/README.md` state that the handbook and the shipped
  Caddyfile are baked into the edge image. A changed page reaches a running instance only
  after the edge is rebuilt and its container recreated; the per-deployment Caddyfile is
  mounted from `/etc/fact-spreader/Caddyfile`, and `docker-compose.override.yml` stays out
  of Git.

[0.1.1]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.1.1

## [0.1.0] - 2026-12-01

First accepted release, covering phases 1–9. The public API is `fcp/1` and additive;
breaking changes need `/v2` or a new media type (`PROTOCOL.md` §16).

### Added

- Claim checks over the approved corpus: extraction with spans, retrieval, verification,
  audit of omissions and framing, a deterministic gate and overall verdict, citations and
  a rendered report. The verdict and the evidence set come from validated structured
  output, never from free text.
- Research with a cited, consistency-checked summary, targeted re-retrieval,
  contradiction and staleness handling, corpus gaps, and fast mode over a pgvector cache.
  Checked streaming sends the substance first and a checked narrative second.
- Document submission by file, URL and batch, editorial review, approval, worker indexing,
  withdrawal and duplicate linking; only explicitly approved documents reach LightRAG.
- Operator console: first-run wizard with mandatory TOTP for privileged permissions, user,
  key and role budgets, provider/model registry with encrypted keys, persona, publisher and
  methodology overrides, usage views and CSV audit export, retention aggregates.
- SvelteKit SPA in four languages, accessible check/report/archive/claim/chat flows, a PWA,
  the device-token connect flow for the browser extension, and the Caddy edge that serves
  the SPA and the handbook build.
- Offline and live evaluation runners with a labelled 25-case claim set and committed
  predictions, the Schemathesis read-only contract run, SSRF and upload tests, backup and
  clean-start acceptance, and the operating, security and extension handbook.

### Known limitations

- The real-browser extension test is deferred until the extension exists; the device-token
  connect flow is tested against the API and Playwright.
- Docling layout and OCR for scanned PDFs are a recorded follow-up, not part of this
  release.
- API-key, retention, four-eyes and backup settings UI is deferred where the backend
  surface does not exist yet; the API and CLI cover those operations.
- Images are published for `linux/amd64` only.

[0.1.0]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.1.0
