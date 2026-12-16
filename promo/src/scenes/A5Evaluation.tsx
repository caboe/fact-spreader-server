import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import metrics from '../data/metrics.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {label, tone} from '../theme';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A5 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const appear = (ms: number, startMs: number, distance = 14): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 340], [0, 1], clamp);
  return {opacity: t, transform: `translateY(${(1 - t) * distance}px)`};
};

const fmt = (n: number): string => n.toFixed(3);

const StatCard: React.FC<{ms: number; startMs: number; value: string; suffix?: string; labelText: string; note?: string; accent?: string}> = ({
  ms,
  startMs,
  value,
  suffix,
  labelText,
  note,
  accent,
}) => (
  <div className="card" style={{...appear(ms, startMs), flex: 1, padding: '18px 22px', borderRadius: 16, boxShadow: 'var(--panel-shadow-soft)', display: 'flex', flexDirection: 'column', justifyContent: 'space-between'}}>
    <div style={{fontSize: 16, letterSpacing: '0.1em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)'}}>{labelText}</div>
    <div>
      <span style={{fontSize: 48, fontWeight: 800, letterSpacing: '-0.03em', color: accent ?? 'var(--text)'}}>{value}</span>
      {suffix && <span style={{fontSize: 20, fontWeight: 650, color: 'var(--text-secondary)', marginLeft: 6}}>{suffix}</span>}
    </div>
    {note && <div style={{fontSize: 16, color: 'var(--text-secondary)'}}>{note}</div>}
  </div>
);

export const A5Evaluation: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const labelledAt = findPhraseMs(clip, 'A labelled set', 0.06);
  const falseClaimsAt = findPhraseMs(clip, 'On false claims', 0.2);
  const hardestAt = findPhraseMs(clip, 'The hardest class', 0.36);
  const bugsAt = findPhraseMs(clip, 'two real bugs', 0.56);
  const costAt = findPhraseMs(clip, 'costs about a third', 0.78);

  const verdicts = [...metrics.verdicts].sort((a, b) => {
    const order = ['true', 'true_but_misleading', 'partially_false', 'false', 'contested', 'insufficient_evidence', 'not_checkable'];
    return order.indexOf(a.verdict as string) - order.indexOf(b.verdict as string);
  });
  const lowest = metrics.verdicts.find((v) => v.verdict === 'true_but_misleading');
  const amber = tone('true_but_misleading');

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 88, right: 88, top: 58, display: 'flex', alignItems: 'center', justifyContent: 'space-between', opacity: enter}}>
        <Brand size={40} />
        <div className="eyebrow">Evaluation</div>
      </div>

      <div style={{position: 'absolute', left: 88, top: 114, right: 88, opacity: enter, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 46, letterSpacing: '-0.012em', lineHeight: 1.1}}>
        A measurement, not a demo.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 190, bottom: 150, display: 'flex', flexDirection: 'column', gap: 16}}>
        <div style={{display: 'flex', gap: 16, height: 154}}>
          <StatCard ms={ms} startMs={labelledAt} value={String(metrics.cases)} labelText="labelled cases" note="7 verdicts · cross-lingual · stale · injection" />
          <StatCard ms={ms} startMs={falseClaimsAt} value={fmt(metrics.accuracy)} labelText="accuracy" note="exact verdicts on the labelled set" />
          <StatCard ms={ms} startMs={falseClaimsAt + 150} value={fmt(metrics.macroF1)} labelText="macro F1" note="all seven verdict classes" />
          <StatCard ms={ms} startMs={costAt} value={`$${metrics.costPerCheckUsd.toFixed(4)}`} labelText="cost per check" note={`$${metrics.costTotalUsd.toFixed(4)} for the full set`} accent="var(--accent)" />
        </div>

        <div style={{display: 'flex', gap: 16, flex: 1, minHeight: 0}}>
          <div className="card" style={{flex: 1.45, padding: '16px 22px 14px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', display: 'flex', flexDirection: 'column', overflow: 'hidden'}}>
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8}}>
              <div style={{fontSize: 21, fontWeight: 750}}>Per-verdict performance</div>
              <div style={{fontSize: 15, color: 'var(--text-secondary)'}}>precision / recall / F1</div>
            </div>
            <div style={{display: 'grid', gridTemplateColumns: '1.6fr 0.55fr 0.75fr 0.75fr 0.65fr', gap: 0, fontSize: 16}}>
              {['Verdict', 'n', 'Precision', 'Recall', 'F1'].map((h, i) => (
                <div key={h} style={{padding: '7px 8px', fontSize: 13, letterSpacing: '0.1em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)', textAlign: i === 0 ? 'left' : 'right'}}>{h}</div>
              ))}
              {verdicts.map((v) => {
                const highlight = v.verdict === 'true_but_misleading';
                const t = tone(v.verdict);
                return (
                  <React.Fragment key={v.verdict}>
                    <div style={{padding: '8px 8px', borderTop: '1px solid var(--border)', fontWeight: highlight ? 750 : 600, color: highlight ? t.fg : 'var(--text)'}}>{label(v.verdict)}</div>
                    <div style={{padding: '8px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', color: 'var(--text-secondary)'}}>{v.support}</div>
                    <div style={{padding: '8px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.precision)}</div>
                    <div style={{padding: '8px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.recall)}</div>
                    <div style={{padding: '8px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.f1)}</div>
                  </React.Fragment>
                );
              })}
            </div>
            <div style={{marginTop: 'auto', paddingTop: 8, fontSize: 15, color: 'var(--text-secondary)', lineHeight: 1.3}}>
              Measured against the labelled fixture corpus, not against the world.
            </div>
          </div>

          <div style={{flex: 1, display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0}}>
            <div className="card" style={{...appear(ms, hardestAt, 14), padding: '18px 22px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', borderColor: amber.border, background: amber.soft}}>
              <div style={{fontSize: 15, letterSpacing: '0.1em', textTransform: 'uppercase', fontWeight: 800, color: amber.fg}}>Hardest class</div>
              <div style={{display: 'flex', alignItems: 'baseline', gap: 12, marginTop: 4}}>
                <span style={{fontSize: 46, fontWeight: 800, color: amber.fg, letterSpacing: '-0.03em'}}>{fmt(lowest?.recall ?? metrics.misleadingnessRecall)}</span>
                <span style={{fontSize: 22, fontWeight: 700, color: amber.fg}}>recall</span>
              </div>
              <div style={{marginTop: 4, fontSize: 20, fontWeight: 650, color: 'var(--text)'}}>True but misleading: still the lowest class.</div>
              <div style={{marginTop: 4, fontSize: 17, color: 'var(--text-secondary)'}}>That's what I'm working on next.</div>
            </div>

            <div className="card" style={{...appear(ms, bugsAt, 14), flex: 1, padding: '16px 22px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 12}}>
              <div style={{fontSize: 20, fontWeight: 750}}>Two real bugs caught before release</div>
              <div style={{display: 'flex', gap: 12, alignItems: 'flex-start'}}>
                <span style={{width: 27, height: 27, flexShrink: 0, borderRadius: 999, background: 'var(--surface-selected)', color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 16}}>1</span>
                <div>
                  <div style={{fontSize: 18, fontWeight: 700, lineHeight: 1.25}}>Document-level source grade ignored</div>
                  <div style={{fontSize: 15.5, color: 'var(--text-secondary)', lineHeight: 1.3}}>Supported claims fell to insufficient evidence.</div>
                </div>
              </div>
              <div style={{display: 'flex', gap: 12, alignItems: 'flex-start'}}>
                <span style={{width: 27, height: 27, flexShrink: 0, borderRadius: 999, background: 'var(--surface-selected)', color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 16}}>2</span>
                <div>
                  <div style={{fontSize: 18, fontWeight: 700, lineHeight: 1.25}}>Verification output hit the 8k-token cap</div>
                  <div style={{fontSize: 15.5, color: 'var(--text-secondary)', lineHeight: 1.3}}>Evidence links and lists were capped and compacted.</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
