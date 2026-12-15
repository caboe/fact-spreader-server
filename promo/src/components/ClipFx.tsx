import React from 'react';
import {Audio, Img, Sequence, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {PRE_MS, type VoiceClip} from '../timing';

export const ClipAudio: React.FC<{clip: VoiceClip}> = ({clip}) => {
  const {fps} = useVideoConfig();
  if (!clip.audio) {
    return null;
  }
  const from = Math.round((PRE_MS / 1000) * fps);
  return (
    <Sequence from={from}>
      <Audio src={staticFile(clip.audio)} />
    </Sequence>
  );
};

export const Captions: React.FC<{clip: VoiceClip; show?: boolean}> = ({clip, show = true}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  if (!show) {
    return null;
  }
  const active = clip.captions.find((c) => ms >= c.startMs - 60 && ms <= c.endMs + 140);
  if (!active) {
    return null;
  }
  return (
    <div className="caption-band">
      <div className="caption">{active.text}</div>
    </div>
  );
};

export const Brand: React.FC<{size?: number}> = ({size = 42}) => {
  return (
    <div className="brand-row">
      <Img src={staticFile('brand/logo.svg')} style={{width: size, height: size}} />
      <span className="brand-name" style={{fontSize: Math.round(size * 0.62)}}>
        Fact Spreader
      </span>
    </div>
  );
};
