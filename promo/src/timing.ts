export type VoiceWord = {text: string; startMs: number; endMs: number};
export type VoiceCaption = {startMs: number; endMs: number; text: string};
export type VoiceClip = {
  audio: string | null;
  durationMs: number;
  words: VoiceWord[];
  captions: VoiceCaption[];
};

export const PRE_MS = 350;
export const POST_MS = 750;

export const sceneDurationMs = (clip: VoiceClip): number =>
  PRE_MS + clip.durationMs + POST_MS;

export const normalizeWord = (text: string): string =>
  text
    .toLowerCase()
    .replace(/\u2019/g, "'")
    .replace(/[^a-z0-9']/g, '')
    .replace(/^'+|'+$/g, '');

/** Millisecond of the first word of a phrase in the clip, or a fallback ratio. */
export const findPhraseMs = (clip: VoiceClip, phrase: string, fallbackRatio = 0): number => {
  const target = phrase.split(/\s+/).map(normalizeWord).filter(Boolean);
  const words = clip.words.map((w) => normalizeWord(w.text));
  if (target.length === 0) {
    return 0;
  }
  for (let i = 0; i <= words.length - target.length; i++) {
    let ok = true;
    for (let j = 0; j < target.length; j++) {
      if (words[i + j] !== target[j]) {
        ok = false;
        break;
      }
    }
    if (ok) {
      return clip.words[i].startMs;
    }
  }
  return Math.round(clip.durationMs * fallbackRatio);
};
