# Security

This document describes the threat model, the controls this stack implements and how to
check them. It does not claim completeness; the limitations are listed at the end. The
2026-12-07 audit and its retest are recorded in `DECISIONS.md` D117–D133; the retest's
accepted/deferred list is D133.

## Threats and controls

| Threat | Control | Evidence |
| --- | --- | --- |
| Prompt injection in a claim, document, URL, figure description or plugin text | Untrusted text is wrapped as data; delimiter tags (case-insensitive and whitespace variants), candidate-style `[E#]`/full-width tokens, moderation input, candidate passages/titles and the judge narrative are neutralised in the prompt copy; extraction and verification use schema-validated output; retrieved text is never executed as instructions; document warnings flag suspected injection; a result whose moderation carries the injection category never enters the shared semantic cache | `test_extraction`, `test_verification`, `test_upload_security`, prompt-safety unit tests, `tests/fixtures/corpus/crime-injection-document.md`, `claim-028`/`claim-048` |
| A model invents evidence IDs or verdicts | Verdicts and evidence links come from strict structured output and are checked against the retrieved evidence set; the overall verdict, gate and contradictions are pure code; a retrieved chunk is evidence only if its exact source reference resolves to the current approved version and its text is part of that version | verification tests, `backend/app/pipeline/verification.py`, `app/services/gate.py`, source-reference tests |
| SSRF through a submitted URL | The host is resolved once, every answer is checked, and the connection goes to the checked IP with the public Host/SNI; IDN hostnames that could encode differently are refused; IPv4-embedding IPv6 ranges (NAT64/6to4) are refused; every redirect is re-checked and re-pinned; `trust_env=False`; only one gzip/deflate layer is decoded under a hard cap and a total deadline; the breaker is keyed by public host, not the pinned IP | `test_ssrf` (private answers, mixed answers, pinned connection, IDN, redirects, embedded IPv4), `test_security_hardening` (stacked encoding, gzip bomb), `docs/EVALUATION.md` security cases |
| ZIP traversal, symlinks, bombs and oversized uploads | ZIP entries are sanitised before parsing; absolute/traversal/symlink/oversized entries are skipped and reported; per-file and total limits; DOCX declared-expansion and ratio caps; PDF page cap | `test_upload_security`, `test_security_hardening` |
| File type confusion | Image signatures are checked before decoding and win over the extension; images are opened with an explicit PNG/JPEG/WEBP/GIF allowlist and Pillow's pixel cap; a PDF magic header is parsed as PDF | `test_upload_security`, `test_security_hardening` |
| Secret leakage | API keys and device tokens are stored hashed and shown once; provider keys are encrypted with `APP_SECRET_KEY`; a provider key is cleared when its base URL changes; secrets are never logged; Caddy strips `/internal` and `/metrics`; backups are owner-only | key/secret tests, provider-key tests, Caddyfile, `scripts/backup.sh` |
| Privilege escalation | Permissions are enforced server-side on every protected route; API keys and device tokens can never exceed their owner; a device token is bound to the key that minted it and dies with it; TOTP is required for privileged permissions; credential changes need a session plus password re-authentication | permission matrix, `test_permissions.py`, `test_auth.py`, TOTP tests |
| Account takeover through the second factor | TOTP setup/confirm is session-only; a new secret is staged until confirmed; login codes are single-use; recovery codes are 128-bit and single-use; `users:manage` can reset a lost factor; legacy TOTP changes are audited | `test_auth.py` (device/API-key refusal, old factor stays valid, replay) |
| Brute force and user enumeration | Login, TOTP and setup are rate-limited; only failed logins consume the per-email budget, so junk requests cannot lock a correct password out; unknown accounts spend the same Argon2 work off the event loop; the setup-token compare is constant-time and byte-safe | `test_auth.py`, `test_setup.py` |
| CSRF and session fixation | Session cookie is HttpOnly and SameSite=Lax; state-changing `/api` requests need the CSRF token; login rotates to a fresh session; TOTP is checked on privileged login | auth tests, `X-CSRF-Token` in the client |
| Moderation evasion or classifier failure | Check inputs are flagged, not blocked, except `sexual_minors` which has a deterministic floor and is never configurable; an unavailable or unparseable classifier fails closed; a blocked input is not published in the archive | moderation tests, `claim` moderation set, archive redaction test |
| Provider or network outage | Every outbound call has a timeout, retries and a circuit breaker (shared per origin; URL fetches keyed by public host); an open breaker maps to a client-visible 503 instead of a 500; a failed moderation or retrieval fails closed instead of returning an unchecked answer | transport tests, fail-closed tests, `test_ssrf` breaker tests, `test_security_hardening` |
| Resource exhaustion | Request bodies are capped at Caddy and again in `BodyLimitMiddleware`; the large caps apply only to the exact upload routes (2 MB elsewhere); text, file, batch and budget limits are enforced; URL fetches stream one encoding layer under a decoded-byte cap; PDF pages, DOCX/ZIP real expansion (not declared sizes), OCR render pixels and batch estimates are bounded; containers have memory and process limits | `test_security_hardening`, `test_limits`, `test_upload_security`, compose |
| Data exfiltration through usage or archive views | Usage shows counts and costs only, never claim text; the archive redacts URL, file name and author without `quality:read` and publishes nothing of a blocked input; identity is visible only to the roles named in the notes; retention clears context metadata | usage tests, `test_auth`, archive tests, retention tests |
| Malicious internal service (LightRAG) | LightRAG v1.5.8 runs with mandatory auth (`AUTH_ACCOUNTS`, random `TOKEN_SECRET`), a `/health`-only whitelist and no published port; it shares only the Postgres data network (no route to Redis or the edge); checks, research and raw retrieval accept a chunk only when its exact reference resolves to the current approved version and a meaningful chunk text is part of it | compose, `test_security_hardening`, `test_chunk_integrity`, source-reference tests |
| Link injection through a stored URL | Document URLs must be absolute http(s) at the contract, on peer import and in the SPA before an `href` is built | `test_security_hardening`, `web/src/lib/urls.ts` |
| Container breakout | No Docker socket, no host network, no privileged container; the backend and worker run as non-root, drop all capabilities, set `no-new-privileges` and a memory limit; the data, cache and edge networks are separated (LightRAG cannot reach Redis or the edge; the worker keeps the egress path it needs for federation), and Caddy runs no application code. `make compose-check` checks the committed static configuration, not the runtime container hardening | `make compose-check` |

## Running the security checks

```bash
make verify                                  # unit + integration, includes the permission matrix
make test-integration                        # Testcontainers, no network
cd backend && uv run pytest tests/unit/test_ssrf.py tests/unit/test_upload_security.py \
  tests/unit/test_security_hardening.py -q
make schemathesis                            # live /v1 schema fuzzing (no state-changing methods)
```

`make schemathesis` uses the eval API key file and exercises read-only `/v1` operations.
It fails on a 5xx or an undocumented status code. It is not part of `make verify` because it
needs the live stack.

## Deliberate limitations

- A local instance serves the edge with Caddy's internal CA. A production deployment must
  replace `tls internal` with a real certificate (automatic HTTPS) and set the site address.
- The evaluation sets are small and synthetic; they are a regression measure, not a
  safety certification.
- Moderator output is probabilistic. Only the `sexual_minors` floor is deterministic.
- Parsing still runs in the request/worker process with bounds (page cap, real ZIP
  expansion, pixel and OCR render caps); moving it to a resource-limited subprocess is
  follow-up work recorded in D130/D131.
- The protocol's global `/v1` token bucket and its `RateLimit-*` headers are not wired yet;
  the unauthenticated auth surface is limited. This is follow-up work recorded in D130.
- The login response no longer distinguishes a correct password without a TOTP code from a
  wrong password: a missing or wrong code returns the same 401 as a wrong password, and only
  failed attempts consume the per-email budget, so junk requests cannot lock an account out.
- `APP_SECRET_KEY` is one deployment secret; provider keys, TOTP seeds and the federation
  key are derived from it without separate per-purpose keys (M5 remainder, D130).
- Prompt delimiter neutralisation and single-use TOTP are defence in depth; the injection
  detector is still a pattern match and research-query `[R#]` tokens are not separately
  hardened (M7 remainder, D130).
- The database still runs as the Postgres superuser. Role separation, current Postgres and
  OS images and image signing are follow-up work recorded in D130.
- Dependency audit (`pip-audit`, `pnpm audit`) is not wired into CI yet; the lockfiles are
  committed so an audit can be run offline.
- The federation response-signing/pre-auth ordering sweep, the remaining CI action
  SHA-pinning, per-secret key derivation, the global `/v1` token bucket, moderation before
  every paid vision call, the database/image refresh, parser isolation and a credential
  migration for pre-fix recovery codes/devices are follow-up work recorded in D130/D133.
- `make compose-check` validates the committed Compose topology (pinned images, no Docker
  socket, network separation); it is a static check, not a runtime container audit.
