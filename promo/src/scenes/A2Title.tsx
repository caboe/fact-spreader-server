import React from 'react';
import {Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import film from '../data/film.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A2 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const NetworkMotif: React.FC = () => {
  const nodes = [
    [0.08, 0.18], [0.19, 0.36], [0.35, 0.14], [0.72, 0.2], [0.9, 0.34],
    [0.82, 0.78], [0.56, 0.88], [0.22, 0.8], [0.12, 0.62],
  ];
  const edges = [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8], [8, 0], [1, 8], [2, 7], [3, 5]];
  return (
    <svg style={{position: 'absolute', inset: 0, width: '100%', height: '100%', opacity: 0.5}} viewBox="0 0 100 100" preserveAspectRatio="none">
      {edges.map(([a, b], i) => (
        <line key={i} x1={nodes[a][0] * 100} y1={nodes[a][1] * 100} x2={nodes[b][0] * 100} y2={nodes[b][1] * 100} stroke="oklch(0.42 0.098 255 / 0.22)" strokeWidth="0.18" />
      ))}
      {nodes.map(([x, y], i) => (
        <circle key={i} cx={x * 100} cy={y * 100} r={i % 3 === 0 ? 0.9 : 0.55} fill="oklch(0.42 0.098 255 / 0.3)" />
      ))}
    </svg>
  );
};

export const A2Title: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  // The voice introduces the first name only; the full name stays on screen.
  const nameAt = findPhraseMs(clip, "Hi, I'm Carsten", 0.05);
  const subtitleAt = findPhraseMs(clip, 'Fact Spreader', 0.35);

  const mask = interpolate(frame, [0, 24], [1, 0], clamp);
  const logoIn = interpolate(frame, [4, 28], [0, 1], clamp);
  const nameIn = interpolate(ms, [nameAt, nameAt + 380], [0, 1], clamp);
  const subtitleIn = interpolate(ms, [subtitleAt, subtitleAt + 500], [0, 1], clamp);

  return (
    <div className="scene">
      <ClipAudio clip={clip} />
      <NetworkMotif />

      <div
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          paddingBottom: 80,
        }}
      >
        <div style={{display: 'flex', alignItems: 'center', gap: 28, transform: `translateY(${-mask * 30}px)`, opacity: logoIn}}>
          <Img src={staticFile('brand/logo.svg')} style={{width: 132, height: 132}} />
          <span style={{fontFamily: 'var(--font-brand)', fontWeight: 700, fontSize: 88, letterSpacing: '-0.02em', color: 'var(--text)'}}>
            Fact Spreader
          </span>
        </div>

        <div
          style={{
            marginTop: 34,
            maxWidth: 1380,
            textAlign: 'center',
            fontFamily: 'var(--font-display)',
            fontWeight: 540,
            fontSize: 45,
            lineHeight: 1.25,
            letterSpacing: '-0.01em',
            color: 'var(--text-secondary)',
            opacity: subtitleIn,
            transform: `translateY(${(1 - subtitleIn) * 18}px)`,
          }}
        >
          {film.person ? 'A RAG system for checking what claims say and what they imply.' : ''}
        </div>

        <div style={{marginTop: 44, width: 520, height: 1.5, background: 'var(--border)', opacity: subtitleIn}} />

        <div
          style={{
            marginTop: 32,
            textAlign: 'center',
            opacity: nameIn,
            transform: `translateY(${(1 - nameIn) * 16}px)`,
          }}
        >
          <div style={{fontSize: 38, fontWeight: 800, letterSpacing: '-0.01em'}}>{film.person.name}</div>
          <div style={{marginTop: 8, fontSize: 24, fontWeight: 600, color: 'var(--accent)', letterSpacing: '0.02em'}}>
            {film.person.role}
          </div>
          <div style={{marginTop: 16, fontSize: 20, color: 'var(--text-secondary)'}}>
            Concept · Architecture · Engineering
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
