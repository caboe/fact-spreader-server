# Changelog

## [0.3.0] - 2026-12-07

Security release fixing the high and immediate findings of the 2026-12-07 audit
(`DECISIONS.md` D117–D130). Deployment steps: set `LIGHTRAG_AUTH_ACCOUNTS` and
`LIGHTRAG_TOKEN_SECRET` in `.env`, pull the LightRAG v1.5.8 image, run the migration and
rebuild; Caddy now caps request bodies.

### Security

- URL checks resolve the host once and connect to the checked address, refuse
  internationalised hostnames and re-pin every redirect, closing DNS-rebinding and IDNA
  SSRF bypasses.
- LightRAG v1.5.8 with mandatory authentication, a `/health`-only whitelist and no
  published port; retrieved chunks are accepted only when their exact source reference
  resolves to the current approved version and their text is part of it.
- TOTP setup/confirm/disable require a browser session and password re-authentication; a
  new secret is staged until confirmed; login codes are single-use and recovery codes are
  128-bit. `POST /v1/users/{id}/totp/reset` recovers a lost factor.
- `devices:manage` is operator-only again; users see only their own devices, and a device
  token minted by a key is bound to it.
- Login, TOTP and setup are rate-limited; unknown accounts no longer answer faster.
- Index jobs re-verify approval and version, and reject/withdraw/upgrade/tombstone cancel
  queued index jobs.
- Federation refuses a peer claiming the local instance id and binds imported documents to
  the peer row; `documents` has a unique origin constraint.
- Request bodies are capped by Caddy and by the ASGI app; URL fetches stream with a
  decoded-byte cap; PDF pages and DOCX/ZIP expansion are bounded.
- Pillow 13 with an explicit PNG/JPEG/WEBP/GIF allowlist and a pixel cap.
- The archive redacts URL, file name and author without `quality:read` and publishes
  nothing of a blocked input; retention also clears those fields.
- A provider key never follows a `base_url` change, external providers need https, and
  provider changes are audited; `is_local` changes propagate to the provider's models.
- Stored document URLs must be absolute http(s), and the SPA only links such URLs.
- Delimiter tags and `[E#]` tokens are neutralised in prompt copies; injection-flagged
  results stay out of the shared semantic cache.

### Changed

- Compose uses separate edge and internal networks, a non-published LightRAG port and
  container memory/capability hardening.
- The connect-plugin page and nav are available to every signed-in user; the device list is
  scoped by ownership.
- The TOTP setup page asks for the account password (and the current code when replacing an
  active factor).

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html). The release workflow publishes
the section whose version matches the tagged `VERSION` (`docs/RELEASING.md`).

## [0.2.1] - 2026-12-07

Patch release: the federation admin page shipped without its panel and form styles, and
the Linux install page now explains how a deployment checkout and its image tag relate.

### Fixed

- `/admin/federation` defined only its peer cards in the route style block, so the
  register form, the signing-key panel and the hint and error text were transparent,
  borderless and unspaced. The page now defines the panel, hint, label, input, select,
  checkbox, button, details and separator rules like the other admin pages, stacks the
  form below 720 px and wraps long key fingerprints. An e2e test checks the computed
  panel and input styles.

### Changed

- The "Install on a Linux server" handbook page says that the checkout, `APP_VERSION`
  and image tag must name the same release, that fetching tags does not switch the
  checkout and that a released instance upgrades with `pull` and `up --no-build`. The
  named volumes survive an upgrade; migrations are forward-only, and a change to an
  immutable corpus model still needs an explicit re-index.

## [0.2.0] - 2026-12-07

Federation (v2): two independently operated instances exchange editorially approved
documents by pull, with signed requests and a local approval decision for every import.
This release adds the instance Ed25519 identity and key publication, peer registration and
verification, the signed export surface (manifest, change feed, document bundle), an
append-only change log with HMAC cursors, the `federation_sync` worker job, the three
content modes (metadata only, excerpt, full text) with hash verification, generated
summaries through the optional `fs-summary` role, withdrawal tombstones, per-peer
`approval_mode` (`review`/`auto`), the trust cap, duplicate handling, key rotation with a
24-hour overlap, per-peer rate limiting and a circuit breaker, the private-address guard
with an exact CIDR allowlist, the `/admin/federation` page, the editorial origin badge and
peer description, and the federation handbook page.

`make federation-check` runs two in-process instances against each other. The live
two-host check is the release gate described in `docs/FEDERATION_LIVE_CHECK.md`.

### Fixed

- `GET /v1/config/audit/export` documents `text/csv` in addition to JSON, so a contract
  checker no longer reports the CSV response as undocumented.
- A `federation_sync` job now receives the worker's LightRAG client. Withdrawing an import
  that was already indexed removes its corpus entry instead of retrying
  `index_removal_unavailable` forever; the live gate found the missing argument.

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

[0.2.1]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.2.1
[0.2.0]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.2.0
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
