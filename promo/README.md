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
`Prototype` composition. Cut B (B1-B7) is not yet built.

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

The recorded example result is `fc_01M9X1PB3PRS1N9CJXTVHXTGAC`: the German original of the
climate claim, checked on 2026-12-15, overall `partially_false`, statement 1
`true_but_misleading`, statement 2 `false`. The English cut shows the English translation
of the claim (with a small note that the check was run on the German original) and uses
this recorded result and the real LightRAG retrieval graph.

Note: the English version of the same claim returned overall `false` against the current
corpus (statement 1 `insufficient_evidence`, statement 2 `false`). English corpus
documents about past climate changes and attribution are still needed before the English
claim itself can be shown with `partially_false`.

## Voice

```bash
python3 scripts/tts.py --estimate   # silent placeholder timings, no key needed
python3 scripts/tts.py              # ElevenLabs with word timestamps
python3 scripts/tts.py --clips A1   # only one clip
```

The script writes `public/audio/<clip>.mp3` and `src/data/voice.json` (word and caption
timings). Scene durations come from the audio, so picture and narration stay in sync.
`narration.json` holds the voice-over text. A1 follows the recorded result: statement 1
is true but misleading, not simply true.

The generated clips under `public/audio/` are committed so the cut renders without an
API key. The prototype voice is George (`JBFqnCBsd6RMkjVDRZzb`), available on the
ElevenLabs free plan. Library voices such as `sEvGe9OwdHzYMnAxOHZM` return
`402 paid_plan_required` on the free plan. Adam, Bella and Antoni are other free-plan
voices that were tested.

A2 deliberately speaks only "Hi, I'm Carsten"; the TTS voice mispronounces the surname.
The full name `Carsten Böttcher` is rendered on screen in A2 and A7 and in the link cards,
so attribution stays complete while the spoken introduction stays natural and easy to
reuse for a future colleague. Only A2, A3, A5 and A7 were regenerated on 2026-12-17:

```bash
python3 scripts/tts.py --clips A2,A3,A5,A7
```

## Preview and render

```bash
npx remotion studio src/index.ts
npx remotion render src/index.ts CutA out/cut-a.mp4
npx remotion render src/index.ts Prototype out/prototype.mp4
npx remotion still src/index.ts A1-Scene out/a1.png --frame=410
```

Compositions: `CutA` (A1-A7 with music), `Prototype` (A1 + A4 with music), and one
`<id>-Scene` composition per scene (`A1-Scene` to `A7-Scene`).

## Music

`public/music/deliberate-thought.mp3` is "Deliberate Thought" by Kevin MacLeod
(incompetech.com), CC BY 4.0. See `public/music/CREDITS.md`. The attribution must appear
in the description or end credits of every published cut.
