import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import voice from '../data/voice.json';
import {PRE_MS, findPhraseMs, type VoiceClip} from '../timing';
import {Brand, Captions, ClipAudio} from '../components/ClipFx';

const clip = voice.clips.A6 as VoiceClip;
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const appear = (ms: number, startMs: number, distance = 14): React.CSSProperties => {
  const t = interpolate(ms, [startMs, startMs + 340], [0, 1], clamp);
  return {opacity: t, transform: `translateY(${(1 - t) * distance}px)`};
};

type NodeProps = {
  active: boolean;
  width: number;
  height?: number;
  title: string;
  subtitle: string;
  badge?: string;
  accent?: boolean;
};

const NodeCard: React.FC<NodeProps> = ({active, width, height = 92, title, subtitle, badge, accent}) => (
  <div
    className="card"
    style={{
      width,
      height,
      padding: '13px 16px',
      borderRadius: 15,
      boxShadow: 'var(--panel-shadow-soft)',
      display: 'flex',
      flexDirection: 'column',
      justifyContent: 'center',
      borderColor: active ? 'var(--accent)' : accent ? 'var(--accent)' : 'var(--border)',
      borderWidth: active ? 2.2 : 1.2,
      background: active ? 'var(--surface-selected)' : accent ? 'var(--surface)' : 'var(--surface-raised)',
    }}
  >
    <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8}}>
      <span style={{fontSize: 23, fontWeight: 800, letterSpacing: '-0.01em', color: active ? 'var(--accent-hover)' : 'var(--text)'}}>{title}</span>
      {badge && <span style={{fontSize: 13, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--accent)', background: 'var(--surface-selected)', borderRadius: 6, padding: '3px 7px'}}>{badge}</span>}
    </div>
    <div style={{marginTop: 5, fontSize: 16, lineHeight: 1.3, color: 'var(--text-secondary)'}}>{subtitle}</div>
  </div>
);

const Arrow: React.FC<{x1: number; y1: number; x2: number; y2: number; active?: boolean; dashed?: boolean}> = ({x1, y1, x2, y2, active, dashed}) => (
  <line
    x1={x1} y1={y1} x2={x2} y2={y2}
    stroke={active ? 'oklch(0.42 0.098 255 / 0.95)' : 'oklch(0.6 0.025 235 / 0.7)'}
    strokeWidth={active ? 3 : 2}
    strokeDasharray={dashed ? '7 6' : undefined}
    markerEnd="url(#arch-arrow)"
  />
);

export const A6Architecture: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ms = (frame / fps) * 1000 - PRE_MS;
  const enter = interpolate(frame, [0, 16], [0, 1], clamp);

  const gatewayAt = findPhraseMs(clip, 'one LLM gateway', 0.08);
  const policyAt = findPhraseMs(clip, 'data-flow policy', 0.15);
  const budgetAt = findPhraseMs(clip, 'budgets', 0.2);
  const lightragAt = findPhraseMs(clip, 'Stock LightRAG', 0.27);
  const neverAt = findPhraseMs(clip, 'never forked', 0.3);
  const postgresAt = findPhraseMs(clip, 'Postgres with pgvector', 0.36);
  const workerAt = findPhraseMs(clip, 'a job worker', 0.45);
  const clientAt = findPhraseMs(clip, 'a client generated', 0.52);
  const federationAt = findPhraseMs(clip, 'and federation', 0.62);
  const signedAt = findPhraseMs(clip, 'signed sync', 0.68);
  const specAt = findPhraseMs(clip, 'I wrote the specification', 0.75);
  const invariantsAt = findPhraseMs(clip, 'the invariants', 0.79);
  const gatesAt = findPhraseMs(clip, 'acceptance gates', 0.83);
  const agentsAt = findPhraseMs(clip, 'AI coding agents', 0.9);

  const activeGateway = ms >= gatewayAt;
  const activeLightrag = ms >= lightragAt;
  const activePostgres = ms >= postgresAt;
  const activeWorker = ms >= workerAt;
  const activeClient = ms >= clientAt;
  const activeFederation = ms >= federationAt;

  const chip = (text: string, visible: boolean, accent = false): React.CSSProperties => ({
    ...appear(ms, visible === true ? 0 : 0, 0),
    opacity: visible ? 1 : 0,
    transform: `translateY(${visible ? 0 : 12}px)`,
    display: 'inline-flex',
    alignItems: 'center',
    gap: 9,
    padding: '9px 16px',
    borderRadius: 999,
    fontSize: 19,
    fontWeight: 750,
    color: accent ? 'var(--accent-hover)' : 'var(--text)',
    background: accent ? 'var(--surface-selected)' : 'var(--surface-raised)',
    border: `1.5px solid ${accent ? 'var(--accent)' : 'var(--border)'}`,
  });

  return (
    <div className="scene">
      <ClipAudio clip={clip} />

      <div style={{position: 'absolute', left: 88, right: 88, top: 58, display: 'flex', alignItems: 'center', justifyContent: 'space-between', opacity: enter}}>
        <Brand size={40} />
        <div className="eyebrow">Architecture</div>
      </div>

      <div style={{position: 'absolute', left: 88, top: 114, right: 88, opacity: enter, fontFamily: 'var(--font-display)', fontWeight: 560, fontSize: 46, letterSpacing: '-0.012em', lineHeight: 1.1}}>
        The system around the model.
      </div>

      <div style={{position: 'absolute', left: 88, right: 88, top: 186, bottom: 150, display: 'flex', flexDirection: 'column', gap: 16}}>
        <div style={{position: 'relative', flex: 1, minHeight: 0}}>
          <svg viewBox="0 0 1744 638" preserveAspectRatio="none" style={{position: 'absolute', inset: 0, width: '100%', height: '100%', overflow: 'visible'}}>
            <defs>
              <marker id="arch-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                <path d="M0,0 L9,4.5 L0,9 Z" fill="oklch(0.42 0.098 255 / 0.75)" />
              </marker>
            </defs>
            <Arrow x1={280} y1={76} x2={302} y2={76} active={activeClient} />
            <Arrow x1={490} y1={76} x2={512} y2={76} active={true} />
            <Arrow x1={790} y1={76} x2={812} y2={76} active={activeClient} />
            <Arrow x1={1050} y1={76} x2={1072} y2={76} active={activeGateway} />
            <Arrow x1={1380} y1={76} x2={1402} y2={76} active={activeGateway} />
            <Arrow x1={935} y1={122} x2={935} y2={198} active={activeWorker} />
            <line x1={550} y1={198} x2={1305} y2={198} stroke="oklch(0.6 0.025 235 / 0.75)" strokeWidth="2" />
            <Arrow x1={550} y1={198} x2={550} y2={238} active={activePostgres} />
            <Arrow x1={830} y1={198} x2={830} y2={238} active={activeWorker} />
            <Arrow x1={1305} y1={198} x2={1305} y2={238} active={activeLightrag} />
          </svg>

          <div style={{position: 'absolute', left: 30, top: 30}}>
            <NodeCard width={250} active={activeClient} title="Client" subtitle="SvelteKit SPA · API client from OpenAPI" />
          </div>
          <div style={{position: 'absolute', left: 310, top: 30}}>
            <NodeCard width={180} active={true} title="Caddy" subtitle="HTTPS edge" />
          </div>
          <div style={{position: 'absolute', left: 520, top: 30}}>
            <NodeCard width={270} active={true} title="FastAPI" subtitle="server-side permissions · contracts" />
          </div>
          <div style={{position: 'absolute', left: 820, top: 30}}>
            <NodeCard width={230} active={activeWorker} title="Worker" subtitle="pipeline jobs" />
          </div>
          <div style={{position: 'absolute', left: 1080, top: 30}}>
            <NodeCard width={300} active={activeGateway} title="LLM gateway" subtitle="every model call · data-flow policy · budgets · usage" badge={ms >= policyAt ? 'policy' : undefined} accent={true} />
          </div>
          <div style={{position: 'absolute', left: 1410, top: 30}}>
            <NodeCard width={300} active={activeGateway} title="Model providers" subtitle="configured models · encrypted keys · tested capabilities" />
          </div>

          <div style={{position: 'absolute', left: 400, top: 248}}>
            <NodeCard width={300} active={activePostgres} title="Postgres" subtitle="pgvector + Apache AGE" />
          </div>
          <div style={{position: 'absolute', left: 720, top: 248}}>
            <NodeCard width={220} active={activeWorker} title="Redis" subtitle="queue + cache" />
          </div>
          <div style={{position: 'absolute', left: 1140, top: 248}}>
            <NodeCard width={330} active={activeLightrag} title="LightRAG" subtitle="stock · pinned · via HTTP API · never forked" badge={ms >= neverAt ? 'stock' : undefined} accent={true} />
          </div>

          <div
            className="card"
            style={{
              position: 'absolute',
              left: 400,
              top: 430,
              width: 900,
              height: 160,
              padding: '18px 24px',
              borderRadius: 18,
              boxShadow: 'var(--panel-shadow-soft)',
              borderColor: activeFederation ? 'var(--accent)' : 'var(--border)',
              borderWidth: activeFederation ? 2.2 : 1.2,
              background: activeFederation ? 'var(--surface-selected)' : 'var(--surface)',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'center',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
              <span style={{fontSize: 23, fontWeight: 800}}>Federation</span>
              <span style={{fontSize: 15, fontWeight: 750, color: activeFederation ? 'var(--accent)' : 'var(--text-secondary)'}}>approved documents only</span>
            </div>
            <div style={{marginTop: 12, display: 'flex', alignItems: 'center', gap: 18}}>
              <div style={{flex: 1, padding: '10px 14px', borderRadius: 11, background: 'var(--surface-raised)', border: '1px solid var(--border)', fontSize: 18, fontWeight: 650}}>Instance</div>
              <span style={{fontSize: 18, fontWeight: 700, color: activeFederation ? 'var(--accent)' : 'var(--text-secondary)'}}>↔ signed sync</span>
              <div style={{flex: 1, padding: '10px 14px', borderRadius: 11, background: 'var(--surface-raised)', border: '1px solid var(--border)', fontSize: 18, fontWeight: 650}}>Peer instance</div>
            </div>
          </div>
        </div>

        <div
          className="card"
          style={{
            ...appear(ms, specAt, 10),
            height: 78,
            borderRadius: 16,
            boxShadow: 'var(--panel-shadow-soft)',
            background: 'var(--surface)',
            display: 'flex',
            alignItems: 'center',
            gap: 14,
            padding: '0 22px',
          }}
        >
          <span style={{fontSize: 15, letterSpacing: '0.12em', textTransform: 'uppercase', fontWeight: 800, color: 'var(--text-secondary)', width: 90}}>By me</span>
          <span style={chip('Specification', ms >= specAt)}>Specification</span>
          <span style={chip('Invariants', ms >= invariantsAt)}>Invariants</span>
          <span style={chip('Acceptance gates', ms >= gatesAt)}>Acceptance gates</span>
          <span style={{fontSize: 26, color: 'var(--border-strong)', opacity: ms >= gatesAt ? 1 : 0.25}}>→</span>
          <span style={chip('AI coding agents working under them', ms >= agentsAt, true)}>AI coding agents working under them</span>
        </div>
      </div>

      <Captions clip={clip} />
    </div>
  );
};
