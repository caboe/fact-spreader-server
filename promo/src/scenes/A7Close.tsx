import React from 'react';
import {Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import film from '../data/film.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A7 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const fade = (ms: number, startMs: number, distance = 18): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 420], [0, 1], clamp);
  return {opacity: t, transform: `translateY(${(1 - t) * distance}px)`};
};

const LinkIcon: React.FC<{kind: 'github' | 'linkedin'}> = ({kind}) => {
  if (kind === 'github') {
    return (
      <svg width="32" height="32" viewBox="0 0 24 24" fill="none">
        <path d="M12 2.5a9.5 9.5 0 0 0-3 18.5c.5.1.7-.2.7-.5v-1.8c-2.7.6-3.3-1.2-3.3-1.2-.4-1.1-1.1-1.4-1.1-1.4-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.3-1.1.6-1.3-2.1-.2-4.4-1.1-4.4-4.7 0-1 .4-1.9 1-2.5-.1-.3-.4-1.2.1-2.5 0 0 .8-.3 2.6 1a9 9 0 0 1 4.8 0c1.8-1.3 2.6-1 2.6-1 .5 1.3.2 2.2.1 2.5.6.6 1 1.5 1 2.5 0 3.6-2.3 4.5-4.4 4.7.3.3.6.9.6 1.9v2.8c0 .3.2.6.7.5A9.5 9.5 0 0 0 12 2.5Z" fill="#39577a" />
      </svg>
    );
  }
  return (
    <svg width="32" height="32" viewBox="0 0 24 24" fill="none">
      <rect x="2.5" y="2.5" width="19" height="19" rx="4" fill="#39577a" />
      <path d="M7 9.5V17M7 6.8v.1M11 17v-4.2c0-1.5.9-2.5 2.3-2.5 1.3 0 2.1.9 2.1 2.5V17" stroke="white" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
};

const LinkCard: React.FC<{kind: 'github' | 'linkedin'; labelText: string; href: string}> = ({kind, labelText, href}) => (
  <div className="card" style={{flex: 1, display: 'flex', alignItems: 'center', gap: 16, padding: '18px 22px', borderRadius: 16, boxShadow: 'var(--panel-shadow-soft)', minWidth: 0}}>
    <div style={{width: 48, height: 48, flexShrink: 0, borderRadius: 12, background: 'var(--surface-selected)', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      <LinkIcon kind={kind} />
    </div>
    <div style={{minWidth: 0}}>
      <div style={{fontSize: 14, letterSpacing: '0.12em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)'}}>{kind === 'github' ? 'GitHub' : 'LinkedIn'}</div>
      <div style={{marginTop: 4, fontSize: 21, fontWeight: 650, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{labelText}</div>
    </div>
  </div>
);

export const A7Close: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const line1At = findPhraseMs(clip, 'A model on its own', 0.03);
  const line2At = findPhraseMs(clip, 'Fact Spreader retrieves', 0.28);
  const buildAt = findPhraseMs(clip, 'That system is what I build', 0.62);
  const contactAt = findPhraseMs(clip, 'Interested in a walkthrough', 0.78);
  const touchAt = findPhraseMs(clip, 'Get in touch', 0.93);

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 0, right: 0, top: 64, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 16, opacity: enter}}>
        <Img src={staticFile('brand/logo.svg')} style={{width: 56, height: 56}} />
        <span style={{fontFamily: 'var(--font-brand)', fontWeight: 700, fontSize: 34, letterSpacing: '-0.01em'}}>Fact Spreader</span>
      </div>

      <div style={{position: 'absolute', left: 180, right: 180, top: 160, textAlign: 'center'}}>
        <div style={{...fade(ms, line1At, 18), fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 54, lineHeight: 1.18, letterSpacing: '-0.012em', color: 'var(--text)'}}>
          A model on its own answers from memory.
        </div>
        <div style={{...fade(ms, line2At, 18), marginTop: 12, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 50, lineHeight: 1.16, letterSpacing: '-0.012em', color: 'var(--text)'}}>
          Fact Spreader checks approved, current sources —<br />and lets code decide.
        </div>
        <div style={{...fade(ms, buildAt, 14), marginTop: 18, fontSize: 28, fontWeight: 750, color: 'var(--accent)'}}>
          That system is what I build.
        </div>
      </div>

      <div style={{position: 'absolute', left: 0, right: 0, top: 475, display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
        <div style={{...fade(ms, buildAt, 14), display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
          <div style={{fontSize: 46, fontWeight: 850, letterSpacing: '-0.02em'}}>{film.person.name}</div>
          <div style={{marginTop: 6, fontSize: 25, fontWeight: 650, color: 'var(--text-secondary)'}}>{film.person.role}</div>
        </div>

        <div style={{...fade(ms, contactAt, 14), marginTop: 28, width: 1540, display: 'flex', gap: 18}}>
          <LinkCard kind="github" labelText={film.person.githubLabel} href={film.person.githubUrl} />
          <LinkCard kind="linkedin" labelText={film.person.linkedinLabel} href={film.person.linkedinUrl} />
        </div>

        <div
          style={{
            ...fade(ms, touchAt, 12),
            marginTop: 22,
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

      <Captions clip={clip} />
    </div>
  );
};
