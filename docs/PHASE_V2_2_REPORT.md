# Federation Phase 2 report — text modes, summaries, tombstones

Date: 2026-12-04. Every Phase 2 `[agent]` check ran; the `[human]` check is open. No live
model call was made in the regular suite: summary tests use the deterministic fake model.

## What was built

- **Three content modes on import.** `full_text` stores the verified Markdown as a local
  version, `excerpt` stores one contiguous passage, and `metadata_only` stores provenance
  without text. Every bundle's `content.sha256` is checked before a byte is stored; a
  full-text bundle is also checked against the origin document's `content_hash`. A mismatch
  or an over-size bundle creates a visible `failed` import row with
  `federation_content_mismatch` or `federation_content_too_large` instead of trusting it.
- **Receiver narrowing.** `FEDERATION_MAX_IMPORT_REDISTRIBUTION` caps what an instance
  accepts. A full-text bundle under an `excerpts_only` policy is stored as a deterministic
  excerpt with a `federation_excerpt_fallback` warning; a `metadata_only` policy stores no
  text. A later change row can narrow the stored value; a wider value is ignored.
- **Generated summaries.** The optional `fs-summary` role produces a description through
  the gateway (consumer `federation_summary`) in the document's language. It is capped at
  150 words and 25 % of the document's words, rejected for quotation marks or a verbatim
  span longer than 25 characters, regenerated once, and omitted with
  `summary_consistency_failed` after a second failure. A missing role or model error yields
  `summary_unavailable`. Results are cached in `federation_summaries` per version, language
  and model.
- **Version and metadata changes.** The change row now carries `content_hash`, so a licence
  change or a narrowing at the same version is applied without fetching a bundle. A higher
  `origin_version` creates a local version, removes an older indexed source, resets the
  approval and returns the document to the queue. A same-version bundle with a different
  hash adds `federation_version_conflict` and never overwrites local content.
- **Withdrawal tombstones.** A peer tombstone withdraws the local document through the same
  path as an editorial withdrawal: LightRAG removal when it was approved, corpus-version
  refresh, bounded re-checks, provenance kept. A tombstone for a document that was never
  imported is a no-op. A later higher version with state `approved` creates a new version
  and requeues the document.
- **Report provenance.** A citation of an imported document carries the origin instance and
  document, the delivering peer (`via_instance_id`), the local approval and the declared
  source basis, so a report shows where the evidence came from.
- **Schema.** A second additive migration adds `document_changes.content_hash` (backfilled
  from the documents) and the `federation_summaries` cache table.

## What ran

| Check | Result |
| --- | --- |
| `make federation-check` | 22 passed (11 two-instance, 8 summary, 2 change-log/migration, 1 identity) |
| Unit suite, including summary rules and the trust cap | 200 passed |
| Integration suite without the federation marker | 109 passed |
| `make migrate-check` | up/down/up and drift check passed |
| `make openapi` and `pnpm gen:api` | regenerated; web typecheck 0 errors |

The two-instance tests prove, against real ASGI apps and two databases: a full-text document
arrives with its content and a checked summary; the summary is stored in `peer_summary`, is
not part of `content_md`, creates no `Passage`, and no index job exists before the local
approval. After approval exactly one index job is queued and the recorded LightRAG insert
contains the document, not the summary. Further tests prove receiver narrowing (including a
metadata-only change applied with no bundle fetch), tombstone withdrawal with provenance
kept and requeue on a new version, same-version hash conflicts not overwriting the local
text, an old cursor still syncing, a forged cursor returning `400 invalid_cursor`, a fresh
walk converging without duplicates, the three export content modes, and an imported
document never being re-exported (`403 not_owned`).

## Deliberately not in this phase

`approval_mode = auto`, the trust cap in the UI, duplicates, four-eyes interaction, key
rotation, rate limiting, the SSRF/CIDR guard, the admin page and the release check remain in
Phases 3–4. A peer that sends a bundle the importer cannot verify gets a visible failed row;
nothing is silently dropped.

## Human check

Open. The reviewer reads an imported report and confirms that the citation shows the origin
and that the summary is presented as a description, not as a quotation.
