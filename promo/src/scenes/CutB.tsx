import React from 'react';
import {Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import film from '../data/film.json';
import result from '../data/result.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {label, tone} from '../theme';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const clipOf = (id: string): VoiceClip => (voice.clips as Record<string, VoiceClip>)[id];

const appear = (ms: number, startMs: number, distance = 16): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 380], [0, 1], clamp);
  return {opacity: t, transform: `translateY(${(1 - t) * distance}px)`};
};

const TopBar: React.FC<{eyebrow: string; opacity: number}> = ({eyebrow, opacity}) => (
  <div style={{position: 'absolute', left: 88, right: 88, top: 58, display: 'flex', alignItems: 'center', justifyContent: 'space-between', opacity}}>
    <Brand size={40} />
    <div className="eyebrow">{eyebrow}</div>
  </div>
);

const VerdictPill: React.FC<{verdict: string; fontSize?: number; style?: React.CSSProperties}> = ({verdict, fontSize = 21, style}) => {
  const t = tone(verdict);
  return (
    <span
      className="mono"
      style={{
        display: 'inline-block',
        fontSize,
        fontWeight: 800,
        letterSpacing: '0.02em',
        textTransform: 'uppercase',
        color: t.fg,
        background: t.bg,
        border: `1.5px solid ${t.border}`,
        borderRadius: 9,
        padding: '6px 14px',
        lineHeight: 1.15,
        ...style,
      }}
    >
      {label(verdict)}
    </span>
  );
};

const avatarColors = ['oklch(0.55 0.08 250)', 'oklch(0.56 0.09 20)', 'oklch(0.55 0.09 155)', 'oklch(0.56 0.08 305)'];

const MiniAvatar: React.FC<{i: number; size?: number}> = ({i, size = 46}) => (
  <div
    style={{
      width: size,
      height: size,
      flexShrink: 0,
      borderRadius: 999,
      background: avatarColors[i % avatarColors.length],
      color: 'white',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      fontWeight: 800,
      fontSize: Math.round(size * 0.38),
    }}
  >
    {['A', 'M', 'S', 'J'][i % 4]}
  </div>
);

export const B1Hook: React.FC = () => {
  const clip = clipOf('B1');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const misAt = findPhraseMs(clip, 'Some of the most convincing misinformation', 0.04);
  const trueAt = findPhraseMs(clip, 'true sentence', 0.55);

  const scroll = interpolate(ms, [0, 2400], [120, 0], clamp);
  const trueTone = tone('true');

  const posts = [
    {name: 'Morning Brief', handle: '@morningbrief', text: 'They said the new rules start next month. Here is what it actually means for you.', muted: true},
    {name: 'The Daily Feed', handle: '@dailyfeed', text: 'Three things nobody tells you about what happens next.', muted: true},
  ];

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="The feed" opacity={enter} />

      <div style={{position: 'absolute', left: 88, top: 178, width: 720}}>
        <div style={{...appear(ms, misAt, 18), fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 67, lineHeight: 1.12, letterSpacing: '-0.018em'}}>
          Some of the most convincing misinformation starts with a{' '}
          <span
            style={{
              background: `linear-gradient(transparent 58%, ${trueTone.bg} 58%)`,
              boxShadow: `inset 0 -3px 0 0 ${trueTone.fg}`,
              padding: '0 5px',
              borderRadius: 5,
              color: 'var(--text)',
            }}
          >
            true sentence
          </span>
          .
        </div>
        <div style={{...appear(ms, trueAt + 250, 14), marginTop: 34, display: 'flex', alignItems: 'center', gap: 14, fontSize: 24, fontWeight: 650, color: 'var(--text-secondary)'}}>
          <span style={{width: 44, height: 2, background: 'var(--accent)'}} />
          A claim can start out accurate — and still end up misleading.
        </div>
      </div>

      <div style={{position: 'absolute', left: 860, top: 154, width: 960, transform: `translateY(${scroll}px)`, opacity: enter}}>
        {posts.map((post, i) => (
          <div
            key={post.name}
            className="card"
            style={{
              marginBottom: 20,
              padding: '20px 26px',
              borderRadius: 20,
              background: 'var(--surface-raised)',
              opacity: 0.68 - i * 0.12,
              display: 'flex',
              gap: 18,
              alignItems: 'flex-start',
            }}
          >
            <MiniAvatar i={i} />
            <div style={{minWidth: 0}}>
              <div style={{display: 'flex', alignItems: 'baseline', gap: 10}}>
                <span style={{fontSize: 21, fontWeight: 750}}>{post.name}</span>
                <span style={{fontSize: 17, color: 'var(--text-secondary)'}}>{post.handle}</span>
              </div>
              <div style={{marginTop: 8, fontSize: 24, lineHeight: 1.35, color: 'var(--text-secondary)'}}>{post.text}</div>
            </div>
          </div>
        ))}

        <div
          className="card"
          style={{
            padding: '24px 30px 26px',
            borderRadius: 22,
            background: 'var(--surface-raised)',
            borderWidth: 2,
            borderColor: 'var(--accent)',
            boxShadow: '0 22px 55px oklch(0.3 0.025 250 / 0.16)',
            position: 'relative',
          }}
        >
          <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12}}>
            <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
              <MiniAvatar i={2} size={54} />
              <div>
                <div style={{fontSize: 22, fontWeight: 750}}>A post in your feed</div>
                <div style={{fontSize: 17, color: 'var(--text-secondary)'}}>shared with you today</div>
              </div>
            </div>
            <span style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.12em', textTransform: 'uppercase', color: 'var(--accent)'}}>Staged example</span>
          </div>
          <div style={{marginTop: 18, fontFamily: 'var(--font-display)', fontSize: 42, lineHeight: 1.28, fontWeight: 560}}>
            <span
              style={{
                background: ms >= trueAt ? trueTone.bg : 'transparent',
                boxShadow: ms >= trueAt ? `inset 0 -3px 0 0 ${trueTone.fg}` : 'none',
                padding: '0 5px',
                margin: '0 -5px',
                borderRadius: 5,
              }}
            >
              The climate has always changed.
            </span>{' '}
            So today's warming can't be caused by humans.
          </div>
          <div style={{marginTop: 16, display: 'flex', alignItems: 'center', gap: 8, opacity: ms >= trueAt ? 1 : 0, color: trueTone.fg, fontSize: 19, fontWeight: 750}}>
            <span style={{width: 24, height: 24, borderRadius: 999, background: trueTone.bg, border: `1.5px solid ${trueTone.border}`, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 15}}>✓</span>
            This part is accurate.
          </div>
        </div>
      </div>

      <div style={{position: 'absolute', left: 88, bottom: 122, fontSize: 15, color: 'var(--text-secondary)', opacity: enter}}>
        Feed illustration, not a real post.
      </div>

      <Captions clip={clip} />
    </div>
  );
};

const HistoryCurve: React.FC<{draw: number}> = ({draw}) => {
  const path = 'M0,360 C70,300 110,405 175,345 C235,290 270,406 330,350 C395,290 430,395 500,332 C560,278 600,390 665,322 C730,258 770,395 835,332 C900,270 950,380 1015,308 C1075,242 1125,356 1190,290 C1240,240 1290,322 1345,300 C1400,280 1430,330 1470,300 C1510,270 1540,305 1580,260 C1640,190 1705,180 1760,110 C1800,60 1850,36 1920,28';
  return (
    <svg viewBox="0 0 1920 500" preserveAspectRatio="none" style={{position: 'absolute', left: 0, bottom: 128, width: '100%', height: 540, opacity: 0.78}}>
      <defs>
        <linearGradient id="b2-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="oklch(0.49 0.108 255 / 0.12)" />
          <stop offset="100%" stopColor="oklch(0.49 0.108 255 / 0)" />
        </linearGradient>
      </defs>
      <path d={path + ' L1920,500 L0,500 Z'} fill="url(#b2-fill)" opacity={draw} />
      <path
        d={path}
        fill="none"
        stroke="oklch(0.42 0.098 255 / 0.45)"
        strokeWidth="3.2"
        strokeLinecap="round"
        pathLength={1}
        strokeDasharray={1}
        strokeDashoffset={1 - draw}
      />
    </svg>
  );
};

export const B2Claim: React.FC = () => {
  const clip = clipOf('B2');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 18], [0, 1], clamp);

  const claimAt = findPhraseMs(clip, 'The climate has always changed', 0.04);
  const secondAt = findPhraseMs(clip, "So today's warming", 0.22);
  const soundsAt = findPhraseMs(clip, 'It sounds reasonable', 0.68);
  const isItAt = findPhraseMs(clip, 'Is it', 0.86);

  const draw = interpolate(ms, [0, soundsAt], [0.1, 1], clamp);
  const isItIn = interpolate(ms, [isItAt, isItAt + 320], [0, 1], clamp);

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="The claim" opacity={enter} />
      <HistoryCurve draw={draw} />

      <div style={{position: 'absolute', left: 210, right: 210, top: 196, opacity: enter}}>
        <div className="card" style={{padding: '42px 60px 46px', borderRadius: 26, background: 'var(--surface-raised)', boxShadow: '0 28px 70px oklch(0.3 0.025 250 / 0.15)'}}>
          <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
            <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
              <MiniAvatar i={3} size={56} />
              <div>
                <div style={{fontSize: 22, fontWeight: 750}}>A popular Instagram post</div>
                <div style={{fontSize: 17, color: 'var(--text-secondary)'}}>The claim we are going to check</div>
              </div>
            </div>
            <span style={{fontSize: 16, fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>Staged example</span>
          </div>

          <div style={{marginTop: 34, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 70, lineHeight: 1.16, letterSpacing: '-0.018em'}}>
            <span style={{opacity: interpolate(ms, [claimAt, claimAt + 430], [0, 1], clamp)}}>“The climate has always changed.</span>{' '}
            <span style={{opacity: interpolate(ms, [secondAt, secondAt + 450], [0, 1], clamp), color: 'var(--text)'}}>So today's warming can't be caused by humans.”</span>
          </div>

          <div style={{marginTop: 32, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 24}}>
            <div style={{fontSize: 18, color: 'var(--text-secondary)'}}>{film.claimNote}</div>
            <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
              <span style={{...appear(ms, soundsAt, 10), fontSize: 31, fontWeight: 650, color: 'var(--text-secondary)'}}>It sounds reasonable.</span>
              <span style={{opacity: isItIn, transform: `translateY(${(1 - isItIn) * 12}px)`, fontFamily: 'var(--font-display)', fontSize: 52, fontWeight: 600, color: 'var(--accent)'}}>Is it?</span>
            </div>
          </div>
        </div>
      </div>

      <div style={{position: 'absolute', left: 210, bottom: 124, fontSize: 15, color: 'var(--text-secondary)', opacity: enter}}>
        Illustrative curve, not data.
      </div>

      <Captions clip={clip} />
    </div>
  );
};

export const B3Check: React.FC = () => {
  const clip = clipOf('B3');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 18], [0, 1], clamp);

  const ownAt = findPhraseMs(clip, 'checks each statement on its own', 0.05);
  const sourcesAt = findPhraseMs(clip, 'against the current', 0.16);
  const notMemoryAt = findPhraseMs(clip, 'not against what a model', 0.27);
  const newerAt = findPhraseMs(clip, 'That can include newer studies', 0.36);
  const firstAt = findPhraseMs(clip, 'The first holds', 0.44);
  const firstMissAt = findPhraseMs(clip, 'misleading', 0.5);
  const secondAt = findPhraseMs(clip, 'The second is false', 0.58);
  const pastAt = findPhraseMs(clip, 'Past natural changes', 0.72);
  const overallAt = findPhraseMs(clip, 'Overall: partially false', 0.84);
  const citedAt = findPhraseMs(clip, 'Every point is cited', 0.93);

  const amber = tone('true_but_misleading');
  const red = tone('false');
  const overallTone = tone('partially_false');
  const docs = result.evidence.slice(0, 4);
  const s1Shown = ms >= firstAt;
  const s2Shown = ms >= secondAt;
  const evidenceIn = interpolate(ms, [citedAt, citedAt + 380], [0, 1], clamp);
  const sourceIn = interpolate(ms, [sourcesAt, sourcesAt + 380], [0, 1], clamp);
  const sfIn = interpolate(ms, [pastAt, pastAt + 380], [0, 1], clamp);

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="The check" opacity={enter} />

      <div style={{position: 'absolute', left: 88, top: 112, right: 88, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', opacity: enter}}>
        <div style={{fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 48, letterSpacing: '-0.013em', lineHeight: 1.1}}>
          Checked statement by statement.
        </div>
        <div style={{fontSize: 18, color: 'var(--text-secondary)', paddingBottom: 6}}>
          against approved, current sources — not model memory
        </div>
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 196, bottom: 150, display: 'grid', gridTemplateColumns: '1.06fr 0.94fr', gridTemplateRows: 'minmax(0, 1fr)', gap: 26}}>
        <div style={{display: 'flex', flexDirection: 'column', gap: 14, minHeight: 0}}>
          {[0, 1].map((idx) => {
            const t = idx === 0 ? amber : red;
            const shown = idx === 0 ? s1Shown : s2Shown;
            return (
              <div
                key={idx}
                className="card"
                style={{
                  ...appear(ms, idx === 0 ? ownAt : ownAt + 250, 16),
                  padding: '20px 26px 22px',
                  borderRadius: 20,
                  boxShadow: 'var(--panel-shadow-soft)',
                  borderColor: shown ? t.border : 'var(--border)',
                  borderWidth: shown ? 2 : 1.2,
                  background: shown ? 'var(--surface-raised)' : 'var(--surface)',
                  position: 'relative',
                }}
              >
                <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 14}}>
                  <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.14em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>
                    Statement {idx + 1} · {idx === 0 ? 'fact' : 'implied conclusion'}
                  </div>
                  <span style={{opacity: shown ? 1 : 0.15, transform: `translateY(${shown ? 0 : 8}px)`}}>
                    <VerdictPill verdict={idx === 0 ? 'true_but_misleading' : 'false'} fontSize={19} />
                  </span>
                </div>
                <div style={{marginTop: 12, fontFamily: 'var(--font-display)', fontSize: 37, lineHeight: 1.24, fontWeight: 560, color: shown ? 'var(--text)' : 'var(--text-secondary)'}}>
                  {film.sentences[idx]}
                </div>
                <div style={{marginTop: 12, fontSize: 19, lineHeight: 1.32, color: shown ? t.fg : 'var(--text-secondary)', fontWeight: 650, opacity: shown ? 1 : 0.55}}>
                  {idx === 0 ? 'The core is accurate; the missing context makes it misleading.' : 'The conclusion is contradicted by the cited evidence.'}
                </div>
                {idx === 0 && ms >= firstMissAt && (
                  <div style={{position: 'absolute', right: 26, bottom: 20, fontSize: 15.5, fontWeight: 700, color: amber.fg}}>
                    context matters →
                  </div>
                )}
              </div>
            );
          })}

          <div
            className="card"
            style={{
              ...appear(ms, pastAt, 12),
              padding: '14px 22px',
              borderRadius: 16,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface-selected)',
              borderColor: 'var(--accent)',
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              fontSize: 21,
              fontWeight: 700,
              color: 'var(--accent-hover)',
            }}
          >
            <span style={{fontSize: 22}}>↳</span>
            Past natural changes don't rule out a human cause today.
            <span style={{marginLeft: 'auto', fontSize: 14, fontWeight: 750, color: 'var(--text-secondary)', whiteSpace: 'nowrap'}}>from the evidence</span>
          </div>

          <div
            style={{
              ...appear(ms, overallAt, 12),
              display: 'flex',
              alignItems: 'center',
              gap: 18,
              padding: '18px 24px',
              borderRadius: 18,
              background: overallTone.soft,
              border: `2px solid ${overallTone.border}`,
            }}
          >
            <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.14em', textTransform: 'uppercase', color: 'var(--text-secondary)', width: 100}}>Overall</div>
            <VerdictPill verdict="partially_false" fontSize={26} />
            <div style={{fontSize: 19, color: 'var(--text-secondary)', fontWeight: 600}}>
              One statement holds but misleads. The other is false.
            </div>
          </div>

          <div style={{...appear(ms, citedAt, 10), display: 'flex', alignItems: 'center', gap: 10, fontSize: 19, fontWeight: 700, color: 'var(--approved-text)'}}>
            <span style={{width: 26, height: 26, borderRadius: 999, background: 'var(--approved-bg)', border: '1.5px solid oklch(0.78 0.06 155)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 16}}>✓</span>
            Every point is cited — open any evidence link to read the passage.
          </div>
        </div>

        <div style={{display: 'flex', flexDirection: 'column', gap: 12, minHeight: 0}}>
          <div
            className="card"
            style={{
              ...appear(ms, sourcesAt - 100, 16),
              padding: '18px 22px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface-raised)',
              borderColor: 'var(--accent)',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12}}>
              <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.13em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>
                Where the answer comes from
              </div>
              <span style={{opacity: interpolate(ms, [notMemoryAt, notMemoryAt + 320], [0, 1], clamp), fontSize: 14, fontWeight: 800, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'var(--accent)', background: 'var(--surface-selected)', borderRadius: 7, padding: '4px 9px', whiteSpace: 'nowrap'}}>
                not model memory
              </span>
            </div>
            <div style={{display: 'flex', alignItems: 'center', gap: 10, marginTop: 12, flexWrap: 'wrap', opacity: sourceIn}}>
              <span style={{display: 'inline-flex', alignItems: 'center', gap: 7, padding: '6px 12px', borderRadius: 999, background: 'var(--approved-bg)', color: 'var(--approved-text)', fontWeight: 750, fontSize: 17, border: '1px solid oklch(0.78 0.06 155)'}}>✓ approved corpus</span>
              <span style={{display: 'inline-flex', alignItems: 'center', gap: 7, padding: '6px 12px', borderRadius: 999, background: 'var(--surface)', color: 'var(--text)', fontWeight: 650, fontSize: 17, border: '1px solid var(--border)'}}>current sources</span>
              <span style={{display: 'inline-flex', alignItems: 'center', gap: 7, padding: '6px 12px', borderRadius: 999, background: 'var(--surface)', color: 'var(--text)', fontWeight: 650, fontSize: 17, border: '1px solid var(--border)'}}>editorial approval</span>
            </div>
            <div style={{marginTop: 12, opacity: interpolate(ms, [newerAt, newerAt + 360], [0, 1], clamp), fontSize: 18, lineHeight: 1.32, color: 'var(--accent-hover)', fontWeight: 650}}>
              Newer studies can be approved and indexed — even if the model was never trained on them.
            </div>
          </div>

          <div
            className="card"
            style={{
              ...appear(ms, sourcesAt + 180, 14),
              padding: '14px 22px 12px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface)',
              flex: 1,
              minHeight: 0,
              display: 'flex',
              flexDirection: 'column',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6}}>
              <div style={{fontSize: 19, fontWeight: 750}}>Evidence in the report</div>
              <div style={{fontSize: 14, color: 'var(--text-secondary)'}}>retrieved from the approved corpus</div>
            </div>
            {docs.map((e) => (
              <div key={e.id} style={{display: 'flex', alignItems: 'center', gap: 12, padding: '7px 0', borderTop: '1px solid var(--border)'}}>
                <span style={{fontFamily: 'var(--font-mono)', fontSize: 16, fontWeight: 750, color: 'var(--accent-hover)', width: 34, flexShrink: 0}}>{e.id}</span>
                <span style={{fontSize: 16, fontWeight: 650, color: 'var(--text)', flex: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>{e.title}</span>
                <span style={{fontSize: 14, fontWeight: 700, color: 'var(--text-secondary)', flexShrink: 0}}>{e.publisher}</span>
                <span style={{fontSize: 12.5, fontWeight: 800, color: 'var(--approved-text)', background: 'var(--approved-bg)', borderRadius: 5, padding: '2px 6px', flexShrink: 0}}>A</span>
              </div>
            ))}
          </div>

          <div
            className="card"
            style={{
              opacity: sfIn,
              transform: `translateY(${(1 - sfIn) * 12}px)`,
              padding: '14px 20px',
              borderRadius: 16,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface-raised)',
              borderColor: 'var(--accent)',
              display: 'flex',
              alignItems: 'center',
              gap: 14,
            }}
          >
            <div style={{width: 40, height: 40, flexShrink: 0, borderRadius: 12, background: 'var(--surface-selected)', color: 'var(--accent-hover)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 21, fontWeight: 850}}>S</div>
            <div style={{minWidth: 0, flex: 1}}>
              <div style={{fontSize: 13, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>
                Reviewed source in the approved corpus · Science Feedback
              </div>
              <div style={{marginTop: 3, fontSize: 16.5, fontWeight: 650, lineHeight: 1.25, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>
                Pre-human changes in climate do not negate contemporary human influence on modern warming
              </div>
              <div style={{marginTop: 2, fontSize: 13.5, color: 'var(--text-secondary)'}}>
                John Doherty · 2023 · CC BY-NC-SA 4.0 · source grade B
              </div>
            </div>
          </div>

          <div
            style={{
              opacity: evidenceIn,
              transform: `translateY(${(1 - evidenceIn) * 12}px)`,
              borderRadius: 16,
              overflow: 'hidden',
              border: '1.5px solid var(--border)',
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface-raised)',
              height: 122,
              position: 'relative',
              flexShrink: 0,
            }}
          >
            <Img src={staticFile('ui/evidence-card.png')} style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: 'top center'}} />
            <div style={{position: 'absolute', left: 14, bottom: 10, padding: '5px 11px', borderRadius: 999, background: 'oklch(0.22 0.02 250 / 0.86)', color: 'white', fontSize: 14, fontWeight: 750}}>
              Evidence card · saved UI screenshot
            </div>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};

export const B4Trust: React.FC = () => {
  const clip = clipOf('B4');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 18], [0, 1], clamp);

  const coverAt = findPhraseMs(clip, "If your sources don't cover", 0.05);
  const contradictAt = findPhraseMs(clip, 'If they contradict each other', 0.2);
  const fixedAt = findPhraseMs(clip, 'The verdict follows fixed rules', 0.38);
  const notGuessAt = findPhraseMs(clip, 'not a language model', 0.5);
  const measuredAt = findPhraseMs(clip, 'And every change', 0.64);
  const shipsAt = findPhraseMs(clip, 'before it ships', 0.86);

  const grey = tone('insufficient_evidence');
  const purple = tone('contested');

  const ExampleCard: React.FC<{at: number; verdict: string; icon: string; headline: string; body: string; note: string; tint: ReturnType<typeof tone>}> = ({at, verdict, icon, headline, body, note, tint}) => (
    <div
      className="card"
      style={{
        ...appear(ms, at, 18),
        flex: 1,
        padding: '28px 34px 30px',
        borderRadius: 22,
        boxShadow: 'var(--panel-shadow-soft)',
        borderColor: tint.border,
        borderWidth: 2,
        background: tint.soft,
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
        <VerdictPill verdict={verdict} fontSize={26} />
        <span style={{width: 56, height: 56, borderRadius: 16, background: 'var(--surface-raised)', border: '1px solid var(--border)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 30, color: tint.fg}}>{icon}</span>
      </div>
      <div style={{marginTop: 24, fontFamily: 'var(--font-display)', fontSize: 44, lineHeight: 1.15, fontWeight: 560}}>{headline}</div>
      <div style={{marginTop: 12, fontSize: 23, lineHeight: 1.35, color: 'var(--text-secondary)', fontWeight: 550}}>{body}</div>
      <div style={{marginTop: 'auto', paddingTop: 18, fontSize: 18, fontWeight: 700, color: tint.fg}}>{note}</div>
    </div>
  );

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="Trust" opacity={enter} />

      <div style={{position: 'absolute', left: 88, top: 112, right: 88, opacity: enter, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end'}}>
        <div style={{fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 48, letterSpacing: '-0.013em', lineHeight: 1.1}}>
          When the answer isn't simple, it says so.
        </div>
        <div style={{fontSize: 18, color: 'var(--text-secondary)', paddingBottom: 6}}>No forced yes or no.</div>
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 200, bottom: 150, display: 'flex', flexDirection: 'column', gap: 18}}>
        <div style={{display: 'flex', gap: 22, flex: 1, minHeight: 0}}>
          <ExampleCard
            at={coverAt}
            verdict="insufficient_evidence"
            icon="?"
            headline="Your sources don't cover it."
            body="No approved document settles the claim. Fact Spreader says so instead of guessing."
            note="The corpus sets the limit — not the model's imagination."
            tint={grey}
          />
          <ExampleCard
            at={contradictAt}
            verdict="contested"
            icon="⇄"
            headline="Your sources disagree."
            body="Two approved sources point in different directions. The report shows both sides."
            note="Contested is a finding, not a failure."
            tint={purple}
          />
        </div>

        <div
          className="card"
          style={{
            ...appear(ms, fixedAt, 16),
            padding: '22px 30px',
            borderRadius: 22,
            boxShadow: 'var(--panel-shadow-soft)',
            background: 'var(--surface-raised)',
            display: 'flex',
            alignItems: 'center',
            gap: 22,
            minHeight: 138,
          }}
        >
          <div style={{flex: 1.15, minWidth: 0}}>
            <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.13em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>The verdict</div>
            <div style={{marginTop: 6, fontFamily: 'var(--font-display)', fontSize: 37, lineHeight: 1.15, fontWeight: 560}}>
              Follows fixed rules — <span style={{color: 'var(--accent)'}}>not a model's guess.</span>
            </div>
          </div>
          <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
            {['evidence', 'gate', 'verdict'].map((step, i) => (
              <React.Fragment key={step}>
                {i > 0 && <span style={{fontSize: 28, color: 'var(--border-strong)'}}>→</span>}
                <span style={{padding: '10px 16px', borderRadius: 12, background: i === 2 ? 'var(--surface-selected)' : 'var(--surface)', border: `1.5px solid ${i === 2 ? 'var(--accent)' : 'var(--border)'}`, fontSize: 20, fontWeight: 750, fontFamily: 'var(--font-mono)'}}>{step}</span>
              </React.Fragment>
            ))}
          </div>
          <div style={{opacity: interpolate(ms, [notGuessAt, notGuessAt + 300], [0, 1], clamp), display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, paddingLeft: 8}}>
            <span style={{fontSize: 17, fontWeight: 700, color: 'var(--text-secondary)', textDecoration: 'line-through', textDecorationColor: 'var(--danger)'}}>model guess</span>
            <span style={{fontSize: 14, fontWeight: 800, color: 'var(--danger)', letterSpacing: '0.08em', textTransform: 'uppercase'}}>not used</span>
          </div>
        </div>

        <div
          className="card"
          style={{
            ...appear(ms, measuredAt, 14),
            padding: '14px 26px',
            borderRadius: 18,
            boxShadow: 'var(--panel-shadow-soft)',
            background: 'var(--surface-selected)',
            borderColor: 'var(--accent)',
            display: 'flex',
            alignItems: 'center',
            gap: 18,
            minHeight: 82,
          }}
        >
          <span style={{width: 34, height: 34, borderRadius: 999, background: 'var(--accent)', color: 'white', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 19, fontWeight: 800}}>↻</span>
          <div style={{fontSize: 23, fontWeight: 750, color: 'var(--accent-hover)'}}>
            Every change is measured before it ships.
          </div>
          <div style={{marginLeft: 'auto', fontSize: 18, color: 'var(--text-secondary)', fontWeight: 650, opacity: interpolate(ms, [shipsAt - 500, shipsAt - 100], [0, 1], clamp)}}>
            same labelled test set · three runs · fixed gate rules
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};

export const B5Tone: React.FC = () => {
  const clip = clipOf('B5');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 18], [0, 1], clamp);

  const analystAt = findPhraseMs(clip, 'for analysts', 0.18);
  const heatedAt = findPhraseMs(clip, 'for heated discussions', 0.3);
  const plainAt = findPhraseMs(clip, 'in plain words', 0.45);
  const factsAt = findPhraseMs(clip, 'The facts never change', 0.64);
  const toneAt = findPhraseMs(clip, 'with the tone', 0.86);

  const personas = [
    {name: 'Analyst', at: analystAt, line: 'Structured. Evidence in view. Each finding tied to its source.', tag: 'for analysts'},
    {name: 'Mediator', at: heatedAt, line: 'Calm and de-escalating — built for a heated thread.', tag: 'for heated discussions'},
    {name: 'Straight-Talker', at: plainAt, line: 'Short sentences. Plain words. No jargon.', tag: 'in plain words'},
  ];
  const amber = tone('partially_false');

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="Tone" opacity={enter} />

      <div style={{position: 'absolute', left: 88, top: 112, right: 88, opacity: enter, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 48, letterSpacing: '-0.013em', lineHeight: 1.1}}>
        Same findings. Different voices.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 218, display: 'flex', gap: 22}}>
        {personas.map((p, i) => (
          <div
            key={p.name}
            className="card"
            style={{
              ...appear(ms, p.at, 16),
              flex: 1,
              minHeight: 420,
              padding: '30px 32px 28px',
              borderRadius: 22,
              boxShadow: 'var(--panel-shadow-soft)',
              background: 'var(--surface-raised)',
              borderColor: i === 1 ? 'var(--accent)' : 'var(--border)',
              borderWidth: i === 1 ? 2 : 1.2,
              display: 'flex',
              flexDirection: 'column',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12}}>
              <div style={{fontFamily: 'var(--font-display)', fontSize: 46, fontWeight: 560, letterSpacing: '-0.012em'}}>{p.name}</div>
              <span style={{width: 44, height: 44, borderRadius: 999, background: 'var(--surface-selected)', color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 22, fontWeight: 800}}>{['A', 'M', 'S'][i]}</span>
            </div>
            <div style={{marginTop: 6, fontSize: 17, color: 'var(--text-secondary)', fontWeight: 650}}>{p.tag}</div>
            <div style={{marginTop: 24, fontSize: 25, lineHeight: 1.38, fontWeight: 550}}>“{p.line}”</div>
            <div style={{marginTop: 'auto', paddingTop: 24}}>
              <div style={{borderTop: '1px solid var(--border)', paddingTop: 18, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10}}>
                <VerdictPill verdict="partially_false" fontSize={17} />
                <span style={{fontSize: 15, fontWeight: 700, color: 'var(--text-secondary)'}}>same evidence</span>
              </div>
              <div style={{marginTop: 10, fontSize: 16, color: 'var(--text-secondary)'}}>
                Same findings · same verdict
              </div>
            </div>
          </div>
        ))}
      </div>

      <div
        className="card"
        style={{
          ...appear(ms, factsAt - 150, 14),
          position: 'absolute',
          left: 88,
          right: 88,
          top: 690,
          padding: '20px 30px',
          borderRadius: 20,
          boxShadow: 'var(--panel-shadow-soft)',
          background: amber.soft,
          borderColor: amber.border,
          borderWidth: 2,
          display: 'flex',
          alignItems: 'center',
          gap: 18,
        }}
      >
        <span style={{width: 42, height: 42, borderRadius: 999, background: 'var(--surface-raised)', border: '1px solid var(--border)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 22}}>🔒</span>
        <div style={{fontSize: 30, fontWeight: 750, color: amber.fg}}>
          Tone changes. The facts never do.
        </div>
        <div style={{marginLeft: 'auto', fontSize: 19, color: 'var(--text-secondary)', fontWeight: 650, opacity: interpolate(ms, [toneAt - 300, toneAt], [0, 1], clamp)}}>
          same findings · same evidence · same verdict
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};

export const B6Institutions: React.FC = () => {
  const clip = clipOf('B6');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 18], [0, 1], clamp);

  const editorsAt = findPhraseMs(clip, 'Your editors decide', 0.04);
  const newStudyAt = findPhraseMs(clip, 'When they approve a new study', 0.16);
  const rightAwayAt = findPhraseMs(clip, 'it can be used right away', 0.25);
  const hostAt = findPhraseMs(clip, 'You host it yourself', 0.4);
  const modelsAt = findPhraseMs(clip, 'choose your own models', 0.48);
  const budgetsAt = findPhraseMs(clip, 'set budgets', 0.56);
  const shareAt = findPhraseMs(clip, 'share approved collections', 0.64);
  const partnersAt = findPhraseMs(clip, 'partner organisations', 0.74);
  const ossAt = findPhraseMs(clip, "It's open source", 0.88);

  const chip = (text: string, at: number, accent = false): React.CSSProperties => ({
    ...appear(ms, at, 8),
    display: 'inline-flex',
    alignItems: 'center',
    gap: 8,
    padding: '9px 15px',
    borderRadius: 999,
    fontSize: 19,
    fontWeight: 750,
    color: accent ? 'var(--accent-hover)' : 'var(--text)',
    background: accent ? 'var(--surface-selected)' : 'var(--surface-raised)',
    border: `1.5px solid ${accent ? 'var(--accent)' : 'var(--border)'}`,
    whiteSpace: 'nowrap',
  });

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <TopBar eyebrow="For institutions" opacity={enter} />

      <div style={{position: 'absolute', left: 88, top: 112, right: 88, opacity: enter, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 48, letterSpacing: '-0.013em', lineHeight: 1.1}}>
        Your sources. Your rules.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 198, bottom: 150, display: 'grid', gridTemplateColumns: '0.95fr 1.05fr', gap: 34}}>
        <div style={{position: 'relative', ...appear(ms, editorsAt - 200, 18)}}>
          <div
            className="card"
            style={{
              position: 'absolute',
              inset: 0,
              borderRadius: 22,
              overflow: 'hidden',
              boxShadow: '0 26px 65px oklch(0.3 0.025 250 / 0.16)',
              background: 'var(--surface-raised)',
              transform: 'rotate(-1.1deg)',
              border: '1.5px solid var(--border)',
            }}
          >
            <Img src={staticFile('ui/editorial-queue.png')} style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: 'top center'}} />
            <div style={{position: 'absolute', left: 0, right: 0, bottom: 0, padding: '34px 22px 16px', background: 'linear-gradient(transparent, oklch(0.22 0.02 250 / 0.78))', color: 'white', fontSize: 18, fontWeight: 700}}>
              Editorial queue · saved UI screenshot
            </div>
          </div>
        </div>

        <div style={{display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0}}>
          <div className="card" style={{...appear(ms, editorsAt, 14), padding: '20px 24px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', background: 'var(--surface-raised)'}}>
            <div style={{display: 'flex', alignItems: 'flex-start', gap: 14}}>
              <span style={{width: 38, height: 38, flexShrink: 0, borderRadius: 999, background: 'var(--approved-bg)', color: 'var(--approved-text)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 22, fontWeight: 800}}>✓</span>
              <div>
                <div style={{fontSize: 24, fontWeight: 750, lineHeight: 1.25}}>Your editors decide what enters the knowledge base.</div>
                <div style={{marginTop: 5, fontSize: 18, color: 'var(--text-secondary)'}}>Only approved sources can become evidence.</div>
              </div>
            </div>
          </div>

          <div className="card" style={{...appear(ms, newStudyAt, 14), padding: '20px 24px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', background: 'var(--surface-selected)', borderColor: 'var(--accent)', borderWidth: 2}}>
            <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.12em', textTransform: 'uppercase', color: 'var(--accent)'}}>New study? Approved?</div>
            <div style={{marginTop: 7, fontFamily: 'var(--font-display)', fontSize: 32, lineHeight: 1.18, fontWeight: 560}}>
              It can be used right away — <span style={{color: 'var(--accent-hover)'}}>no model retraining.</span>
            </div>
            <div style={{marginTop: 12, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap'}}>
              {['approve', 'index', 'next check cites it'].map((s, i) => (
                <React.Fragment key={s}>
                  {i > 0 && <span style={{color: 'var(--border-strong)', fontSize: 20}}>→</span>}
                  <span style={{padding: '5px 11px', borderRadius: 8, background: 'var(--surface-raised)', border: '1px solid var(--border)', fontSize: 16, fontWeight: 700, opacity: interpolate(ms, [rightAwayAt + i * 160, rightAwayAt + i * 160 + 300], [0.25, 1], clamp)}}>{s}</span>
                </React.Fragment>
              ))}
            </div>
          </div>

          <div style={{display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center'}}>
            <span style={chip('Self-hosted', hostAt, true)}>Self-hosted</span>
            <span style={chip('Your own models', modelsAt)}>Your own models</span>
            <span style={chip('Budgets', budgetsAt)}>Budgets</span>
            <span style={chip('Partner sharing', shareAt)}>Partner sharing</span>
          </div>

          <div className="card" style={{...appear(ms, shareAt + 160, 14), padding: '16px 22px', borderRadius: 18, boxShadow: 'var(--panel-shadow-soft)', background: 'var(--surface-raised)', display: 'flex', alignItems: 'center', gap: 14}}>
            <div style={{display: 'flex', alignItems: 'center', gap: 8, fontSize: 18, fontWeight: 700}}>
              <span style={{padding: '7px 12px', borderRadius: 10, border: '1.5px solid var(--border)', background: 'var(--surface)'}}>Your instance</span>
              <span style={{color: 'var(--accent)', fontSize: 22}}>↔</span>
              <span style={{padding: '7px 12px', borderRadius: 10, border: '1.5px solid var(--accent)', background: 'var(--surface-selected)', color: 'var(--accent-hover)', opacity: interpolate(ms, [partnersAt - 200, partnersAt + 200], [0.35, 1], clamp)}}>Partner instance</span>
            </div>
            <div style={{marginLeft: 'auto', fontSize: 16, color: 'var(--text-secondary)', fontWeight: 650, textAlign: 'right'}}>
              share approved collections<br />over signed sync
            </div>
          </div>

          <div style={{...appear(ms, ossAt - 250, 12), display: 'flex', alignItems: 'center', gap: 12, paddingTop: 2}}>
            <span style={{fontSize: 16, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>Open source</span>
            <span style={{fontSize: 17, fontWeight: 750, padding: '5px 12px', borderRadius: 8, border: '1.5px solid var(--border)', background: 'var(--surface-raised)'}}>AGPL-3.0</span>
            <span style={{fontSize: 16, color: 'var(--text-secondary)'}}>inspect it, run it, adapt it.</span>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};

const LinkIcon: React.FC<{kind: 'github' | 'linkedin'}> = ({kind}) => {
  if (kind === 'github') {
    return (
      <svg width="30" height="30" viewBox="0 0 24 24" fill="none">
        <path d="M12 2.5a9.5 9.5 0 0 0-3 18.5c.5.1.7-.2.7-.5v-1.8c-2.7.6-3.3-1.2-3.3-1.2-.4-1.1-1.1-1.4-1.1-1.4-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.3-1.1.6-1.3-2.1-.2-4.4-1.1-4.4-4.7 0-1 .4-1.9 1-2.5-.1-.3-.4-1.2.1-2.5 0 0 .8-.3 2.6 1a9 9 0 0 1 4.8 0c1.8-1.3 2.6-1 2.6-1 .5 1.3.2 2.2.1 2.5.6.6 1 1.5 1 2.5 0 3.6-2.3 4.5-4.4 4.7.3.3.6.9.6 1.9v2.8c0 .3.2.6.7.5A9.5 9.5 0 0 0 12 2.5Z" fill="#39577a" />
      </svg>
    );
  }
  return (
    <svg width="30" height="30" viewBox="0 0 24 24" fill="none">
      <rect x="2.5" y="2.5" width="19" height="19" rx="4" fill="#39577a" />
      <path d="M7 9.5V17M7 6.8v.1M11 17v-4.2c0-1.5.9-2.5 2.3-2.5 1.3 0 2.1.9 2.1 2.5V17" stroke="white" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
};

const LinkCard: React.FC<{kind: 'github' | 'linkedin'; labelText: string}> = ({kind, labelText}) => (
  <div className="card" style={{flex: 1, display: 'flex', alignItems: 'center', gap: 14, padding: '14px 20px', borderRadius: 15, boxShadow: 'var(--panel-shadow-soft)', minWidth: 0}}>
    <div style={{width: 42, height: 42, flexShrink: 0, borderRadius: 11, background: 'var(--surface-selected)', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      <LinkIcon kind={kind} />
    </div>
    <div style={{minWidth: 0}}>
      <div style={{fontSize: 12.5, letterSpacing: '0.12em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)'}}>{kind === 'github' ? 'GitHub' : 'LinkedIn'}</div>
      <div style={{marginTop: 3, fontSize: 19, fontWeight: 650, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{labelText}</div>
    </div>
  </div>
);

export const B7Close: React.FC = () => {
  const clip = clipOf('B7');
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const taglineAt = findPhraseMs(clip, 'Check what a claim says', 0.03);
  const impliesAt = findPhraseMs(clip, 'what it implies', 0.16);
  const extensionAt = findPhraseMs(clip, 'It also works through tools', 0.28);
  const whereAt = findPhraseMs(clip, 'right where the claim', 0.46);
  const contactAt = findPhraseMs(clip, 'Interested in a walkthrough', 0.62);
  const touchAt = findPhraseMs(clip, 'Get in touch', 0.86);

  const fade = (at: number, distance = 16): React.CSSProperties => {
    const t = interpolate(ms, [at, at + 420], [0, 1], clamp);
    return {opacity: t, transform: `translateY(${(1 - t) * distance}px)`};
  };

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 0, right: 0, top: 54, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 16, opacity: enter}}>
        <Img src={staticFile('brand/logo.svg')} style={{width: 54, height: 54}} />
        <span style={{fontFamily: 'var(--font-brand)', fontWeight: 700, fontSize: 34, letterSpacing: '-0.01em'}}>Fact Spreader</span>
      </div>

      <div style={{position: 'absolute', left: 160, right: 160, top: 132, textAlign: 'center'}}>
        <div style={{...fade(taglineAt, 18), fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 56, lineHeight: 1.16, letterSpacing: '-0.014em'}}>
          Check what a claim says,
        </div>
        <div style={{...fade(impliesAt, 18), fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 56, lineHeight: 1.16, letterSpacing: '-0.014em'}}>
          and what it implies.
        </div>
      </div>

      <div style={{position: 'absolute', left: 300, right: 300, top: 326, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 18}}>
        <div className="card" style={{...appear(ms, extensionAt - 200, 14), padding: '15px 24px', borderRadius: 16, boxShadow: 'var(--panel-shadow-soft)', background: 'var(--surface-raised)', borderColor: 'var(--accent)', borderWidth: 2, display: 'flex', alignItems: 'center', gap: 13}}>
          <Img src={staticFile('brand/logo.svg')} style={{width: 36, height: 36}} />
          <div>
            <div style={{fontSize: 20, fontWeight: 750}}>Fact Spreader</div>
            <div style={{fontSize: 14.5, color: 'var(--text-secondary)'}}>web app &amp; API</div>
          </div>
        </div>
        <div style={{...appear(ms, extensionAt, 10), display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4}}>
          <div style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.11em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>also works with</div>
          <div style={{fontSize: 30, color: 'var(--accent)'}}>↔</div>
        </div>
        <div className="card" style={{...appear(ms, extensionAt + 180, 14), padding: '15px 24px', borderRadius: 16, boxShadow: 'var(--panel-shadow-soft)', background: 'var(--surface-raised)', borderColor: 'var(--accent)', borderWidth: 2, display: 'flex', alignItems: 'center', gap: 13}}>
          <div style={{width: 38, height: 38, borderRadius: 11, background: 'var(--surface-selected)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 22}}>🧩</div>
          <div>
            <div style={{fontSize: 20, fontWeight: 750}}>Browser extension</div>
            <div style={{...fade(whereAt - 250, 6), fontSize: 14.5, color: 'var(--text-secondary)'}}>right where the claim appears</div>
          </div>
        </div>
      </div>

      <div style={{position: 'absolute', left: 0, right: 0, top: 502, display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
        <div style={{...fade(contactAt - 500, 14), display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
          <div style={{fontSize: 42, fontWeight: 850, letterSpacing: '-0.02em'}}>{film.person.name}</div>
          <div style={{marginTop: 4, fontSize: 22, fontWeight: 650, color: 'var(--text-secondary)'}}>{film.person.role}</div>
        </div>

        <div style={{...fade(contactAt, 14), marginTop: 22, width: 1460, display: 'flex', gap: 18}}>
          <LinkCard kind="github" labelText={film.person.githubLabel} />
          <LinkCard kind="linkedin" labelText={film.person.linkedinLabel} />
        </div>

        <div
          style={{
            ...fade(touchAt, 12),
            marginTop: 20,
            padding: '10px 22px',
            borderRadius: 999,
            background: 'var(--surface-selected)',
            border: '1.5px solid var(--accent)',
            color: 'var(--accent-hover)',
            fontSize: 22,
            fontWeight: 750,
          }}
        >
          Walkthrough and access on request — get in touch.
        </div>
      </div>

      <div style={{position: 'absolute', left: 0, right: 0, bottom: 112, textAlign: 'center', fontSize: 14.5, color: 'var(--text-secondary)'}}>
        Music: “Deliberate Thought” by Kevin MacLeod · CC BY 4.0
      </div>

      <Captions clip={clip} />
    </div>
  );
};
