import React from 'react';
import {AbsoluteFill, Composition, Sequence, staticFile} from 'remotion';
import {loadFont} from '@remotion/fonts';
import './styles.css';
import voiceData from './data/voice.json';
import {A1Hook} from './scenes/A1Hook';
import {A2Title} from './scenes/A2Title';
import {A3Pipeline} from './scenes/A3Pipeline';
import {A4Decides} from './scenes/A4Decides';
import {A5Evaluation} from './scenes/A5Evaluation';
import {A6Architecture} from './scenes/A6Architecture';
import {A7Close} from './scenes/A7Close';
import {B1Hook, B2Claim, B3Check, B4Trust, B5Tone, B6Institutions, B7Close} from './scenes/CutB';
import {MusicBed} from './components/MusicBed';
import {sceneDurationMs, type VoiceClip} from './timing';

void loadFont({family: 'Noto Sans', url: staticFile('fonts/noto-sans-latin.woff2'), weight: '100 900', format: 'woff2'});
void loadFont({family: 'Noto Serif Display', url: staticFile('fonts/noto-serif-display-latin.woff2'), weight: '100 900', format: 'woff2'});
void loadFont({family: 'DejaVu Serif', url: staticFile('fonts/dejavu-serif-bold-latin.woff2'), weight: '700', format: 'woff2'});

const clips = voiceData.clips as Record<string, VoiceClip>;
const GAP_MS = 350;
const FPS = 30;

const msToFrames = (ms: number): number => Math.round((ms / 1000) * FPS);
const framesOf = (id: string): number => msToFrames(sceneDurationMs(clips[id]));

const SCENE_COMPONENTS: Record<string, React.FC> = {
  A1: A1Hook,
  A2: A2Title,
  A3: A3Pipeline,
  A4: A4Decides,
  A5: A5Evaluation,
  A6: A6Architecture,
  A7: A7Close,
  B1: B1Hook,
  B2: B2Claim,
  B3: B3Check,
  B4: B4Trust,
  B5: B5Tone,
  B6: B6Institutions,
  B7: B7Close,
};

const SCENE_IDS = ['A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7'];
const B_SCENE_IDS = ['B1', 'B2', 'B3', 'B4', 'B5', 'B6', 'B7'];
const GAP_FRAMES = msToFrames(GAP_MS);

const totalFrames = (ids: string[]): number =>
  ids.reduce((sum, id) => sum + framesOf(id), 0) + GAP_FRAMES * (ids.length - 1);

const MultiScene: React.FC<{ids: string[]; withMusic?: boolean}> = ({ids, withMusic}) => {
  let offset = 0;
  return (
    <AbsoluteFill style={{background: 'var(--canvas)'}}>
      {withMusic ? <MusicBed /> : null}
      {ids.map((id) => {
        const Component = SCENE_COMPONENTS[id];
        const from = offset;
        offset += framesOf(id) + GAP_FRAMES;
        return (
          <Sequence key={id} from={from} durationInFrames={framesOf(id)}>
            <Component />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition id="CutA" component={() => <MultiScene ids={SCENE_IDS} withMusic />} durationInFrames={totalFrames(SCENE_IDS)} fps={FPS} width={1920} height={1080} />
      <Composition id="CutB" component={() => <MultiScene ids={B_SCENE_IDS} withMusic />} durationInFrames={totalFrames(B_SCENE_IDS)} fps={FPS} width={1920} height={1080} />
      <Composition id="Prototype" component={() => <MultiScene ids={['A1', 'A4']} withMusic />} durationInFrames={totalFrames(['A1', 'A4'])} fps={FPS} width={1920} height={1080} />
      {[...SCENE_IDS, ...B_SCENE_IDS].map((id) => {
        const Component = SCENE_COMPONENTS[id];
        return (
          <Composition key={id} id={`${id}-Scene`} component={Component} durationInFrames={framesOf(id)} fps={FPS} width={1920} height={1080} />
        );
      })}
    </>
  );
};
