export type VerdictTone = {
  fg: string;
  bg: string;
  border: string;
  soft: string;
};

export const VERDICT_TONES: Record<string, VerdictTone> = {
  true: {fg: '#166534', bg: 'oklch(0.93 0.035 155)', border: 'oklch(0.83 0.06 155)', soft: 'oklch(0.955 0.025 155)'},
  true_but_misleading: {fg: '#92400e', bg: 'oklch(0.96 0.03 85)', border: 'oklch(0.86 0.06 85)', soft: 'oklch(0.97 0.025 85)'},
  partially_false: {fg: '#92400e', bg: 'oklch(0.96 0.03 85)', border: 'oklch(0.86 0.06 85)', soft: 'oklch(0.97 0.025 85)'},
  false: {fg: '#991b1b', bg: 'oklch(0.93 0.035 20)', border: 'oklch(0.83 0.07 20)', soft: 'oklch(0.955 0.025 20)'},
  contested: {fg: '#6b21a8', bg: 'oklch(0.94 0.035 305)', border: 'oklch(0.84 0.07 305)', soft: 'oklch(0.96 0.025 305)'},
  insufficient_evidence: {fg: '#334155', bg: 'oklch(0.93 0.012 245)', border: 'oklch(0.83 0.02 245)', soft: 'oklch(0.955 0.01 245)'},
  not_checkable: {fg: '#334155', bg: 'oklch(0.93 0.012 245)', border: 'oklch(0.83 0.02 245)', soft: 'oklch(0.955 0.01 245)'},
};

export const tone = (verdict: string | null | undefined): VerdictTone =>
  VERDICT_TONES[verdict ?? ''] ?? VERDICT_TONES.insufficient_evidence;

export const VERDICT_LABELS: Record<string, string> = {
  true: 'true',
  true_but_misleading: 'true but misleading',
  partially_false: 'partially false',
  false: 'false',
  contested: 'contested',
  insufficient_evidence: 'insufficient evidence',
  not_checkable: 'not checkable',
};

export const label = (verdict: string | null | undefined): string =>
  VERDICT_LABELS[verdict ?? ''] ?? verdict ?? '';
