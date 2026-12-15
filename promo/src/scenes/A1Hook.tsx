import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import result from '../data/result.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {label, tone} from '../theme';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A1 as VoiceClip;

const TRANSLATIONS = [
  'The climate has always changed.',
  "So today's warming can't be caused by humans.",
];

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const appear = (ms: number, startMs: number, distance = 16): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 340], [0, 1], clamp);
  return {
    opacity: t,
    transform: `translateY(${(1 - t) * distance}px) scale(${0.97 + 0.03 * t})`,
  };
};

const PulseWord: React.FC<{word: string; active: boolean; ms: number; color: string; soft: string}> = ({
  word,
  active,
  ms,
  color,
  soft,
}) => {
  const pulse = active ? 1 + 0.055 * Math.sin(ms / 95) : 1;
  return (
    <span
      style={{
        display: 'inline-block',
        padding: '0 6px',
        margin: '0 -2px',
        borderRadius: 8,
        color: active ? color : undefined,
        background: active ? soft : 'transparent',
        boxShadow: active ? `0 0 0 3px ${soft}` : 'none',
        transform: `scale(${pulse})`,
        fontWeight: active ? 700 : undefined,
      }}
    >
      {word}
    </span>
  );
};

export const A1Hook: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const firstHolds = findPhraseMs(clip, 'The first sentence holds', 0.5);
  const misleading = findPhraseMs(clip, 'but it is misleading', 0.58);
  const secondFalse = findPhraseMs(clip, 'The second is false', 0.68);
  const overall = findPhraseMs(clip, 'as a whole', 0.82);

  const s1State = ms >= misleading ? 2 : ms >= firstHolds ? 1 : 0;
  const s2State = ms >= secondFalse ? 1 : 0;
  const overallVisible = ms >= overall;

  const tone1 = s1State === 2 ? tone('true_but_misleading') : tone('true');
  const tone2 = tone('false');
  const toneOverall = tone('partially_false');

  const pulseActive = ms >= secondFalse && ms <= secondFalse + 1100;

  const [s1, s2] = result.statements;
  const original1 = s1.text;
  const original2 = s2.text;

  const highlight = (state: number, t: ReturnType<typeof tone>): React.CSSProperties => ({
    background: state > 0 ? t.bg : 'transparent',
    boxShadow: state > 0 ? `inset 0 -5px 0 0 ${t.fg}` : 'none',
    padding: '2px 6px',
    margin: '0 -6px',
    borderRadius: 8,
  });

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 88, top: 66, opacity: enter}}>
        <Brand size={44} />
      </div>
      <div
        style={{
          position: 'absolute',
          right: 88,
          top: 68,
          opacity: enter,
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          padding: '10px 18px',
          borderRadius: 999,
          background: 'var(--surface-raised)',
          border: '1px solid var(--border)',
          color: 'var(--text-secondary)',
          fontSize: 20,
          fontWeight: 600,
        }}
      >
        <span style={{width: 9, height: 9, borderRadius: 999, background: 'var(--border-strong)'}} />
        Illustrative example
      </div>

      <div
        className="card"
        style={{
          position: 'absolute',
          left: 150,
          right: 150,
          top: 180,
          bottom: 214,
          padding: '44px 64px 40px',
          display: 'flex',
          flexDirection: 'column',
          opacity: enter,
          transform: `translateY(${(1 - enter) * 24}px)`,
        }}
      >
        <div style={{display: 'flex', alignItems: 'center', gap: 18}}>
          <div
            style={{
              width: 64,
              height: 64,
              borderRadius: 999,
              background: 'var(--surface-selected)',
              border: '1px solid var(--border)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="8" r="4" stroke="#49607a" strokeWidth="1.8" />
              <path d="M4.5 20c1.4-3.6 4.2-5.2 7.5-5.2s6.1 1.6 7.5 5.2" stroke="#49607a" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
          </div>
          <div>
            <div style={{fontSize: 25, fontWeight: 700, lineHeight: 1.15}}>Social post</div>
            <div style={{fontSize: 20, color: 'var(--text-secondary)', marginTop: 2}}>@example · made for this film</div>
          </div>
          <div style={{flex: 1}} />
          <div
            style={{
              fontSize: 18,
              letterSpacing: '0.14em',
              textTransform: 'uppercase',
              fontWeight: 700,
              color: 'var(--text-secondary)',
            }}
          >
            Original · German
          </div>
        </div>

        <div
          style={{
            marginTop: 34,
            fontFamily: 'var(--font-display)',
            fontWeight: 560,
            fontSize: 64,
            lineHeight: 1.22,
            letterSpacing: '-0.012em',
            color: 'var(--text)',
          }}
        >
          <span style={highlight(s1State, tone1)}>{original1}</span>{' '}
          <span style={highlight(s2State, tone2)}>
            {original2.split('deshalb')[0]}
            <PulseWord
              word="deshalb"
              active={pulseActive}
              ms={ms}
              color={tone2.fg}
              soft={tone2.bg}
            />
            {original2.split('deshalb')[1]}
          </span>
        </div>

        <div
          style={{
            marginTop: 26,
            paddingTop: 22,
            borderTop: '1px dashed var(--border)',
          }}
        >
          <div
            style={{
              fontSize: 17,
              letterSpacing: '0.14em',
              textTransform: 'uppercase',
              fontWeight: 700,
              color: 'var(--text-secondary)',
              marginBottom: 10,
            }}
          >
            Translation · for this film
          </div>
          <div style={{fontSize: 33, lineHeight: 1.4, color: 'var(--text-secondary)', fontWeight: 450}}>
            <span style={highlight(s1State, tone1)}>{TRANSLATIONS[0]}</span>{' '}
            <span style={highlight(s2State, tone2)}>
              <PulseWord
                word="So"
                active={pulseActive}
                ms={ms}
                color={tone2.fg}
                soft={tone2.bg}
              />
              {TRANSLATIONS[1].slice(2)}
            </span>
          </div>
        </div>

        <div style={{flex: 1}} />

        <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
          <div style={{display: 'flex', gap: 14, flex: 1}}>
            <div
              style={{
                ...appear(ms, firstHolds),
                display: 'flex',
                alignItems: 'center',
                gap: 12,
                padding: '14px 20px',
                borderRadius: 14,
                background: tone1.soft,
                border: `1.5px solid ${tone1.border}`,
                color: tone1.fg,
                fontSize: 23,
                fontWeight: 700,
              }}
            >
              <span style={{fontSize: 17, opacity: 0.72, fontWeight: 700}}>Statement 1</span>
              {s1State === 2 ? label('true_but_misleading') : 'accurate'}
            </div>
            <div
              style={{
                ...appear(ms, secondFalse),
                display: 'flex',
                alignItems: 'center',
                gap: 12,
                padding: '14px 20px',
                borderRadius: 14,
                background: tone2.soft,
                border: `1.5px solid ${tone2.border}`,
                color: tone2.fg,
                fontSize: 23,
                fontWeight: 700,
              }}
            >
              <span style={{fontSize: 17, opacity: 0.72, fontWeight: 700}}>Statement 2</span>
              false
            </div>
          </div>
          <div
            style={{
              ...appear(ms, overall, 10),
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              padding: '12px 22px',
              borderRadius: 16,
              background: 'var(--surface-selected)',
              border: '2px solid var(--accent)',
              color: 'var(--accent-hover)',
              fontSize: 16,
              fontWeight: 800,
              letterSpacing: '0.1em',
              textTransform: 'uppercase',
            }}
          >
            Overall
            <span
              style={{
                fontSize: 26,
                letterSpacing: 0,
                textTransform: 'none',
                color: toneOverall.fg,
                background: toneOverall.bg,
                border: `1.5px solid ${toneOverall.border}`,
                borderRadius: 10,
                padding: '6px 14px',
                fontWeight: 800,
              }}
            >
              {label(result.overallVerdict)}
            </span>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
