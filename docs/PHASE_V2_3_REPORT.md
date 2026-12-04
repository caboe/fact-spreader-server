# Federation Phase 3 report — approval mode, trust cap, duplicates, UI

Date: 2026-12-04. Every Phase 3 `[agent]` check ran; the `[human]` check is open. The
regular suite made no model call and spent nothing.

## What was built

- **Auto approval with a named editor.** `federation_peers.approval_mode_by` and
  `approval_mode_at` record who set the policy. An imported document with content is
  approved at import when the peer is in `auto`: state `approved`, an index job, the acting
  editor as `approved_by`, `approval_method = peer_adoption` and an audit row. A manual
  approval sets `approval_method = editor` on the same field.
- **Refusal conditions.** `auto` never applies to metadata-only bundles, duplicates, a
  document below the gate minimum (B, now one `GATE_MIN_QUALITY` constant shared with the
  gate) or while four-eyes is effective. A refusal leaves the document in the queue with a
  `federation_auto_refused` warning and an audit reason. Setting `auto` while four-eyes is
  on is `409 four_eyes_required`; enabling four-eyes later marks existing auto peers as
  `auto_suspended` and audits the suspension.
- **Duplicates.** An import whose verified content hash matches a local, non-deleted
  document is stored as `duplicate` with `duplicate_of` and `duplicate_suspected`, keeps its
  origin and never enters the corpus or an index job on its own (D112).
- **Federation page.** `/admin/federation` lists peers with status, fingerprint, trust cap,
  approval mode, suspension, direction flags, last sync, cursor position, failures and the
  blocked reason. It registers, verifies, syncs, edits and removes peers, with a typed
  confirmation for adoption and an out-of-band fingerprint instruction. Registration and
  direction need `federation:manage`; `documents:review` can set policy and review imports.
  The admin layout admits editors to this one route and hides the other tabs from them.
- **Editorial queue.** Imported documents carry an origin badge, the peer name, peer
  approval date, declared vs. effective grade and the peer policy. The peer summary is a
  labelled description above the document text, never a quotation. An origin filter
  separates local and imported submissions.
- **Handbook.** `handbook/content/operating/federation.md` and its sidebar entry document
  registration, the mutual flags, the trust cap, the approval mode, four-eyes suspension,
  imported content, withdrawals, blocking, troubleshooting and NTP.

## What ran

| Check | Result |
| --- | --- |
| `make federation-check` | 28 passed (17 two-instance, 8 summary, 2 change-log/migration, 1 identity) |
| Unit suite | 200 passed |
| Integration suite without the federation marker | 109 passed |
| Full Playwright suite | 35 passed, 12 skipped (live/TOTP); the 5 new federation tests pass |
| Accessibility | zero serious or critical axe findings on the federation page and the imported queue |
| Locales | the new strings render in de, fr and es; no raw key remains |
| Screenshots | `docs/screenshots/phase-v2-3/{federation,editorial-imported}-{light,dark,narrow,wide}.png` |
| `make site-check` | 183 internal links in 10 pages resolve |
| `make migrate-check` | up/down/up and drift check passed |

The backend tests prove the acting editor and `peer_adoption` method, the index job, the
four-eyes refusal and suspension, the below-gate refusal, the metadata-only refusal, the
duplicate state and the permission split (editor policy vs. operator direction). The
Playwright tests prove the editor sees only the federation tab, the operator can register,
verify, sync and remove, the queue shows origin, declared/effective grades, peer approval
and the peer description, and the page passes axe.

## Deliberately not in this phase

Key rotation, rate limiting and retry/circuit-breaker behaviour, the SSRF/private-CIDR
guard, the live two-host acceptance and the release gate remain in Phase 4. Removing a
blocked peer and registering it again is the supported path today; a dedicated unblock
action arrives with the rotation work.

## Human check

Open. The reviewer looks at the federation page and the editorial queue with an imported
document (the captures above), and accepts the labels, the mode switch and the four-eyes
behaviour.
