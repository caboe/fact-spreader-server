import type { components } from './openapi';

type Statement = components['schemas']['Statement'];
type LayerCarrier = { layer?: Statement['layer'] | null };

/**
 * Statements stored before the layer field existed carry no layer; the backend defaults
 * them to fact. Anything except the explicit narrative layer is fact analysis.
 */
export function statementLayer(statement: LayerCarrier): 'fact' | 'narrative' {
  return statement.layer === 'narrative' ? 'narrative' : 'fact';
}

export function factStatements<T extends LayerCarrier>(
  statements: readonly T[] | null | undefined,
): T[] {
  return (statements ?? []).filter((statement) => statementLayer(statement) === 'fact');
}

export function narrativeStatements<T extends LayerCarrier>(
  statements: readonly T[] | null | undefined,
): T[] {
  return (statements ?? []).filter((statement) => statementLayer(statement) === 'narrative');
}
