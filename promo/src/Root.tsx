import React from 'react';
import {AbsoluteFill, Composition, Sequence, staticFile, useVideoConfig} from 'remotion';
import {loadFont} from '@remotion/fonts';
import './styles.css';
import voiceData from './data/voice.json';
import {A1Hook} from './scenes/A1Hook';
import {A4Decides} from './scenes/A4Decides';
import {MusicBed} from './components/MusicBed';
import {sceneDurationMs, type VoiceClip} from './timing';

void loadFont({
  family: 'Noto Sans',
  url: staticFile('fonts/noto-sans-latin.woff2'),
  weight: '100 900',
  format: 'woff2',
});
void loadFont({
  family: 'Noto Serif Display',
  url: staticFile('fonts/noto-serif-display-latin.woff2'),
  weight: '100 900',
  format: 'woff2',
});
void loadFont({
  family: 'DejaVu Serif',
  url: staticFile('fonts/dejavu-serif-bold-latin.woff2'),
  weight: '700',
  format: 'woff2',
});

const clips = voiceData.clips as Record<string, VoiceClip>;
const a1 = clips.A1;
const a4 = clips.A4;
const GAP_MS = 350;
const FPS = 30;

const msToFrames = (ms: number): number => Math.round((ms / 1000) * FPS);
const a1Frames = msToFrames(sceneDurationMs(a1));
const a4Frames = msToFrames(sceneDurationMs(a4));
const gapFrames = msToFrames(GAP_MS);

const Prototype: React.FC = () => {
  return (
    <AbsoluteFill style={{background: 'var(--canvas)'}}>
      <MusicBed />
      <Sequence durationInFrames={a1Frames}>
        <A1Hook />
      </Sequence>
      <Sequence from={a1Frames + gapFrames} durationInFrames={a4Frames}>
        <A4Decides />
      </Sequence>
    </AbsoluteFill>
  );
};

const SingleA1: React.FC = () => (
  <AbsoluteFill style={{background: 'var(--canvas)'}}>
    <A1Hook />
  </AbsoluteFill>
);

const SingleA4: React.FC = () => (
  <AbsoluteFill style={{background: 'var(--canvas)'}}>
    <A4Decides />
  </AbsoluteFill>
);

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="Prototype"
        component={Prototype}
        durationInFrames={a1Frames + gapFrames + a4Frames}
        fps={FPS}
        width={1920}
        height={1080}
      />
      <Composition
        id="A1-Hook"
        component={SingleA1}
        durationInFrames={a1Frames}
        fps={FPS}
        width={1920}
        height={1080}
      />
      <Composition
        id="A4-Code"
        component={SingleA4}
        durationInFrames={a4Frames}
        fps={FPS}
        width={1920}
        height={1080}
      />
    </>
  );
};
