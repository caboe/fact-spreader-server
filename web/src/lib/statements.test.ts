import { describe, expect, it } from 'vitest';
import type { components } from './openapi';
import {
  factStatements,
  narrativeStatements,
  statementLayer,
} from './statements';

type Statement = components['schemas']['Statement'];

function statement(overrides: Record<string, unknown>): Statement {
  return {
    id: 'S1',
    text: 'A statement.',
    span: { start: 0, end: 12, text: 'A statement.' },
    kind: 'fact',
    ...overrides,
  } as Statement;
}

describe('report statement layering', () => {
  it('treats a statement stored before the layer field as a fact', () => {
    const old = statement({});
    expect(statementLayer(old)).toBe('fact');
    expect(factStatements([old])).toEqual([old]);
    expect(narrativeStatements([old])).toEqual([]);
  });

  it('separates narrative statements and ignores unknown newer fields', () => {
    const future = statement({ future_field: { ignored: true } });
    const narrative = statement({
      layer: 'narrative',
      narrative: {
        framing_summary: 'Frames the figure without its context.',
        pattern: 'composition_effect',
      },
    });
    expect(factStatements([future, narrative])).toEqual([future]);
    expect(narrativeStatements([future, narrative])).toEqual([narrative]);
  });
});
