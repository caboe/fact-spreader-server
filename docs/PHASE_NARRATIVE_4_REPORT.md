# Phase 4 Report — Narrative Statements: Federation, Docs, Release Hygiene

Covers `docs/PLAN_NARRATIVE_STATEMENTS.md` Phase 4: federation tolerance, the handbook
final pass, and release hygiene.

## What changed

- **Federation tolerance (both directions).** `backend/tests/integration/test_federation_harness.py`
  now proves a newer peer's change row and bundle with unknown fields (document, content,
  approval and summary) import with the unknown fields ignored, and an older peer's bundle
  without optional fields (summary, warnings, authors, url) imports with defaults.
  `PROTOCOL.md` §17.11 records that federation carries approved documents only: no
  `Statement`, `FactCheckResult` or narrative-layer analysis crosses the boundary, and the
  additive tolerance applies in both directions to the payloads that do cross it.
- **Contract tolerance (storage, API, generated client).**
  `backend/tests/unit/test_narrative_contract_tolerance.py` pins old statement and result
  JSON (`layer=fact`, `narrative=None`, `include_narratives=false`), ignored unknown fields
  in newer statement/narrative payloads, the old `CheckRequest` default, and contract
  rejections (narrative + verdict, checkworthy narrative, empty framing summary).
  `web/src/lib/statements.ts` holds the report's layer split; Vitest proves a statement
  without `layer` renders as fact and unknown fields are ignored.
- **Surface guarantees.** `build_compact` filters statements and citations to the fact
  layer. Tests cover compact output with no narrative content, the equal overall verdict
  over fact + narrative and facts alone, and the rendering prompt receiving the framing
  section only when the flag is on.
- **Archived results.** `row_to_result` derives `include_narratives` from the stored
  statement layers, so a reloaded report keeps the framing section and its echo without a
  new column or migration (D-J). The integration split test exercises a fact + narrative
  check through the API and the compact output.
- **Handbook and changelog.** `handbook/content/verdicts.md` states that narrative-layer
  statements never carry a verdict and never enter the gate or overall verdict;
  `reading-a-report.md` and `checking-a-claim.md` are aligned. `CHANGELOG.md` records the
  feature under `[Unreleased]`.
- **Test fakes.** `FakeLLM` accepts a custom extraction and records text prompts for the
  split and prompt tests; no network or real model call is added to the regular suite.

## Verification (agent checks)

| Check | Result |
| --- | --- |
| `make verify` | passed: fmt/lint/mypy clean; 397 unit passed, 169 integration passed, 51 federation passed; migrate-check passed; OpenAPI current; compose-check passed; web unit 27 passed, svelte-check 0 errors/0 warnings, web build; site 312 internal links in 12 pages and 348 in 14 public pages resolve |
| `make federation-check` | 51 passed (standalone and inside `make verify`) |
| `make release-check` | passed: `0.9.0` (not tagged) |
| live smoke (disposable fixture stack) | SMOKE OK: 23 approved fixture documents; canonical `true_but_misleading` (2 statements, 9 evidence), no-evidence `insufficient_evidence`, sexual-minors refused/block; 3 checks, `llm.cost_usd` $0.008358, total fixture-index + check spend $0.069294 |

## Live smoke

`make stack-up` rebuilt and started the official stack (image `0.9.0`); `/healthz` returned
`{"status":"ok","service":"fact-spreader","version":"0.9.0"}` and `/readyz` returned ready.

The running stack held 662 approved documents, so the fixture-calibrated `make stack-smoke`
guard cannot be used there (`docs/OPERATING.md` says to use a disposable fixture stack).
I started a disposable project from the same built image (`fs-narrative-smoke-98936`, own
ports and empty volumes), bootstrapped it with the CLI, ran `seed-fixtures --approve`
(`fixtures ready; indexed documents: 23`), then ran `backend/app/tools/smoke.py` against it.
The run printed `SMOKE OK`: the canonical claim returned `true_but_misleading` with 2
statements and 9 cited evidence items, the no-evidence claim returned
`insufficient_evidence`, and the sexual-minors input was `refused` with `block`. The usage
endpoint reported 3 checks and `llm.cost_usd` $0.008358; the spend view including fixture
indexing reported $0.069294. The disposable project was removed with `down -v` after the
run.

## [human] gate

The operator accepted the open final acceptance on 2026-12-15 and requested release 0.10.0;
the phase is first published in `v0.10.1` (the `v0.10.0` tag's workflow failed before
publishing). The disposable-stack live smoke above is the live evidence for this phase; the
regular suite uses fakes and recorded responses.
