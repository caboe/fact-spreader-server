#!/usr/bin/env python3
"""Generate voice-over audio and word timings with ElevenLabs.

Reads narration.json, calls the ElevenLabs text-to-speech endpoint with
timestamps, writes public/audio/<clip>.mp3 and src/data/voice.json.

Without ELEVENLABS_API_KEY the script refuses unless --estimate is passed.
--estimate writes silent placeholder timings so the visuals can be previewed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
CLIPS = PROMO / "narration.json"
OUT_AUDIO = PROMO / "public" / "audio"
OUT_VOICE = PROMO / "src" / "data" / "voice.json"
DEFAULT_VOICE = "JBFqnCBsd6RMkjVDRZzb"  # George - Warm, Captivating Storyteller (pre-made)
DEFAULT_MODEL = "eleven_multilingual_v2"


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def normalize_word(text: str) -> str:
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"[^a-z0-9']", "", text)
    return text.strip("'" )


def words_from_alignment(alignment: dict) -> list[dict]:
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    words: list[dict] = []
    current = ""
    start = None
    last_end = 0.0
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if current.strip():
                words.append({
                    "text": current.strip(),
                    "startMs": int(round((start or s) * 1000)),
                    "endMs": int(round(last_end * 1000)),
                })
            current = ""
            start = None
        else:
            if start is None:
                start = s
            current += ch
            last_end = e
    if current.strip():
        words.append({
            "text": current.strip(),
            "startMs": int(round((start or 0) * 1000)),
            "endMs": int(round(last_end * 1000)),
        })
    return words


def estimate_words(text: str, words_per_second: float = 2.55) -> list[dict]:
    tokens = text.split()
    words: list[dict] = []
    t = 0.0
    for token in tokens:
        duration = max(0.18, len(normalize_word(token)) / (words_per_second * 5.2))
        words.append({
            "text": token,
            "startMs": int(round(t * 1000)),
            "endMs": int(round((t + duration) * 1000)),
        })
        t += duration + 0.04
        if re.search(r"[.!?]$", token):
            t += 0.22
        elif token.endswith(","):
            t += 0.1
    return words


def build_captions(words: list[dict], max_words: int = 6) -> list[dict]:
    captions: list[dict] = []
    current: list[dict] = []
    for word in words:
        current.append(word)
        ends_sentence = re.search(r"[.!?][\"'\u201d\u2019]?$", word["text"])
        if len(current) >= max_words or ends_sentence:
            captions.append({
                "startMs": current[0]["startMs"],
                "endMs": current[-1]["endMs"] + 120,
                "text": " ".join(w["text"] for w in current),
            })
            current = []
    if current:
        captions.append({
            "startMs": current[0]["startMs"],
            "endMs": current[-1]["endMs"] + 120,
            "text": " ".join(w["text"] for w in current),
        })
    return captions


def call_elevenlabs(text: str, api_key: str, voice_id: str, model_id: str) -> dict:
    url = (
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
        "?output_format=mp3_44100_128"
    )
    body = json.dumps({
        "text": text,
        "model_id": model_id,
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.0,
            "speed": 0.95,
        },
    }).encode()
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--clips", default="")
    args = parser.parse_args()

    env = {**read_env(PROMO / ".env"), **os.environ}
    api_key = env.get("ELEVENLABS_API_KEY", "")
    voice_id = env.get("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE
    model_id = env.get("ELEVENLABS_MODEL_ID") or DEFAULT_MODEL

    if not api_key and not args.estimate:
        sys.exit(
            "ELEVENLABS_API_KEY is not set. Put it in promo/.env. "
            "Use --estimate for silent placeholder timings."
        )

    clips = json.loads(CLIPS.read_text())["clips"]
    wanted = {c.strip() for c in args.clips.split(",") if c.strip()}
    if wanted:
        clips = [c for c in clips if c["id"] in wanted]

    OUT_AUDIO.mkdir(parents=True, exist_ok=True)
    existing = json.loads(OUT_VOICE.read_text()) if OUT_VOICE.exists() else {"clips": {}}
    result = {
        "provider": "estimate" if args.estimate else "elevenlabs",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "voiceId": None if args.estimate else voice_id,
        "modelId": None if args.estimate else model_id,
        "clips": dict(existing.get("clips", {})),
    }

    for clip in clips:
        text = clip["text"]
        if args.estimate:
            words = estimate_words(text)
            audio_file = None
        else:
            payload = call_elevenlabs(text, api_key, voice_id, model_id)
            audio = base64.b64decode(payload["audio_base64"])
            audio_path = OUT_AUDIO / f"{clip['id']}.mp3"
            audio_path.write_bytes(audio)
            alignment = payload.get("alignment") or payload.get("normalized_alignment")
            if not alignment or not alignment.get("characters"):
                sys.exit(f"ElevenLabs returned no alignment for {clip['id']}")
            words = words_from_alignment(alignment)
            audio_file = f"audio/{clip['id']}.mp3"
        duration_ms = (words[-1]["endMs"] if words else 0) + 350
        result["clips"][clip["id"]] = {
            "audio": audio_file,
            "durationMs": duration_ms,
            "words": words,
            "captions": build_captions(words),
        }
        print(f"{clip['id']}: {duration_ms} ms, {len(words)} words, audio={audio_file}")

    OUT_VOICE.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {OUT_VOICE.relative_to(PROMO)}")


if __name__ == "__main__":
    main()
