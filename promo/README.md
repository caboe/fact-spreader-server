# Fact Spreader promo films

Programmatic promo films for Fact Spreader, rendered with Remotion from real check
results. The scripts are in `docs/promo/SCRIPTS.md`.

This folder is a separate Node project on purpose: it is not part of `web/` or `make
verify`, and its dependencies do not enter the application build.

## Status

Prototype: scenes A1 (hook) and A4 (the code decides), rendered with ElevenLabs
narration, a music bed and burned-in captions (48.9 s). Not yet built: A2, A3, A5-A7 and
cut B.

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
```

The current prototype result is `fc_01M9X1PB3PRS1N9CJXTVHXTGAC`: the German original of
the climate claim, checked on 2026-12-15, overall `partially_false`, statement 1
`true_but_misleading`, statement 2 `false`.

Note: the English version of the same claim returned overall `false` against the current
corpus (statement 1 `insufficient_evidence`, statement 2 `false`). The English-first cut
therefore either uses the German original on screen (as this prototype does, with a
translation shown for the film) or needs English corpus documents first.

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

## Preview and render

```bash
npx remotion studio src/index.ts
npx remotion render src/index.ts Prototype out/prototype.mp4
npx remotion still src/index.ts A1-Hook out/a1.png --frame=250
```

Compositions: `Prototype` (A1 + A4), `A1-Hook`, `A4-Code`.

## Music

`public/music/deliberate-thought.mp3` is "Deliberate Thought" by Kevin MacLeod
(incompetech.com), CC BY 4.0. See `public/music/CREDITS.md`. The attribution must appear
in the description or end credits of every published cut.
