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
const pct = (n: number): string => (n * 100).toFixed(1) + '%';

const eyebrow: React.CSSProperties = {
  fontSize: 15,
  letterSpacing: '0.12em',
  textTransform: 'uppercase',
  fontWeight: 800,
  color: 'var(--text-secondary)',
};

const StatCard: React.FC<{
  ms: number;
  startMs: number;
  value: string;
  suffix?: string;
  labelText: string;
  note: string;
}> = ({ms, startMs, value, suffix, labelText, note}) => (
  <div
    className="card"
    style={{
      ...appear(ms, startMs),
      flex: 1,
      padding: '16px 22px',
      borderRadius: 16,
      boxShadow: 'var(--panel-shadow-soft)',
      display: 'flex',
      flexDirection: 'column',
      justifyContent: 'space-between',
    }}
  >
    <div style={{...eyebrow, color: 'var(--text-secondary)'}}>{labelText}</div>
    <div style={{display: 'flex', alignItems: 'baseline', gap: 8}}>
      <span style={{fontSize: 48, fontWeight: 800, letterSpacing: '-0.03em', color: 'var(--text)'}}>{value}</span>
      {suffix && <span style={{fontSize: 20, fontWeight: 650, color: 'var(--text-secondary)'}}>{suffix}</span>}
    </div>
    <div style={{fontSize: 15.5, color: 'var(--text-secondary)'}}>{note}</div>
  </div>
);

const DeltaCard: React.FC<{
  ms: number;
  startMs: number;
  afterMs: number;
  labelText: string;
  before: string;
  afterValue: string;
  note: string;
}> = ({ms, startMs, afterMs, labelText, before, afterValue, note}) => {
  const afterIn = interpolate(ms, [afterMs, afterMs + 420], [0, 1], clamp);
  return (
    <div
      className="card"
      style={{
        ...appear(ms, startMs),
        flex: 1,
        padding: '16px 22px',
        borderRadius: 16,
        boxShadow: 'var(--panel-shadow-soft)',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
      }}
    >
      <div style={eyebrow}>{labelText}</div>
      <div style={{display: 'flex', alignItems: 'baseline', gap: 10}}>
        <span style={{fontSize: 31, fontWeight: 750, color: 'var(--text-secondary)', letterSpacing: '-0.02em'}}>{before}</span>
        <span style={{fontSize: 22, fontWeight: 600, color: 'var(--border-strong)'}}>→</span>
        <span
          style={{
            fontSize: 46,
            fontWeight: 800,
            letterSpacing: '-0.035em',
            color: 'var(--accent-hover)',
            opacity: afterIn,
            transform: `translateY(${(1 - afterIn) * 8}px)`,
          }}
        >
          {afterValue}
        </span>
      </div>
      <div style={{fontSize: 15.5, color: 'var(--text-secondary)'}}>{note}</div>
    </div>
  );
};

const Step: React.FC<{
  ms: number;
  at: number;
  n: string;
  title: string;
  detail: string;
}> = ({ms, at, n, title, detail}) => {
  const t = interpolate(ms, [at, at + 340], [0, 1], clamp);
  const active = ms >= at;
  return (
    <div style={{display: 'flex', alignItems: 'flex-start', gap: 12, opacity: 0.28 + 0.72 * t}}>
      <span
        style={{
          width: 30,
          height: 30,
          flexShrink: 0,
          borderRadius: 999,
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: active ? 'var(--accent)' : 'var(--surface)',
          color: active ? 'white' : 'var(--text-secondary)',
          border: active ? 'none' : '1.5px solid var(--border)',
          fontSize: 16,
          fontWeight: 800,
        }}
      >
        {n}
      </span>
      <div>
        <div style={{fontSize: 20, fontWeight: 750, lineHeight: 1.2, color: active ? 'var(--text)' : 'var(--text-secondary)'}}>{title}</div>
        <div style={{fontSize: 15.5, color: 'var(--text-secondary)', lineHeight: 1.3}}>{detail}</div>
      </div>
    </div>
  );
};

export const A5Evaluation: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const labelledAt = findPhraseMs(clip, 'On the same 25 labelled cases', 0.08);
  const baselineAt = findPhraseMs(clip, 'my baseline reached', 0.12);
  const diagnosedAt = findPhraseMs(clip, 'I diagnosed the misses', 0.3);
  const afterAt = findPhraseMs(clip, 'Three runs later', 0.48);
  const fixedAt = findPhraseMs(clip, 'with the gate rules', 0.62);
  const stableAt = findPhraseMs(clip, '21 of 25 cases', 0.74);
  const costAt = findPhraseMs(clip, 'costs about a third', 0.92);

  const showAfter = ms >= afterAt;
  const order = ['true', 'true_but_misleading', 'partially_false', 'false', 'contested', 'insufficient_evidence', 'not_checkable'];
  const rows = [...(showAfter ? metrics.verdicts : metrics.baselineVerdicts)].sort(
    (a, b) => order.indexOf(a.verdict) - order.indexOf(b.verdict),
  );
  const amber = tone('true_but_misleading');
  const fixedIn = interpolate(ms, [fixedAt, fixedAt + 340], [0, 1], clamp);
  const stableIn = interpolate(ms, [stableAt, stableAt + 380], [0, 1], clamp);
  const costIn = interpolate(ms, [costAt, costAt + 380], [0, 1], clamp);

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 88, right: 88, top: 58, display: 'flex', alignItems: 'center', justifyContent: 'space-between', opacity: enter}}>
        <Brand size={40} />
        <div className="eyebrow">Evaluation</div>
      </div>

      <div style={{position: 'absolute', left: 88, top: 114, right: 88, opacity: enter, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 46, letterSpacing: '-0.012em', lineHeight: 1.1}}>
        I measure instead of demoing.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 190, bottom: 150, display: 'flex', flexDirection: 'column', gap: 16}}>
        <div style={{display: 'flex', gap: 16, height: 154}}>
          <StatCard
            ms={ms}
            startMs={labelledAt}
            value={String(metrics.cases)}
            labelText="Labelled cases"
            note="7 verdicts · 3 runs per configuration"
          />
          <DeltaCard
            ms={ms}
            startMs={labelledAt + 140}
            afterMs={afterAt}
            labelText="Accuracy"
            before={pct(metrics.baseline.accuracy)}
            afterValue={pct(metrics.optimized.accuracy)}
            note="mean of three runs · baseline → after"
          />
          <DeltaCard
            ms={ms}
            startMs={labelledAt + 280}
            afterMs={afterAt + 160}
            labelText="Misleading recall"
            before={pct(metrics.baseline.tbmRecall)}
            afterValue={pct(metrics.optimized.tbmRecall)}
            note="true-but-misleading cases"
          />
          <DeltaCard
            ms={ms}
            startMs={labelledAt + 420}
            afterMs={afterAt + 320}
            labelText="Misleading precision"
            before={pct(metrics.baseline.tbmPrecision)}
            afterValue={pct(metrics.optimized.tbmPrecision)}
            note="not by over-flagging"
          />
        </div>

        <div style={{display: 'flex', gap: 16, flex: 1, minHeight: 0}}>
          <div
            className="card"
            style={{
              ...appear(ms, baselineAt + 150, 14),
              flex: 1.45,
              padding: '18px 22px 16px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              display: 'flex',
              flexDirection: 'column',
              overflow: 'hidden',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8}}>
              <div style={{fontSize: 21, fontWeight: 750}}>Per-verdict performance</div>
              <div style={{fontSize: 15, color: showAfter ? 'var(--accent-hover)' : 'var(--text-secondary)', fontWeight: showAfter ? 700 : 500}}>
                {showAfter ? 'after optimization' : 'baseline'} · precision / recall / F1
              </div>
            </div>
            <div style={{display: 'grid', gridTemplateColumns: '1.6fr 0.55fr 0.75fr 0.75fr 0.65fr', fontSize: 17}}>
              {['Verdict', 'n', 'Precision', 'Recall', 'F1'].map((h, i) => (
                <div key={h} style={{padding: '7px 8px', fontSize: 13, letterSpacing: '0.1em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)', textAlign: i === 0 ? 'left' : 'right'}}>{h}</div>
              ))}
              {rows.map((v) => {
                const highlight = v.verdict === 'true_but_misleading';
                const t = tone(v.verdict);
                return (
                  <React.Fragment key={v.verdict}>
                    <div style={{padding: '10px 8px', borderTop: '1px solid var(--border)', fontWeight: highlight ? 750 : 600, color: highlight ? t.fg : 'var(--text)'}}>{label(v.verdict)}</div>
                    <div style={{padding: '10px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', color: 'var(--text-secondary)'}}>{v.support}</div>
                    <div style={{padding: '10px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.precision)}</div>
                    <div style={{padding: '10px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.recall)}</div>
                    <div style={{padding: '10px 8px', borderTop: '1px solid var(--border)', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: highlight ? 700 : 500, color: highlight ? t.fg : 'var(--text)'}}>{fmt(v.f1)}</div>
                  </React.Fragment>
                );
              })}
            </div>
            <div style={{marginTop: 'auto', paddingTop: 10, fontSize: 15, color: 'var(--text-secondary)', lineHeight: 1.35}}>
              25 labelled fixture cases · three runs per configuration · labels and gate rules unchanged.<br />
              Measured against the fixture corpus, not against the world.
            </div>
          </div>

          <div style={{flex: 1, display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0}}>
            <div
              className="card"
              style={{
                ...appear(ms, baselineAt + 250, 14),
                padding: '18px 22px',
                borderRadius: 18,
                boxShadow: 'var(--panel-shadow-soft)',
                display: 'flex',
                flexDirection: 'column',
                gap: 12,
              }}
            >
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <div style={eyebrow}>The optimization loop</div>
                <span style={{fontSize: 14, fontWeight: 750, color: 'var(--accent)', background: 'var(--surface-selected)', borderRadius: 6, padding: '3px 8px'}}>measured, not claimed</span>
              </div>
              <Step ms={ms} at={baselineAt} n="1" title="Baseline measured" detail="25 cases · three full runs" />
              <Step ms={ms} at={diagnosedAt} n="2" title="Diagnose the misses" detail="rewrite extraction + verification rules" />
              <Step ms={ms} at={afterAt} n="3" title="Re-measure" detail="same cases · same corpus · same gate" />
            </div>

            <div
              className="card"
              style={{
                opacity: fixedIn,
                transform: `translateY(${(1 - fixedIn) * 14}px)`,
                flex: 1,
                padding: '18px 22px',
                borderRadius: 18,
                boxShadow: 'var(--panel-shadow-soft)',
                borderColor: 'var(--accent)',
                background: 'var(--surface)',
                display: 'flex',
                flexDirection: 'column',
              }}
            >
              <div style={eyebrow}>Held fixed</div>
              <div style={{display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10}}>
                {['Gate rules', 'Labels', 'Corpus'].map((chip) => (
                  <span key={chip} style={{display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 14px', borderRadius: 999, fontSize: 18, fontWeight: 750, color: 'var(--accent-hover)', background: 'var(--surface-selected)', border: '1.5px solid var(--accent)'}}>
                    {chip}
                  </span>
                ))}
              </div>

              <div style={{marginTop: 16, opacity: stableIn, transform: `translateY(${(1 - stableIn) * 8}px)`}}>
                <div style={{display: 'flex', alignItems: 'baseline', gap: 10}}>
                  <span style={{fontSize: 50, fontWeight: 800, letterSpacing: '-0.03em', color: 'var(--accent-hover)'}}>{metrics.optimized.stableCorrectCases}</span>
                  <span style={{fontSize: 21, fontWeight: 750, lineHeight: 1.2}}>of {metrics.cases} cases right in all three runs</span>
                </div>
                <div style={{marginTop: 4, fontSize: 16, color: 'var(--text-secondary)'}}>
                  baseline: {metrics.baseline.stableCorrectCases} of {metrics.cases}
                </div>
              </div>

              <div style={{marginTop: 'auto', paddingTop: 10, opacity: costIn, fontSize: 17, color: 'var(--text-secondary)', lineHeight: 1.3}}>
                ≈ ${metrics.optimized.costPerCheckUsd.toFixed(4)} per check · ${metrics.optimized.costPerRunUsd.toFixed(4)} per full run
              </div>
            </div>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
