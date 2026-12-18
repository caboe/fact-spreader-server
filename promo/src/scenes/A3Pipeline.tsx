import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import result from '../data/result.json';
import retrieval from '../data/retrieval.json';
import film from '../data/film.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {tone} from '../theme';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A3 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const appear = (ms: number, startMs: number, distance = 16): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 340], [0, 1], clamp);
  return {
    opacity: t,
    transform: `translateY(${(1 - t) * distance}px)`,
  };
};

const NODE_POSITIONS: Record<string, {x: number; y: number}> = {
  'Climate Change': {x: 190, y: 70},
  'Human Influence on Climate': {x: 500, y: 30},
  'Anthropogenic Climate Change': {x: 250, y: 210},
  'Global Warming': {x: 530, y: 135},
  'Carbon Dioxide': {x: 110, y: 140},
  'Greenhouse Effect': {x: 810, y: 45},
  'Solar Radiation': {x: 860, y: 125},
  'Volcanic Activity': {x: 780, y: 210},
};

const EDGES: [string, string][] = [
  ['Anthropogenic Climate Change', 'Climate Change'],
  ['Climate Change', 'Human Influence on Climate'],
  ['Carbon Dioxide', 'Global Warming'],
  ['Global Warming', 'Greenhouse Effect'],
  ['Global Warming', 'Solar Radiation'],
  ['Global Warming', 'Volcanic Activity'],
];

const VIEW_W = 960;
const VIEW_H = 250;

const Graph: React.FC<{ms: number; graphAt: number}> = ({ms, graphAt}) => {
  const nodeIn = (i: number) => interpolate(ms, [graphAt + i * 80, graphAt + i * 80 + 360], [0, 1], clamp);
  const edgeIn = interpolate(ms, [graphAt + 360, graphAt + 760], [0, 1], clamp);
  const names = Object.keys(NODE_POSITIONS);
  return (
    <div style={{position: 'relative', height: 250, margin: '4px 10px 0'}}>
      <svg
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        preserveAspectRatio="none"
        style={{position: 'absolute', inset: 0, width: '100%', height: '100%', overflow: 'visible'}}
      >
        <defs>
          <marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
            <path d="M0,0 L8,4 L0,8 Z" fill="oklch(0.42 0.098 255 / 0.65)" />
          </marker>
        </defs>
        {EDGES.map(([a, b], i) => {
          const pa = NODE_POSITIONS[a];
          const pb = NODE_POSITIONS[b];
          return (
            <line
              key={i}
              x1={pa.x}
              y1={pa.y}
              x2={pb.x}
              y2={pb.y}
              stroke="oklch(0.42 0.098 255 / 0.55)"
              strokeWidth="2"
              strokeDasharray="5 5"
              markerEnd="url(#arrow)"
              style={{opacity: edgeIn}}
            />
          );
        })}
      </svg>
      {names.map((name, i) => {
        const pos = NODE_POSITIONS[name];
        const highlight = name === 'Human Influence on Climate' || name === 'Global Warming';
        return (
          <div
            key={name}
            style={{
              position: 'absolute',
              left: `${(pos.x / VIEW_W) * 100}%`,
              top: `${(pos.y / VIEW_H) * 100}%`,
              transform: `translate(-50%, -50%) scale(${0.92 + 0.08 * nodeIn(i)})`,
              opacity: nodeIn(i),
              padding: '7px 12px',
              borderRadius: 10,
              fontFamily: 'var(--font-ui)',
              fontSize: 15.5,
              fontWeight: highlight ? 750 : 600,
              whiteSpace: 'nowrap',
              color: highlight ? 'var(--accent-hover)' : 'var(--text)',
              background: highlight ? 'var(--surface-selected)' : 'var(--surface-raised)',
              border: `1.5px solid ${highlight ? 'var(--accent)' : 'var(--border)'}`,
              boxShadow: 'var(--panel-shadow-soft)',
            }}
          >
            {name}
          </div>
        );
      })}
    </div>
  );
};

export const A3Pipeline: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const splitAt = findPhraseMs(clip, 'splits the post into statements', 0.05);
  const exactAt = findPhraseMs(clip, 'each tied to its exact span', 0.1);
  const conclusionAt = findPhraseMs(clip, 'The conclusion makes', 0.18);
  const ownAt = findPhraseMs(clip, 'fact of its own', 0.3);
  const retrievalAt = findPhraseMs(clip, 'Retrieval runs on LightRAG', 0.4);
  const graphAt = findPhraseMs(clip, 'a graph and vector index', 0.45);
  const approvedAt = findPhraseMs(clip, 'editorially approved documents', 0.55);
  const notMemoryAt = findPhraseMs(clip, 'Unlike asking a model directly', 0.58);
  const newerAt = findPhraseMs(clip, 'newer studies', 0.63);
  const modelAt = findPhraseMs(clip, 'A model compares', 0.68);
  const schemaAt = findPhraseMs(clip, 'schema-validated', 0.75);
  const checkAt = findPhraseMs(clip, 'every evidence ID', 0.85);

  const tone1 = tone(result.statements[0]?.verdict ?? 'true_but_misleading');
  const tone2 = tone(result.statements[1]?.verdict ?? 'false');
  const s2 = result.statements[1];
  const links = (s2 as typeof s2 & {evidenceLinks?: {evidenceId: string; stance: string}[]}).evidenceLinks ?? [];
  const docPublishers = Array.from(new Set(retrieval.documents.map((d) => d.publisher).filter(Boolean)));
  const docCount = retrieval.documents.length;

  const spanStyle = (t: ReturnType<typeof tone>): React.CSSProperties => ({
    background: t.bg,
    boxShadow: `inset 0 -4px 0 0 ${t.fg}`,
    padding: '1px 5px',
    margin: '0 -5px',
    borderRadius: 6,
  });

  const Tag: React.FC<{children: React.ReactNode; accent?: boolean}> = ({children, accent}) => (
    <span
      style={{
        display: 'inline-block',
        padding: '4px 10px',
        borderRadius: 7,
        fontSize: 15,
        fontWeight: 700,
        letterSpacing: '0.02em',
        color: accent ? 'var(--accent-hover)' : 'var(--text-secondary)',
        background: accent ? 'var(--surface-selected)' : 'var(--surface)',
        border: `1px solid ${accent ? 'var(--accent)' : 'var(--border)'}`,
      }}
    >
      {children}
    </span>
  );

  const linksByStance = links;
  const evidenceIds = Array.from(new Set(links.map((l) => l.evidenceId).filter(Boolean)));

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 88, right: 88, top: 58, display: 'flex', alignItems: 'center', justifyContent: 'space-between', opacity: enter}}>
        <Brand size={40} />
        <div className="eyebrow">How a check works</div>
      </div>

      <div
        style={{
          position: 'absolute',
          left: 88,
          top: 118,
          right: 88,
          opacity: enter,
          fontFamily: 'var(--font-display)',
          fontWeight: 560,
          fontSize: 46,
          letterSpacing: '-0.012em',
          lineHeight: 1.1,
        }}
      >
        From a post to validated statements.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 198, bottom: 150, display: 'grid', gridTemplateColumns: '0.75fr 1.25fr', gap: 40}}>
        <div style={{display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 12, fontSize: 21, fontWeight: 750}}>
            <span style={{width: 32, height: 32, borderRadius: 999, background: 'var(--accent)', color: 'white', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 17}}>1</span>
            Split into statements
          </div>

          <div className="card" style={{padding: '20px 22px', borderRadius: 16, boxShadow: 'var(--panel-shadow-soft)', opacity: appear(ms, 0).opacity}}>
            <div style={{fontFamily: 'var(--font-display)', fontSize: 28, lineHeight: 1.3, fontWeight: 550}}>
              <span style={spanStyle(tone1)}>{film.sentences[0]}</span>{' '}
              <span style={spanStyle(tone2)}>{film.sentences[1]}</span>
            </div>
            <div style={{marginTop: 12, fontSize: 15, color: 'var(--text-secondary)'}}>Span-locked to the original post.</div>
          </div>

          <div style={{display: 'flex', gap: 12, alignItems: 'stretch', minHeight: 0}}>
            {[0, 1].map((idx) => {
              const t = idx === 0 ? tone1 : tone2;
              const start = idx === 0 ? splitAt + 100 : splitAt + 450;
              const cardAppear = appear(ms, start, 14);
              const active = idx === 1 && ms >= conclusionAt;
              const own = idx === 1 && ms >= ownAt;
              return (
                <div
                  key={idx}
                  className="card"
                  style={{
                    ...cardAppear,
                    flex: 1,
                    padding: '15px 16px',
                    borderRadius: 14,
                    boxShadow: 'var(--panel-shadow-soft)',
                    borderColor: active ? 'var(--accent)' : 'var(--border)',
                    borderWidth: active ? 2 : 1,
                  }}
                >
                  <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8}}>
                    <span style={{fontSize: 14, letterSpacing: '0.12em', fontWeight: 800, color: 'var(--text-secondary)'}}>STATEMENT {idx + 1}</span>
                    <Tag accent={idx === 1 && ms >= ownAt}>fact</Tag>
                  </div>
                  <div style={{fontFamily: 'var(--font-display)', fontSize: 22, lineHeight: 1.28, fontWeight: 560}}>{film.sentences[idx]}</div>
                  <div style={{marginTop: 12, display: 'flex', gap: 6, flexWrap: 'wrap'}}>
                    <Tag>layer: fact</Tag>
                    {idx === 1 ? <Tag accent={ms >= exactAt}>own verdict</Tag> : <Tag>own verdict</Tag>}
                  </div>
                  {own && (
                    <div style={{marginTop: 9, fontSize: 15, fontWeight: 650, color: 'var(--accent)'}}>
                      measurable claim → checked on its own
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div style={{marginTop: 'auto', display: 'flex', alignItems: 'center', gap: 12, ...appear(ms, checkAt, 10)}}>
            <div style={{flex: 1, height: 1.5, background: 'var(--border)'}} />
            <div style={{fontSize: 17, color: 'var(--text-secondary)', lineHeight: 1.25}}>
              Statements are split; their evidence is checked independently.
            </div>
          </div>
        </div>

        <div style={{display: 'flex', flexDirection: 'column', gap: 16, minHeight: 0}}>
          <div
            className="card"
            style={{
              ...appear(ms, retrievalAt, 16),
              height: 404,
              display: 'flex',
              flexDirection: 'column',
              padding: '16px 20px 14px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              overflow: 'hidden',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 12, fontSize: 21, fontWeight: 750}}>
                <span style={{width: 32, height: 32, borderRadius: 999, background: 'var(--accent)', color: 'white', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 17}}>2</span>
                Retrieval on LightRAG
              </div>
              <div style={{display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end'}}>
                <Tag>graph + vector index</Tag>
                <span style={{opacity: interpolate(ms, [notMemoryAt, notMemoryAt + 320], [0, 1], clamp)}}>
                  <Tag accent>not model memory</Tag>
                </span>
              </div>
            </div>

            <div style={{flex: 1, marginTop: 4, position: 'relative'}}>
              <Graph ms={ms} graphAt={graphAt} />
            </div>

            <div style={{display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', ...appear(ms, approvedAt, 10)}}>
              <span style={{fontSize: 15, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-secondary)'}}>approved documents</span>
              <span style={{fontSize: 16, color: 'var(--text-secondary)'}}>{docCount} retrieved</span>
              {docPublishers.slice(0, 3).map((publisher) => (
                <span
                  key={publisher}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 7,
                    padding: '5px 10px',
                    borderRadius: 8,
                    border: '1px solid var(--border)',
                    background: 'var(--surface)',
                    fontSize: 15,
                    fontWeight: 650,
                  }}
                >
                  {publisher}
                  <span style={{fontSize: 13, fontWeight: 800, color: 'var(--approved-text)', background: 'var(--approved-bg)', borderRadius: 5, padding: '2px 6px'}}>A</span>
                </span>
              ))}
              {docPublishers.length > 3 && (
                <span style={{fontSize: 15, fontWeight: 650, color: 'var(--text-secondary)'}}>+{docPublishers.length - 3} more</span>
              )}
            </div>
            <div
              style={{
                ...appear(ms, newerAt, 10),
                marginTop: 9,
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 16,
                lineHeight: 1.25,
                fontWeight: 650,
                color: 'var(--accent-hover)',
              }}
            >
              <span style={{display: 'inline-block', width: 8, height: 8, borderRadius: 999, background: 'var(--accent)', flexShrink: 0}} />
              Newer studies can be indexed after the model's training cut-off.
            </div>
          </div>

          <div
            className="card"
            style={{
              ...appear(ms, modelAt, 16),
              flex: 1,
              minHeight: 0,
              padding: '16px 20px 14px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              display: 'flex',
              flexDirection: 'column',
              overflow: 'hidden',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 12, fontSize: 21, fontWeight: 750}}>
                <span style={{width: 32, height: 32, borderRadius: 999, background: 'var(--accent)', color: 'white', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 17}}>3</span>
                Schema-validated verification
              </div>
              <span
                style={{
                  ...appear(ms, schemaAt, 0),
                  fontSize: 15,
                  fontWeight: 800,
                  letterSpacing: '0.08em',
                  textTransform: 'uppercase',
                  color: 'var(--approved-text)',
                  background: 'var(--approved-bg)',
                  border: '1.5px solid oklch(0.78 0.06 155)',
                  borderRadius: 999,
                  padding: '5px 12px',
                }}
              >
                schema ✓ validated
              </span>
            </div>

            <div style={{display: 'flex', gap: 16, marginTop: 10, flex: 1, minHeight: 0}}>
              <div
                className="mono"
                style={{
                  flex: 1,
                  background: 'var(--surface)',
                  border: '1px solid var(--border)',
                  borderRadius: 12,
                  padding: '10px 14px',
                  fontSize: 16.5,
                  lineHeight: '23px',
                  whiteSpace: 'pre',
                  overflow: 'hidden',
                }}
              >
                {`{
  "statement_id": "${s2?.id ?? 'S2'}",
  "verdict": "${s2?.verdict ?? 'false'}",
  "evidence_links": [
`}
                {linksByStance.map((link, i) => (
                  <span key={i}>{`    { "evidence_id": "${link.evidenceId}", "stance": "${link.stance}" }${i < linksByStance.length - 1 ? ',' : ''}\n`}</span>
                ))}
                {'  ]\n}\n'}
              </div>
              <div style={{width: 310, display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 14}}>
                <div style={{...appear(ms, checkAt, 12), padding: '14px 15px', borderRadius: 14, background: 'var(--approved-bg)', border: '1.5px solid oklch(0.78 0.06 155)'}}>
                  <div style={{fontSize: 14, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--approved-text)'}}>evidence IDs checked</div>
                  <div style={{marginTop: 6, fontSize: 19, fontWeight: 750, color: 'var(--approved-text)'}}>{evidenceIds.join(' · ')}</div>
                  <div style={{marginTop: 5, fontSize: 15, color: 'var(--text-secondary)'}}>all present in the retrieved set</div>
                </div>
                <div style={{...appear(ms, checkAt + 250, 12), fontSize: 17, lineHeight: 1.35, color: 'var(--text-secondary)'}}>
                  The model returns structured data; code validates the shape and rejects unknown evidence.
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
