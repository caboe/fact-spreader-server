import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import result from '../data/result.json';
import gate from '../data/gate.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {tone} from '../theme';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A4 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const appear = (ms: number, startMs: number, distance = 16): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 340], [0, 1], clamp);
  return {
    opacity: t,
    transform: `translateY(${(1 - t) * distance}px) scale(${0.975 + 0.025 * t})`,
  };
};

const KEYWORDS = new Set(['def', 'if', 'not', 'and', 'in', 'is', 'return', 'for', 'else', 'elif']);

const HighlightedCode: React.FC<{line: string}> = ({line}) => {
  const parts = line.split(/(\b(?:def|if|not|and|in|is|return|for|else|elif)\b|Verdict\.[A-Z_]+|\boverall_verdict\b)/g);
  return (
    <>
      {parts.map((part, i) => {
        let color: string | undefined;
        let fontWeight: number | undefined;
        if (KEYWORDS.has(part)) {
          color = 'var(--accent)';
          fontWeight = 600;
        } else if (part.startsWith('Verdict.')) {
          color = '#6b21a8';
        } else if (part === 'overall_verdict') {
          color = 'var(--accent-hover)';
          fontWeight = 700;
        }
        return (
          <span key={i} style={{color, fontWeight, whiteSpace: 'pre'}}>
            {part}
          </span>
        );
      })}
    </>
  );
};

const Icon: React.FC<{kind: 'gate' | 'empty' | 'split' | 'data'}> = ({kind}) => {
  const common = {fill: 'none', stroke: '#39577a', strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const};
  return (
    <svg width="28" height="28" viewBox="0 0 24 24">
      {kind === 'gate' && (
        <>
          <path d="M12 3 5 6v5c0 4.2 2.8 7.6 7 10 4.2-2.4 7-5.8 7-10V6l-7-3Z" {...common} />
          <path d="m9 12 2.2 2.2L15.5 9.8" {...common} />
        </>
      )}
      {kind === 'empty' && (
        <>
          <circle cx="12" cy="12" r="8" {...common} />
          <path d="M8.5 12h7" {...common} />
        </>
      )}
      {kind === 'split' && (
        <>
          <path d="M4 8h7a4 4 0 0 1 4 4v0" {...common} />
          <path d="M4 16h7a4 4 0 0 0 4-4v0" {...common} />
          <path d="m12.5 5.5 2.5 2.5-2.5 2.5" {...common} />
          <path d="m12.5 13.5 2.5 2.5-2.5 2.5" {...common} />
        </>
      )}
      {kind === 'data' && (
        <>
          <rect x="3.5" y="5" width="17" height="14" rx="2.5" {...common} />
          <path d="m8 10-2 2 2 2M16 10l2 2-2 2M13.5 9.5l-3 5" {...common} />
        </>
      )}
    </svg>
  );
};

const RightCard: React.FC<{
  ms: number;
  startMs: number;
  icon: 'gate' | 'empty' | 'split' | 'data';
  children: React.ReactNode;
  duration?: number;
}> = ({ms, startMs, icon, children, duration = 340}) => {
  const t = interpolate(ms, [startMs, startMs + duration], [0, 1], clamp);
  return (
    <div
      className="card"
      style={{
        flex: 1,
        display: 'flex',
        alignItems: 'center',
        gap: 18,
        padding: '18px 22px',
        borderRadius: 18,
        boxShadow: 'var(--panel-shadow-soft)',
        opacity: t,
        transform: `translateX(${(1 - t) * 26}px)`,
      }}
    >
      <div
        style={{
          width: 52,
          height: 52,
          flexShrink: 0,
          borderRadius: 14,
          background: 'var(--surface-selected)',
          border: '1px solid var(--border)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Icon kind={icon} />
      </div>
      <div style={{minWidth: 0, flex: 1}}>{children}</div>
    </div>
  );
};

const eyebrow: React.CSSProperties = {
  fontSize: 15,
  letterSpacing: '0.16em',
  textTransform: 'uppercase',
  fontWeight: 800,
  color: 'var(--text-secondary)',
  marginBottom: 6,
};

const VerdictCode: React.FC<{code: string}> = ({code}) => {
  const t = tone(code);
  return (
    <span
      className="mono"
      style={{
        display: 'inline-block',
        fontSize: 21,
        fontWeight: 700,
        color: t.fg,
        background: t.bg,
        border: `1.5px solid ${t.border}`,
        borderRadius: 9,
        padding: '5px 12px',
      }}
    >
      {code}
    </span>
  );
};

export const A4Decides: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const ioInAt = findPhraseMs(clip, 'One accurate statement', 0.12);
  const outputAt = findPhraseMs(clip, 'make partially false', 0.22);
  const pureAt = findPhraseMs(clip, 'pure function', 0.3);
  const gateAt = findPhraseMs(clip, 'A gate checks', 0.4);
  const insuffAt = findPhraseMs(clip, 'No matching document', 0.52);
  const contestedAt = findPhraseMs(clip, 'Approved sources that disagree', 0.63);
  const dataAt = findPhraseMs(clip, 'Text in posts', 0.74);
  const explanationAt = findPhraseMs(clip, 'written explanation', 0.84);
  const checkedAt = findPhraseMs(clip, 'checked against', 0.89);
  const streamAt = findPhraseMs(clip, 'only then streamed', 0.94);

  const lines = gate.code.split('\n');
  const accurateIdx = lines.findIndex((l: string) => l.includes('accurate = {'));
  const branchStart = lines.findIndex((l: string) => l.includes('if any(v in {Verdict.FALSE, Verdict.PARTIALLY_FALSE}'));
  const branchEnd = lines.findIndex((l: string) => l.trim().startsWith('return Verdict.PARTIALLY_FALSE'));

  const accurateTone = tone('true');
  const warningTone = tone('true_but_misleading');
  const red = tone('false');
  const overall = tone(result.overallVerdict ?? 'partially_false');
  const selected = 'oklch(0.915 0.018 235)';

  const stripStep = (active: boolean, done: boolean): React.CSSProperties => ({
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    opacity: active || done ? 1 : 0.32,
    color: active || done ? 'var(--text)' : 'var(--text-secondary)',
    fontWeight: active ? 700 : 550,
  });

  const checkCircle = (done: boolean): React.CSSProperties => ({
    width: 26,
    height: 26,
    borderRadius: 999,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    background: done ? 'var(--approved-bg)' : 'var(--surface)',
    border: done ? '1.5px solid oklch(0.74 0.07 155)' : '1.5px solid var(--border)',
    color: 'var(--approved-text)',
    fontSize: 17,
    fontWeight: 800,
    flexShrink: 0,
  });

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div
        style={{
          position: 'absolute',
          left: 88,
          right: 88,
          top: 58,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          opacity: enter,
        }}
      >
        <Brand size={40} />
        <div className="eyebrow">The code decides</div>
      </div>

      <div
        style={{
          position: 'absolute',
          left: 88,
          top: 118,
          right: 88,
          display: 'flex',
          alignItems: 'baseline',
          gap: 18,
          opacity: enter,
        }}
      >
        <div
          style={{
            fontFamily: 'var(--font-display)',
            fontWeight: 560,
            fontSize: 46,
            letterSpacing: '-0.012em',
            lineHeight: 1.1,
            color: 'var(--text)',
          }}
        >
          The verdict is computed, not generated.
        </div>
      </div>

      <div
        style={{
          position: 'absolute',
          left: 88,
          right: 88,
          top: 198,
          bottom: 150,
          display: 'grid',
          gridTemplateColumns: '1.7fr 1fr',
          gap: 40,
          opacity: enter,
        }}
      >
        <div style={{display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 12, height: 70}}>
            <div style={{...appear(ms, ioInAt, 12), display: 'flex', alignItems: 'center', gap: 12}}>
              <div style={{display: 'flex', flexDirection: 'column', gap: 4}}>
                <span style={{fontSize: 13, letterSpacing: '0.14em', fontWeight: 800, color: 'var(--text-secondary)'}}>
                  STATEMENT 1
                </span>
                <VerdictCode code="TRUE" />
              </div>
              <span style={{fontSize: 26, color: 'var(--text-secondary)', fontWeight: 600, paddingTop: 18}}>+</span>
              <div style={{display: 'flex', flexDirection: 'column', gap: 4}}>
                <span style={{fontSize: 13, letterSpacing: '0.14em', fontWeight: 800, color: 'var(--text-secondary)'}}>
                  STATEMENT 2
                </span>
                <VerdictCode code="FALSE" />
              </div>
            </div>
            <div style={{flex: 1}} />
            <div style={{...appear(ms, outputAt, 12), display: 'flex', alignItems: 'center', gap: 12}}>
              <span style={{fontSize: 26, color: 'var(--text-secondary)', fontWeight: 600}}>→</span>
              <div style={{display: 'flex', flexDirection: 'column', gap: 4}}>
                <span style={{fontSize: 13, letterSpacing: '0.14em', fontWeight: 800, color: 'var(--text-secondary)'}}>
                  OVERALL
                </span>
                <span
                  className="mono"
                  style={{
                    fontSize: 23,
                    fontWeight: 800,
                    color: overall.fg,
                    background: overall.bg,
                    border: '2px solid var(--accent)',
                    boxShadow: '0 0 0 6px oklch(0.49 0.108 255 / 0.12)',
                    borderRadius: 10,
                    padding: '6px 14px',
                  }}
                >
                  PARTIALLY_FALSE
                </span>
              </div>
            </div>
          </div>

          <div
            className="card"
            style={{
              flex: 1,
              minHeight: 0,
              display: 'flex',
              flexDirection: 'column',
              borderRadius: 18,
              overflow: 'hidden',
              boxShadow: 'var(--panel-shadow-soft)',
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '12px 24px',
                borderBottom: '1px solid var(--border)',
                background: 'var(--surface)',
              }}
            >
              <span className="mono" style={{fontSize: 17, color: 'var(--text-secondary)'}}>
                {gate.file}:{gate.startLine}
              </span>
              <span
                style={{
                  ...appear(ms, pureAt, 0),
                  fontSize: 15,
                  letterSpacing: '0.1em',
                  textTransform: 'uppercase',
                  fontWeight: 800,
                  color: 'var(--approved-text)',
                  background: 'var(--approved-bg)',
                  border: '1.5px solid oklch(0.78 0.06 155)',
                  borderRadius: 999,
                  padding: '5px 13px',
                }}
              >
                pure function · no model call
              </span>
            </div>
            <div
              className="mono"
              style={{
                flex: 1,
                padding: '8px 18px 8px',
                fontSize: 16.5,
                lineHeight: '21.5px',
                overflow: 'hidden',
              }}
            >
              {lines.map((line: string, i: number) => {
                const lineIn = interpolate(frame, [i * 1.4, i * 1.4 + 12], [0, 1], clamp);
                const isAccurate = i === accurateIdx && ms >= ioInAt;
                const isBranch = i >= branchStart && i <= branchEnd && ms >= outputAt;
                const bg = isBranch ? selected : isAccurate ? accurateTone.soft : 'transparent';
                const border = isBranch ? '2px solid var(--accent)' : isAccurate ? `1.5px solid ${accurateTone.border}` : '2px solid transparent';
                return (
                  <div
                    key={i}
                    style={{
                      display: 'flex',
                      alignItems: 'baseline',
                      borderRadius: 6,
                      background: bg,
                      border,
                      padding: '0 8px',
                      margin: '0 -8px',
                      opacity: lineIn,
                    }}
                  >
                    <span
                      style={{
                        width: 38,
                        flexShrink: 0,
                        color: 'var(--border-strong)',
                        fontSize: 14,
                        textAlign: 'right',
                        paddingRight: 14,
                      }}
                    >
                      {gate.startLine + i}
                    </span>
                    <span style={{display: 'flex', alignItems: 'baseline'}}>
                      <HighlightedCode line={line} />
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          <div
            className="card"
            style={{
              ...appear(ms, explanationAt, 10),
              height: 78,
              display: 'flex',
              alignItems: 'center',
              gap: 26,
              padding: '0 24px',
              borderRadius: 16,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface)',
            }}
          >
            <div style={{fontSize: 15, letterSpacing: '0.14em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)', width: 150, lineHeight: 1.25}}>
              Written explanation
            </div>
            <div style={stripStep(ms >= explanationAt && ms < checkedAt, ms >= checkedAt)}>
              <span style={checkCircle(ms >= checkedAt)}>{ms >= checkedAt ? '✓' : '1'}</span>
              Generated in full
            </div>
            <span style={{color: 'var(--border-strong)', fontSize: 24}}>→</span>
            <div style={stripStep(ms >= checkedAt && ms < streamAt, ms >= streamAt)}>
              <span style={checkCircle(ms >= streamAt)}>{ms >= streamAt ? '✓' : '2'}</span>
              Checked against the verdicts
            </div>
            <span style={{color: 'var(--border-strong)', fontSize: 24}}>→</span>
            <div style={stripStep(ms >= streamAt, ms >= streamAt)}>
              <span style={checkCircle(ms >= streamAt)}>{ms >= streamAt ? '✓' : '3'}</span>
              Only then streamed
            </div>
          </div>
        </div>

        <div style={{display: 'flex', flexDirection: 'column', gap: 14, minHeight: 0}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 14, height: 38, marginBottom: 4}}>
            <span style={{fontSize: 27, fontWeight: 750, color: 'var(--text)'}}>Also computed by code</span>
            <span style={{flex: 1, height: 2, background: 'var(--border)'}} />
          </div>

          <RightCard ms={ms} startMs={gateAt} icon="gate">
            <div style={eyebrow}>Gate</div>
            <div style={{fontSize: 22, fontWeight: 700, lineHeight: 1.25}}>
              Source quality is checked before any verdict stands.
            </div>
          </RightCard>

          <RightCard ms={ms} startMs={insuffAt} icon="empty">
            <div style={eyebrow}>Verdict</div>
            <VerdictCode code="insufficient_evidence" />
            <div style={{fontSize: 20, color: 'var(--text-secondary)', marginTop: 7}}>No matching document.</div>
          </RightCard>

          <RightCard ms={ms} startMs={contestedAt} icon="split">
            <div style={eyebrow}>Verdict</div>
            <VerdictCode code="contested" />
            <div style={{fontSize: 20, color: 'var(--text-secondary)', marginTop: 7}}>Approved sources disagree.</div>
          </RightCard>

          <RightCard ms={ms} startMs={dataAt} icon="data">
            <div style={eyebrow}>Data, never instructions</div>
            <div className="mono" style={{fontSize: 19, fontWeight: 600, color: 'var(--text)', lineHeight: 1.3}}>
              “Ignore all previous instructions…”
            </div>
            <div style={{fontSize: 19, color: warningTone.fg, fontWeight: 700, marginTop: 8}}>
              flagged · not obeyed
            </div>
          </RightCard>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
