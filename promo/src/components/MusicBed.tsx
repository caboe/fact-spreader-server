import React from 'react';
import {Audio, staticFile, useVideoConfig} from 'remotion';

/**
 * Music bed for a full cut: low under the narration, faded in and out.
 * "Deliberate Thought" by Kevin MacLeod, CC BY 4.0 (public/music/CREDITS.md).
 */
export const MusicBed: React.FC<{baseVolume?: number}> = ({baseVolume = 0.11}) => {
  const {durationInFrames, fps} = useVideoConfig();
  const volume = (frame: number): number => {
    const fadeIn = Math.min(1, frame / (fps * 1.5));
    const fadeOut = Math.min(1, (durationInFrames - frame) / (fps * 2.5));
    return baseVolume * Math.max(0, Math.min(fadeIn, fadeOut));
  };
  return <Audio src={staticFile('music/deliberate-thought.mp3')} volume={volume} />;
};
