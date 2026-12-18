# Fact Spreader promo films

Programmatic promo films for Fact Spreader, rendered with Remotion from real check
results. The scripts are in `docs/promo/SCRIPTS.md`.

This folder is a separate Node project on purpose: it is not part of `web/` or `make
verify`, and its dependencies do not enter the application build.

## Status

Technical cut A is complete: scenes A1-A7 in English, rendered with ElevenLabs
narration, a music bed and burned-in captions. The 2026-12-17 update (about 3:02) speaks
the first name only (the full name stays on screen and in the credits), makes the
approved-corpus / newer-studies argument explicit, and replaces the old A5 with the
measured Baseline B to Baseline C optimization story. The previous cut is kept as
`out/cut-a-v1-2026-12-15.mp4`. The earlier two-scene prototype (A1 + A4) is kept as the
`Prototype` composition.

The 2026-12-17 build of Cut B (B1-B7, users and institutions) is about 1:51 in English, rendered with
ElevenLabs narration, the same music bed and burned-in captions. It uses the same
recorded climate example; B3 also names the approved Science Feedback review added to
the live corpus on 2026-12-17, B4 adds the "measured before it ships" point, B6 says that
a newly approved study can be used without retraining a model, and B7 replaces the old
"browser extension in development" label with a spoken sentence and card for the browser
extension (tested by the operator). B3/B6 use currently saved UI screenshots (see
"Screenshots" below); no new UI capture was made for this cut.

**2026-12-18 refresh (Cut A v3, 3:00; Cut B v2, 2:01).** Both cuts now use the fresh main-stack
result `fc_01MA4E9GMJWGXPC10NDNRTXP94`: statement 1 `true` (timeless), statement 2
`false`, overall `partially_false`, with six cited sources. The A1/B3 narration was
regenerated for the corrected result; A3/A4/B3 show the new six-source evidence and the
`TRUE` + `FALSE` statement verdicts. The old 2026-12-17 files are kept as
`out/cut-a-v2-2026-12-17.mp4` and `out/cut-b-v1-2026-12-17.mp4`.

## Setup

```bash
cd promo
npm install
cp .env.example .env   # fill in ELEVENLABS_API_KEY (never commit .env)
```

The npm cache of this machine has root-owned files; if plain `npm install` fails with
`EPERM`, use a local cache:

```bash
npm --cache ../.local/npm-promo-cache install
```

## Data

The film is driven by a real check result, not by hand-written example data.

```bash
python3 scripts/export_result.py <result_id>   # writes src/data/result.json
python3 scripts/export_gate.py                 # writes src/data/gate.json
python3 scripts/export_retrieval.py            # writes src/data/retrieval.json
python3 scripts/export_metrics.py --eval-repo <checkout>  # Baseline B -> Baseline C metrics
```

`src/data/metrics.json` is generated from the committed prediction runs by
`export_metrics.py`: Baseline B
(`tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl`) and Baseline C
(`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`) on the same 25 labelled
cases and fixture corpus. The script lives in the promo worktree; point `--eval-repo` at a
checkout that has those files (for example feat/eval-improvement) when the promo branch
does not. A5 shows accuracy 58.7% -> 90.7%, TBM recall 27.8% -> 94.4%, TBM precision
50.0% -> 95.2%, and 21 of 25 cases right in all three runs after optimization; the film
never carries hand-typed metrics.

The current 2026-12-18 cuts use the fresh main-stack result
`fc_01MA4E9GMJWGXPC10NDNRTXP94`: the German original of the climate claim, checked on
2026-12-18 with extraction prompt 4 / verification prompt 6, overall `partially_false`,
statement 1 `true`, statement 2 `false`, with six cited sources (Science Feedback B,
European Commission A, Umweltbundesamt A, Nature A, Nature Climate Change A, dpa A). The
English cut shows the English translation of the claim (with a small note that the check
was run on the German original) and uses this result and the real LightRAG retrieval graph
exported from the rebuilt main stack on 2026-12-18.

The earlier 2026-12-17 cuts use the previously recorded result
`fc_01M9X1PB3PRS1N9CJXTVHXTGAC` (German original, checked 2026-12-15, overall
`partially_false`, S1 `true_but_misleading`, S2 `false`; dpa evidence only). They are kept
as `out/cut-a-v2-2026-12-17.mp4` and `out/cut-b-v1-2026-12-17.mp4`. The English translation
of the same claim returned overall `false` against the corpus on 2026-12-15 (S1
`insufficient_evidence`, S2 `false`).

Note: the English version of the same claim returned overall `false` against the current
corpus (statement 1 `insufficient_evidence`, statement 2 `false`). English corpus
documents about past climate changes and attribution are still needed before the English
claim itself can be shown with `partially_false`.

A Science Feedback review was added to the live corpus on 2026-12-17 as the evidence for
the "past natural changes don't rule out a human cause today" point:
`doc_01MA1VK1R4PHYB61W6EX34T03E`, "Pre-human changes in climate do not negate contemporary
human influence on modern warming" by John Doherty, Science Feedback, 2023-01-23,
CC BY-NC-SA 4.0. It was approved at source grade B (document override; the publisher list
has no entry yet) with `redistribution: excerpts_only`, indexed, and a fresh English check
(`fc_01MA1VPMA9D23MGJESD0M74J38`, overall `false`) cites it as E1. The 2026-12-17 cuts used the earlier recorded result
`fc_01M9X1PB3PRS1N9CJXTVHXTGAC`, which predates this upload; a re-check of the German
original on 2026-12-17 was `not_checkable` because extraction classified it as narrative.
The 2026-12-18 cuts use fresh result `fc_01MA4E9GMJWGXPC10NDNRTXP94`, which cites the
Science Feedback review as E1; Cut B credits it as a reviewed source in the approved
corpus (source grade B, CC BY-NC-SA 4.0).

### Corpus update (2026-12-17/18) and metadata cleanup

Three peer-reviewed studies were added to the live corpus on 2026-12-17 (Nature and
Nature Climate Change; source grade A; `redistribution: metadata_only`). Their metadata
was cleaned on 2026-12-18 from Crossref and the Nature article pages: publisher,
authors, publication date, canonical URL, DOI and the rights statement were filled in;
the `license_missing` warning was cleared. The three documents are:

| Document | Journal | Date | DOI | Rights |
| --- | --- | --- | --- | --- |
| `doc_01MA2EAKSAYMFC3V6RY5HJ3497` | Nature | 1996-07-04 | 10.1038/382039a0 | © 1996 Springer Nature Limited, all rights reserved |
| `doc_01MA2EARPJ0KTT583QS38GFNAJ` | Nature | 1999-06-10 | 10.1038/21164 | © 1999 Macmillan Magazines Ltd., all rights reserved |
| `doc_01MA2EAWWCWW108RCYMPRXFTRM` | Nature Climate Change | 2021-01-18 | 10.1038/s41558-020-00965-9 | © 2021 The Author(s), under exclusive licence to Springer Nature Limited, all rights reserved |

With these sources, fresh checks cite several providers — Science Feedback, European
Commission, Umweltbundesamt, Nature, Nature Climate Change and dpa — instead of dpa only.
After the uploads, early fresh runs capped S1 (`insufficient_evidence`) because the only
dated supporting source was the 2023 Science Feedback review and the gate's 1095-day
staleness rule marked it `stale_evidence`; the overall verdict became `false`. D163 (below)
fixed the rule for timeless claims, and the 2026-12-18 cuts use result
`fc_01MA4E9GMJWGXPC10NDNRTXP94` with these six sources.

Metadata cleanup was a controlled data correction in the live database (no v1 endpoint
exists for post-submission bibliographic metadata); before/after snapshots and the SQL
are in `.local/science-feedback/metadata-cleanup/`, and three
`document_metadata_cleaned` audit entries record the change. Historical results keep
their stored provenance (still showing `Unknown`); new checks show the cleaned names.

**Update 2026-12-18 — staleness fix (D163).** The gate now follows
`Scope.temporal_mode`: current claims keep the 1095-day recency cap, while past and
timeless claims are not capped for age. After rebuilding the main stack, three fresh checks
of the exact claim return S1 `true` (timeless, no `stale_evidence` warning), S2 `false` and
overall **`partially_false` 3/3** (results `fc_01MA4E9GMJWGXPC10NDNRTXP94`,
`fc_01MA4EC8A1Z3QT9JGR7CE6GZ68`, `fc_01MA4EDFEXNDR08MWTA32Z8C4D`; prompts extract 4, verify
6). The 2026-12-18 cuts were rendered from `fc_01MA4E9GMJWGXPC10NDNRTXP94` and these six
sources; the earlier 2026-12-17 files remain as dated cuts.

## Voice

```bash
python3 scripts/tts.py --estimate   # silent placeholder timings, no key needed
python3 scripts/tts.py              # ElevenLabs with word timestamps
python3 scripts/tts.py --clips A1   # only one clip
```

The script writes `public/audio/<clip>.mp3` and `src/data/voice.json` (word and caption
timings). Scene durations come from the audio, so picture and narration stay in sync.
`narration.json` holds the voice-over text. A1 and B3 follow the current recorded result:
statement 1 is true, statement 2 is false, overall partially false.

The generated clips under `public/audio/` are committed so the cut renders without an
API key. The prototype voice is George (`JBFqnCBsd6RMkjVDRZzb`), available on the
ElevenLabs free plan. Library voices such as `sEvGe9OwdHzYMnAxOHZM` return
`402 paid_plan_required` on the free plan. Adam, Bella and Antoni are other free-plan
voices that were tested.

A2 deliberately speaks only "Hi, I'm Carsten"; the TTS voice mispronounces the surname.
The full name `Carsten Böttcher` is rendered on screen in A2 and A7 and in the link cards,
so attribution stays complete while the spoken introduction stays natural and easy to
reuse for a future colleague. A2, A3, A5, A7 and the seven Cut B clips (B1-B7) were
generated on 2026-12-17; A1 and B3 were regenerated on 2026-12-18 for the refreshed cuts:

```bash
python3 scripts/tts.py --clips A2,A3,A5,A7
python3 scripts/tts.py --clips B1,B2,B3,B4,B5,B6,B7
python3 scripts/tts.py --clips A1,B3   # 2026-12-18 refresh
```

Cut B's end card carries the full name `Carsten Böttcher`; the voice is the same George
voice and does not introduce a narrator. The music credit is shown on the B7 end card.

## Screenshots

Cut B's B6 still uses the saved editorial-queue UI snapshot
(`public/ui/editorial-queue.png` ← `handbook/content/assets/editorial-overview.png`).
The 2026-12-18 B3 no longer uses `public/ui/evidence-card.png`: that screenshot showed the
older dpa evidence, so the refreshed B3 renders the six-source evidence list directly
from `result.json` plus the Science Feedback review card. The file remains in
`public/ui/` for the older cuts; the 2026-12-17 B3 still shows it in the old video file.

## Preview and render

```bash
npx remotion studio src/index.ts
npx remotion render src/index.ts CutA out/cut-a.mp4
npx remotion render src/index.ts CutB out/cut-b.mp4
npx remotion render src/index.ts Prototype out/prototype.mp4
npx remotion still src/index.ts A1-Scene out/a1.png --frame=410
```

Compositions: `CutA` (A1-A7 with music), `CutB` (B1-B7 with music), `Prototype`
(A1 + A4 with music), and one `<id>-Scene` composition per scene (`A1-Scene` to
`A7-Scene`, `B1-Scene` to `B7-Scene`). The 2026-12-18 cut files are
`out/cut-a-v3-2026-12-18.mp4` and `out/cut-b-v2-2026-12-18.mp4`; `out/cut-a.mp4` and
`out/cut-b.mp4` are copies of these current files. The previous versions remain as
`out/cut-a-v2-2026-12-17.mp4` and `out/cut-b-v1-2026-12-17.mp4`.

## Music

`public/music/deliberate-thought.mp3` is "Deliberate Thought" by Kevin MacLeod
(incompetech.com), CC BY 4.0. See `public/music/CREDITS.md`. The attribution must appear
in the description or end credits of every published cut; Cut B shows it on the B7 end
card, Cut A relies on the description.
