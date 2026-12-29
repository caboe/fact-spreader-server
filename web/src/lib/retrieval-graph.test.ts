import { describe, expect, it, vi } from 'vitest';
import type { components } from './openapi';
import {
  buildRetrievalGraph,
  type GraphEdge,
  type GraphNode,
  type RawRetrievalGraphInput,
  type RetrievalGraphModel,
  type SourceDocumentRef,
} from './retrieval-graph';

type RawDocument = components['schemas']['RawRetrievalDocument'];
type RawDocumentSummary = RawDocument['document'];

function document(
  id: string,
  version: number,
  overrides: Partial<RawDocumentSummary> = {},
): RawDocument {
  return {
    document: {
      id,
      version,
      title: `Title ${id}`,
      publisher: 'Test publisher',
      language: 'en',
      redistribution: 'full_text',
      source_quality: 'B',
      document_role: 'evidence',
      url: `https://example.org/${id}`,
      publication_date: null,
      license: null,
      ...overrides,
    },
    chunks: [],
  };
}

function graphInput(
  parts: { documents?: unknown; entities?: unknown; relationships?: unknown } = {},
): RawRetrievalGraphInput {
  return parts as unknown as RawRetrievalGraphInput;
}

function deepFreeze(value: unknown): void {
  if (value === null || typeof value !== 'object' || Object.isFrozen(value)) return;
  Object.freeze(value);
  for (const key of Object.keys(value)) {
    deepFreeze((value as Record<string, unknown>)[key]);
  }
}

function nodeNamed(model: RetrievalGraphModel, name: string): GraphNode {
  const node = model.nodes.find((candidate) => candidate.name === name);
  if (node === undefined) throw new Error(`expected a node named ${name}`);
  return node;
}

function edgeAt(model: RetrievalGraphModel, id: string): GraphEdge {
  const edge = model.edges.find((candidate) => candidate.id === id);
  if (edge === undefined) throw new Error(`expected an edge with id ${id}`);
  return edge;
}

function onlySource(model: RetrievalGraphModel, entityName: string): SourceDocumentRef {
  const source = nodeNamed(model, entityName).sources[0];
  if (source === undefined) throw new Error(`expected a source on ${entityName}`);
  return source;
}

function sourceKeys(sources: readonly SourceDocumentRef[]): string[] {
  return sources.map((source) => source.key);
}

/**
 * A compact fixture with duplicate entities and documents, a wrong-typed field, a malformed
 * entity, parallel edges, an endpoint-only node and a malformed relationship. Shared by the
 * purity and determinism tests.
 */
function richGraph(): RawRetrievalGraphInput {
  return graphInput({
    documents: [
      document('doc_1', 1),
      document('doc_1', 1, { title: 'Duplicate first-wins title' }),
      document('doc_2', 2),
    ],
    entities: [
      {
        entity_name: 'Rent',
        entity_type: 'concept',
        description: 'First description.',
        keywords: 'a, b',
        weight: 0.25,
        file_path: 'doc_1@v1<SEP>doc_2@v2',
      },
      {
        entity_name: 'Rent',
        entity_type: 'indicator',
        description: 'Second description.',
        keywords: ['b', 'c'],
        weight: 0.9,
        file_path: 'doc_2@v2',
      },
      {
        entity_name: 'Household',
        description: 'People sharing a dwelling.',
        keywords: 'rent',
        file_path: 42,
      },
      { entity_name: '   ' },
    ],
    relationships: [
      {
        src_id: 'Rent',
        tgt_id: 'Household',
        description: 'Edge one.',
        keywords: 'a, b',
        weight: 1,
        file_path: 'doc_1@v1<SEP>doc_2@v2',
      },
      {
        src_id: 'Household',
        tgt_id: 'Missing endpoint',
        description: 'Edge two.',
        file_path: 'doc_2@v2',
      },
      { src_id: 'Rent', tgt_id: 'Household', description: 'Edge three.' },
      { src_id: 'Rent', tgt_id: 7 },
    ],
  });
}

describe('buildRetrievalGraph', () => {
  it('builds nodes and edges from ordinary typed records with resolved sources and URLs', () => {
    const input = graphInput({
      documents: [
        document('doc_1', 1, {
          title: 'Housing report',
          publisher: 'Test Institute',
          url: 'https://example.org/report',
        }),
        document('doc_2', 2, {
          title: 'Rent briefing',
          publisher: 'City Office',
          url: 'http://example.org/rent',
        }),
      ],
      entities: [
        {
          entity_name: 'Rent',
          entity_type: 'economic_indicator',
          description: 'Monthly rent paid by households.',
          keywords: 'housing, rent, affordability',
          weight: 0.75,
          file_path: 'doc_1@v1<SEP>doc_2@v2',
        },
        {
          entity_name: 'Household',
          entity_type: 'group',
          description: 'People sharing a dwelling.',
          keywords: ['income', 'rent'],
          weight: 0.5,
          file_path: 'doc_2@v2',
        },
        {
          entity_name: 'City',
          entity_type: 'place',
          description: 'A city.',
          file_path: 'doc_1@v1',
        },
      ],
      relationships: [
        {
          src_id: 'Rent',
          tgt_id: 'Household',
          description: 'Households pay rent.',
          keywords: 'rent, expense',
          weight: 1.25,
          file_path: 'doc_1@v1<SEP>doc_2@v2',
        },
        {
          src_id: 'Household',
          tgt_id: 'City',
          description: 'Households live in cities.',
          keywords: ['city', 'housing'],
          file_path: 'doc_2@v2',
        },
      ],
    });

    const model = buildRetrievalGraph(input);
    const reportSource: SourceDocumentRef = {
      key: 'doc_1@v1',
      documentId: 'doc_1',
      version: 1,
      title: 'Housing report',
      publisher: 'Test Institute',
      url: 'https://example.org/report',
    };
    const briefingSource: SourceDocumentRef = {
      key: 'doc_2@v2',
      documentId: 'doc_2',
      version: 2,
      title: 'Rent briefing',
      publisher: 'City Office',
      url: 'http://example.org/rent',
    };

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes).toEqual([
      {
        id: 'node:0',
        name: 'Rent',
        endpointOnly: false,
        entityTypes: ['economic_indicator'],
        descriptions: ['Monthly rent paid by households.'],
        keywords: ['housing', 'rent', 'affordability'],
        weight: 0.75,
        sources: [reportSource, briefingSource],
      },
      {
        id: 'node:1',
        name: 'Household',
        endpointOnly: false,
        entityTypes: ['group'],
        descriptions: ['People sharing a dwelling.'],
        keywords: ['income', 'rent'],
        weight: 0.5,
        sources: [briefingSource],
      },
      {
        id: 'node:2',
        name: 'City',
        endpointOnly: false,
        entityTypes: ['place'],
        descriptions: ['A city.'],
        keywords: [],
        weight: null,
        sources: [reportSource],
      },
    ]);
    expect(model.edges).toEqual([
      {
        id: 'relationship:0',
        sourceId: 'node:0',
        targetId: 'node:1',
        sourceName: 'Rent',
        targetName: 'Household',
        descriptions: ['Households pay rent.'],
        keywords: ['rent', 'expense'],
        weight: 1.25,
        sources: [reportSource, briefingSource],
      },
      {
        id: 'relationship:1',
        sourceId: 'node:1',
        targetId: 'node:2',
        sourceName: 'Household',
        targetName: 'City',
        descriptions: ['Households live in cities.'],
        keywords: ['city', 'housing'],
        weight: null,
        sources: [briefingSource],
      },
    ]);
  });

  it('merges duplicate entity records that share one exact name without counting them as malformed', () => {
    const input = graphInput({
      documents: [document('doc_1', 1), document('doc_2', 1)],
      entities: [
        {
          entity_name: 'Rent',
          entity_type: 'concept',
          description: 'First',
          keywords: 'a, b',
          weight: 0.25,
          file_path: 'doc_1@v1<SEP>doc_1@v1',
        },
        {
          entity_name: 'Rent',
          entity_type: 'concept',
          description: 'First',
          keywords: ['b', 'c'],
          weight: 0.9,
          file_path: 'doc_1@v1',
        },
        {
          entity_name: 'Rent',
          entity_type: 'indicator',
          description: 'Second',
          keywords: 'a',
          weight: 0.1,
          file_path: 'doc_2@v1',
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes).toHaveLength(1);
    const rent = nodeNamed(model, 'Rent');
    expect(rent).toMatchObject({
      id: 'node:0',
      name: 'Rent',
      endpointOnly: false,
      entityTypes: ['concept', 'indicator'],
      descriptions: ['First', 'Second'],
      keywords: ['a', 'b', 'c'],
      weight: 0.25,
    });
    expect(sourceKeys(rent.sources)).toEqual(['doc_1@v1', 'doc_2@v1']);
  });

  it('creates endpoint-only nodes after all entity nodes for relationship endpoints without entities', () => {
    const input = graphInput({
      documents: [document('doc_1', 1)],
      entities: [
        {
          entity_name: 'Existing one',
          entity_type: 'person',
          description: 'Has a record.',
          keywords: 'one',
          weight: 1,
          file_path: 'doc_1@v1',
        },
        {
          entity_name: 'Existing two',
          entity_type: 'person',
          description: 'Also has a record.',
          keywords: 'two',
          weight: 2,
          file_path: 'doc_1@v1',
        },
      ],
      relationships: [
        {
          src_id: 'Existing one',
          tgt_id: 'Missing one',
          description: 'Edge text',
          keywords: 'edge, keyword',
          weight: 4,
          file_path: 'doc_1@v1',
        },
        {
          src_id: 'Missing two',
          tgt_id: 'Existing two',
          description: 'Other text',
          file_path: 'doc_1@v1',
        },
        { src_id: 'Missing two', tgt_id: 'Missing one', description: 'Third', file_path: 'doc_1@v1' },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes.map((node) => node.name)).toEqual([
      'Existing one',
      'Existing two',
      'Missing one',
      'Missing two',
    ]);
    expect(model.nodes.map((node) => node.id)).toEqual(['node:0', 'node:1', 'node:2', 'node:3']);
    expect(model.nodes.map((node) => node.endpointOnly)).toEqual([false, false, true, true]);
    expect(nodeNamed(model, 'Missing one')).toEqual({
      id: 'node:2',
      name: 'Missing one',
      endpointOnly: true,
      entityTypes: [],
      descriptions: [],
      keywords: [],
      weight: null,
      sources: [],
    });
    expect(nodeNamed(model, 'Missing two')).toEqual({
      id: 'node:3',
      name: 'Missing two',
      endpointOnly: true,
      entityTypes: [],
      descriptions: [],
      keywords: [],
      weight: null,
      sources: [],
    });
    expect(edgeAt(model, 'relationship:0')).toMatchObject({
      sourceId: 'node:0',
      targetId: 'node:2',
      sourceName: 'Existing one',
      targetName: 'Missing one',
      descriptions: ['Edge text'],
      keywords: ['edge', 'keyword'],
      weight: 4,
    });
    expect(edgeAt(model, 'relationship:1')).toMatchObject({
      sourceId: 'node:3',
      targetId: 'node:1',
      sourceName: 'Missing two',
      targetName: 'Existing two',
    });
    expect(edgeAt(model, 'relationship:2')).toMatchObject({
      sourceId: 'node:3',
      targetId: 'node:2',
    });
  });

  it('keeps disconnected entities as nodes without inventing edges', () => {
    const input = graphInput({
      entities: [
        { entity_name: 'Island', entity_type: 'place' },
        { entity_name: 'Peninsula', entity_type: 'place' },
        { entity_name: 'Atoll', entity_type: 'place' },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes.map((node) => ({ id: node.id, name: node.name, endpointOnly: node.endpointOnly }))).toEqual([
      { id: 'node:0', name: 'Island', endpointOnly: false },
      { id: 'node:1', name: 'Peninsula', endpointOnly: false },
      { id: 'node:2', name: 'Atoll', endpointOnly: false },
    ]);
    expect(model.edges).toEqual([]);
    for (const node of model.nodes) {
      expect(node.sources).toEqual([]);
      expect(node.weight).toBeNull();
    }
  });

  it('keeps a self-loop as a valid edge from a node to itself', () => {
    const input = graphInput({
      entities: [{ entity_name: 'Loop', entity_type: 'concept' }],
      relationships: [
        {
          src_id: 'Loop',
          tgt_id: 'Loop',
          description: 'Points to itself.',
          keywords: 'self',
          weight: 2,
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes).toHaveLength(1);
    expect(model.edges).toEqual([
      {
        id: 'relationship:0',
        sourceId: 'node:0',
        targetId: 'node:0',
        sourceName: 'Loop',
        targetName: 'Loop',
        descriptions: ['Points to itself.'],
        keywords: ['self'],
        weight: 2,
        sources: [],
      },
    ]);
  });

  it('keeps cycles as edges without inventing a start or direction', () => {
    const input = graphInput({
      entities: [{ entity_name: 'A' }, { entity_name: 'B' }, { entity_name: 'C' }],
      relationships: [
        { src_id: 'A', tgt_id: 'B' },
        { src_id: 'B', tgt_id: 'C' },
        { src_id: 'C', tgt_id: 'A' },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes.map((node) => [node.id, node.name])).toEqual([
      ['node:0', 'A'],
      ['node:1', 'B'],
      ['node:2', 'C'],
    ]);
    expect(
      model.edges.map((edge) => ({
        id: edge.id,
        sourceId: edge.sourceId,
        targetId: edge.targetId,
      })),
    ).toEqual([
      { id: 'relationship:0', sourceId: 'node:0', targetId: 'node:1' },
      { id: 'relationship:1', sourceId: 'node:1', targetId: 'node:2' },
      { id: 'relationship:2', sourceId: 'node:2', targetId: 'node:0' },
    ]);
  });

  it('keeps parallel relationships as distinct edges in input-index order', () => {
    const input = graphInput({
      documents: [document('doc_1', 1), document('doc_2', 1)],
      entities: [{ entity_name: 'A' }, { entity_name: 'B' }],
      relationships: [
        {
          src_id: 'A',
          tgt_id: 'B',
          description: 'First parallel edge.',
          keywords: 'first',
          weight: 1,
          file_path: 'doc_1@v1',
        },
        {
          src_id: 'A',
          tgt_id: 'B',
          description: 'Second parallel edge.',
          keywords: 'second',
          weight: 2,
          file_path: 'doc_2@v1',
        },
        { src_id: 'A', tgt_id: '' },
        {
          src_id: 'A',
          tgt_id: 'B',
          description: 'Third parallel edge.',
          keywords: 'third',
          weight: 3,
          file_path: 'doc_1@v1<SEP>doc_2@v1',
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 1 });
    expect(model.nodes).toHaveLength(2);
    expect(
      model.edges.map((edge) => ({
        id: edge.id,
        sourceId: edge.sourceId,
        targetId: edge.targetId,
        description: edge.descriptions[0],
        keywords: edge.keywords,
        weight: edge.weight,
        sources: sourceKeys(edge.sources),
      })),
    ).toEqual([
      {
        id: 'relationship:0',
        sourceId: 'node:0',
        targetId: 'node:1',
        description: 'First parallel edge.',
        keywords: ['first'],
        weight: 1,
        sources: ['doc_1@v1'],
      },
      {
        id: 'relationship:1',
        sourceId: 'node:0',
        targetId: 'node:1',
        description: 'Second parallel edge.',
        keywords: ['second'],
        weight: 2,
        sources: ['doc_2@v1'],
      },
      {
        id: 'relationship:3',
        sourceId: 'node:0',
        targetId: 'node:1',
        description: 'Third parallel edge.',
        keywords: ['third'],
        weight: 3,
        sources: ['doc_1@v1', 'doc_2@v1'],
      },
    ]);
  });

  it('treats entity names as exact strings without case folding or trimming', () => {
    const input = graphInput({
      entities: [
        { entity_name: 'Rent', entity_type: 'first' },
        { entity_name: 'rent', entity_type: 'lower' },
        { entity_name: ' Rent ', entity_type: 'padded' },
        { entity_name: 'Rent', entity_type: 'merged' },
        { entity_name: 'Rent ', entity_type: 'trailing' },
      ],
      relationships: [
        { src_id: ' Rent ', tgt_id: 'Rent' },
        { src_id: 'rent', tgt_id: 'RENT' },
        { src_id: 'Rent ', tgt_id: ' Rent ' },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(
      model.nodes.map((node) => ({ id: node.id, name: node.name, endpointOnly: node.endpointOnly })),
    ).toEqual([
      { id: 'node:0', name: 'Rent', endpointOnly: false },
      { id: 'node:1', name: 'rent', endpointOnly: false },
      { id: 'node:2', name: ' Rent ', endpointOnly: false },
      { id: 'node:3', name: 'Rent ', endpointOnly: false },
      { id: 'node:4', name: 'RENT', endpointOnly: true },
    ]);
    expect(nodeNamed(model, 'Rent').entityTypes).toEqual(['first', 'merged']);
    expect(nodeNamed(model, 'RENT')).toEqual({
      id: 'node:4',
      name: 'RENT',
      endpointOnly: true,
      entityTypes: [],
      descriptions: [],
      keywords: [],
      weight: null,
      sources: [],
    });
    expect(
      model.edges.map((edge) => ({
        sourceId: edge.sourceId,
        targetId: edge.targetId,
        sourceName: edge.sourceName,
        targetName: edge.targetName,
      })),
    ).toEqual([
      { sourceId: 'node:2', targetId: 'node:0', sourceName: ' Rent ', targetName: 'Rent' },
      { sourceId: 'node:1', targetId: 'node:4', sourceName: 'rent', targetName: 'RENT' },
      { sourceId: 'node:3', targetId: 'node:2', sourceName: 'Rent ', targetName: ' Rent ' },
    ]);
  });

  it('counts malformed entity records without creating nodes', () => {
    const malformed = [
      {},
      { entity_name: 42 },
      { entity_name: '   ' },
      { entity_name: '\t\n' },
      { entity_name: null },
      { entity_name: ['Rent'] },
      null,
      'Rent',
      ['Rent'],
    ];
    const input = graphInput({
      entities: [...malformed, { entity_name: 'Valid', entity_type: 'concept' }],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: malformed.length, relationships: 0 });
    expect(model.nodes).toEqual([
      {
        id: 'node:0',
        name: 'Valid',
        endpointOnly: false,
        entityTypes: ['concept'],
        descriptions: [],
        keywords: [],
        weight: null,
        sources: [],
      },
    ]);
    expect(model.edges).toEqual([]);
  });

  it('counts malformed relationship records without creating nodes or edges', () => {
    const malformed = [
      {},
      { src_id: 'A' },
      { tgt_id: 'A' },
      { src_id: 7, tgt_id: 'A' },
      { src_id: 'Ghost', tgt_id: 7 },
      { src_id: '  ', tgt_id: 'A' },
      { src_id: 'A', tgt_id: '\n' },
      { src_id: 'A', tgt_id: null },
      null,
      'A',
      ['A', 'A'],
    ];
    const input = graphInput({
      entities: [{ entity_name: 'A', entity_type: 'concept' }],
      relationships: [...malformed, { src_id: 'A', tgt_id: 'A', description: 'Still valid.' }],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: malformed.length });
    expect(model.nodes.map((node) => node.name)).toEqual(['A']);
    expect(model.nodes[0]?.endpointOnly).toBe(false);
    expect(model.edges).toEqual([
      {
        id: 'relationship:11',
        sourceId: 'node:0',
        targetId: 'node:0',
        sourceName: 'A',
        targetName: 'A',
        descriptions: ['Still valid.'],
        keywords: [],
        weight: null,
        sources: [],
      },
    ]);
  });

  it('ignores wrong-typed optional entity and relationship fields while keeping records drawable', () => {
    const input = graphInput({
      documents: [document('doc_1', 1)],
      entities: [
        {
          entity_name: 'Odd entity',
          entity_type: 7,
          description: ['not', 'a', 'string'],
          keywords: 42,
          weight: '0.5',
          file_path: ['doc_1@v1'],
        },
        {
          entity_name: 'Odd types',
          entity_type: {},
          description: null,
          keywords: { rent: true },
          weight: null,
          file_path: 42,
        },
        {
          entity_name: 'Mixed keywords',
          keywords: ['kept', 7, null, '  spaced  ', 'kept', ''],
        },
        {
          entity_name: 'Partially valid',
          entity_type: 'place',
          description: '  keeps spaces  ',
          keywords: ' one , ,two ',
          weight: 3,
          file_path: 'doc_1@v1',
        },
      ],
      relationships: [
        {
          src_id: 'Odd entity',
          tgt_id: 'Odd types',
          description: 42,
          keywords: { a: 1 },
          weight: '1',
          file_path: ['doc_1@v1'],
        },
        {
          src_id: 'Partially valid',
          tgt_id: 'Mixed keywords',
          description: '  edge text  ',
          keywords: ['a', 3, ' a ', 'b'],
          weight: 0,
          file_path: 'doc_1@v1',
        },
      ],
    });

    const model = buildRetrievalGraph(input);
    const docSource: SourceDocumentRef = {
      key: 'doc_1@v1',
      documentId: 'doc_1',
      version: 1,
      title: 'Title doc_1',
      publisher: 'Test publisher',
      url: 'https://example.org/doc_1',
    };

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes).toEqual([
      {
        id: 'node:0',
        name: 'Odd entity',
        endpointOnly: false,
        entityTypes: [],
        descriptions: [],
        keywords: [],
        weight: null,
        sources: [],
      },
      {
        id: 'node:1',
        name: 'Odd types',
        endpointOnly: false,
        entityTypes: [],
        descriptions: [],
        keywords: [],
        weight: null,
        sources: [],
      },
      {
        id: 'node:2',
        name: 'Mixed keywords',
        endpointOnly: false,
        entityTypes: [],
        descriptions: [],
        keywords: ['kept', 'spaced'],
        weight: null,
        sources: [],
      },
      {
        id: 'node:3',
        name: 'Partially valid',
        endpointOnly: false,
        entityTypes: ['place'],
        descriptions: ['  keeps spaces  '],
        keywords: ['one', 'two'],
        weight: 3,
        sources: [docSource],
      },
    ]);
    expect(model.edges).toEqual([
      {
        id: 'relationship:0',
        sourceId: 'node:0',
        targetId: 'node:1',
        sourceName: 'Odd entity',
        targetName: 'Odd types',
        descriptions: [],
        keywords: [],
        weight: null,
        sources: [],
      },
      {
        id: 'relationship:1',
        sourceId: 'node:3',
        targetId: 'node:2',
        sourceName: 'Partially valid',
        targetName: 'Mixed keywords',
        descriptions: ['  edge text  '],
        keywords: ['a', 'b'],
        weight: 0,
        sources: [docSource],
      },
    ]);
  });

  it('keeps the first finite numeric weight and ignores non-finite or wrong-typed weights', () => {
    const input = graphInput({
      entities: [
        { entity_name: 'Zero first', weight: null },
        { entity_name: 'Zero first', weight: '0.9' },
        { entity_name: 'Zero first', weight: Number.NaN },
        { entity_name: 'Zero first', weight: 0 },
        { entity_name: 'Zero first', weight: 5 },
        { entity_name: 'Later finite', weight: Number.POSITIVE_INFINITY },
        { entity_name: 'Later finite', weight: Number.NEGATIVE_INFINITY },
        { entity_name: 'Later finite', weight: 2.5 },
        { entity_name: 'Never finite', weight: '3' },
        { entity_name: 'Never finite', weight: Number.NaN },
      ],
      relationships: [
        {
          src_id: 'Zero first',
          tgt_id: 'Later finite',
          weight: Number.POSITIVE_INFINITY,
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(nodeNamed(model, 'Zero first').weight).toBe(0);
    expect(nodeNamed(model, 'Later finite').weight).toBe(2.5);
    expect(nodeNamed(model, 'Never finite').weight).toBeNull();
    expect(model.edges[0]?.weight).toBeNull();
  });

  it('treats missing or non-array top-level graph collections as empty', () => {
    const empty: RetrievalGraphModel = {
      nodes: [],
      edges: [],
      notDrawable: { entities: 0, relationships: 0 },
    };

    expect(buildRetrievalGraph(graphInput())).toEqual(empty);
    expect(
      buildRetrievalGraph(
        graphInput({
          documents: { length: 2 },
          entities: { 0: { entity_name: 'A' } },
          relationships: 'nope',
        }),
      ),
    ).toEqual(empty);
    expect(buildRetrievalGraph(null as unknown as RawRetrievalGraphInput)).toEqual(empty);
    expect(buildRetrievalGraph(42 as unknown as RawRetrievalGraphInput)).toEqual(empty);
  });

  it('parses <SEP>-joined source references in order, trimming parts and deduplicating keys', () => {
    const input = graphInput({
      documents: [
        document('doc_1', 1, { title: 'One' }),
        document('doc_2', 3, { title: 'Two' }),
        document('doc_3', 2, { title: 'Three' }),
      ],
      entities: [
        { entity_name: 'Joined', file_path: ' doc_1@v1 <SEP> doc_2@v3 ' },
        { entity_name: 'Whitespace', file_path: '\tdoc_2@v3\n<SEP>\ndoc_1@v1\t' },
        {
          entity_name: 'Deduplicated',
          file_path: 'doc_1@v1<SEP>doc_1@v1<SEP>doc_2@v3<SEP>doc_1@v1',
        },
        { entity_name: 'Leading zero version', file_path: 'doc_3@v02' },
        {
          entity_name: 'Unknown refs',
          file_path: 'doc_9@v1<SEP>doc_1@v2<SEP>doc_2@v1<SEP>doc_3@v2',
        },
        { entity_name: 'Empty parts', file_path: '<SEP><SEP>  <SEP>' },
      ],
      relationships: [
        {
          src_id: 'Joined',
          tgt_id: 'Whitespace',
          file_path: 'doc_1@v1<SEP>doc_2@v3<SEP>doc_1@v1',
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(sourceKeys(nodeNamed(model, 'Joined').sources)).toEqual(['doc_1@v1', 'doc_2@v3']);
    expect(sourceKeys(nodeNamed(model, 'Whitespace').sources)).toEqual(['doc_2@v3', 'doc_1@v1']);
    expect(sourceKeys(nodeNamed(model, 'Deduplicated').sources)).toEqual(['doc_1@v1', 'doc_2@v3']);
    expect(sourceKeys(nodeNamed(model, 'Leading zero version').sources)).toEqual(['doc_3@v2']);
    expect(sourceKeys(nodeNamed(model, 'Unknown refs').sources)).toEqual(['doc_3@v2']);
    expect(sourceKeys(nodeNamed(model, 'Empty parts').sources)).toEqual([]);
    expect(sourceKeys(edgeAt(model, 'relationship:0').sources)).toEqual(['doc_1@v1', 'doc_2@v3']);
  });

  it('rejects spoofed, malformed and non-string source references without inventing sources', () => {
    const input = graphInput({
      documents: [document('doc_1', 1), document('doc_2', 3)],
      entities: [
        {
          entity_name: 'Spoofed',
          file_path:
            'xdoc_1@v1<SEP>doc_1@v1extra<SEP>doc_1@v1<SEP>DOC_1@v1<SEP>doc_1@V1<SEP>doc_@v1<SEP>doc_1@v<SEP>doc_1@v-1<SEP>doc_1@v1.0<SEP>doc-id@v1<SEP>doc_1@v1 extra<SEP>doc_1@v1\tjunk<SEP>doc_2@v3',
        },
        {
          entity_name: 'HTML file path',
          file_path: '<a href="https://evil.example">doc_1@v1</a>',
        },
        { entity_name: 'URL file path', file_path: 'https://evil.example/doc_1@v1' },
        { entity_name: 'Non-string array', file_path: ['doc_1@v1', 'doc_2@v3'] },
        { entity_name: 'Non-string number', file_path: 42 },
        { entity_name: 'Non-string object', file_path: { toString: () => 'doc_1@v1' } },
      ],
      relationships: [
        {
          src_id: 'Spoofed',
          tgt_id: 'HTML file path',
          file_path: 'xdoc_1@v1<SEP>doc_1@v1extra<SEP>doc_2@v3',
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(sourceKeys(nodeNamed(model, 'Spoofed').sources)).toEqual(['doc_1@v1', 'doc_2@v3']);
    for (const name of [
      'HTML file path',
      'URL file path',
      'Non-string array',
      'Non-string number',
      'Non-string object',
    ]) {
      expect(nodeNamed(model, name).sources).toEqual([]);
    }
    expect(sourceKeys(edgeAt(model, 'relationship:0').sources)).toEqual(['doc_2@v3']);
  });

  it('resolves a duplicated document key to the first matching document record', () => {
    const input = graphInput({
      documents: [
        document('doc_1', 1, {
          title: 'First title',
          publisher: 'First publisher',
          url: 'https://first.example/report',
        }),
        document('doc_1', 1, {
          title: 'Second title',
          publisher: 'Second publisher',
          url: 'https://second.example/report',
        }),
        document('doc_1', 2, {
          title: 'Version two',
          publisher: 'Second version publisher',
          url: 'https://v2.example/report',
        }),
        {
          document: {
            id: 'doc_2',
            version: 1,
            title: 42,
            publisher: ['not', 'a', 'string'],
            url: 'javascript:alert(1)',
          },
        },
        document('doc_2', 1, {
          title: 'Later valid title',
          publisher: 'Later valid publisher',
          url: 'https://later.example/report',
        }),
      ],
      entities: [{ entity_name: 'Entity', file_path: 'doc_1@v1<SEP>doc_1@v2<SEP>doc_2@v1' }],
    });

    const model = buildRetrievalGraph(input);

    expect(nodeNamed(model, 'Entity').sources).toEqual([
      {
        key: 'doc_1@v1',
        documentId: 'doc_1',
        version: 1,
        title: 'First title',
        publisher: 'First publisher',
        url: 'https://first.example/report',
      },
      {
        key: 'doc_1@v2',
        documentId: 'doc_1',
        version: 2,
        title: 'Version two',
        publisher: 'Second version publisher',
        url: 'https://v2.example/report',
      },
      {
        key: 'doc_2@v1',
        documentId: 'doc_2',
        version: 1,
        // The first matching record wins even when its labels are wrong-typed.
        title: null,
        publisher: null,
        url: null,
      },
    ]);
  });

  it('ignores malformed document entries while resolving valid ones', () => {
    const input = graphInput({
      documents: [
        null,
        {},
        { document: null },
        { document: 'doc_1@v1' },
        { document: { id: 5, version: 1, title: 'Numeric id' } },
        { document: { id: 'doc_1', version: '1', title: 'String version' } },
        {
          document: {
            id: 'doc_1',
            version: 1,
            title: 'Valid document',
            publisher: 'Valid publisher',
            url: 'https://example.org/valid',
          },
        },
      ],
      entities: [{ entity_name: 'Entity', file_path: 'doc_1@v1' }],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(nodeNamed(model, 'Entity').sources).toEqual([
      {
        key: 'doc_1@v1',
        documentId: 'doc_1',
        version: 1,
        title: 'Valid document',
        publisher: 'Valid publisher',
        url: 'https://example.org/valid',
      },
    ]);
  });

  it('resolves no sources when documents are absent or not an array', () => {
    const missingDocuments = buildRetrievalGraph(
      graphInput({
        entities: [{ entity_name: 'Entity', file_path: 'doc_1@v1' }],
        relationships: [{ src_id: 'Entity', tgt_id: 'Other', file_path: 'doc_1@v1' }],
      }),
    );
    const wrongTypedDocuments = buildRetrievalGraph(
      graphInput({
        documents: { doc_1: { id: 'doc_1', version: 1 } },
        entities: [{ entity_name: 'Entity', file_path: 'doc_1@v1' }],
      }),
    );

    expect(missingDocuments.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(nodeNamed(missingDocuments, 'Entity').sources).toEqual([]);
    expect(nodeNamed(missingDocuments, 'Other').sources).toEqual([]);
    expect(edgeAt(missingDocuments, 'relationship:0').sources).toEqual([]);
    expect(nodeNamed(wrongTypedDocuments, 'Entity').sources).toEqual([]);
  });

  it('keeps only non-empty string titles and publishers and preserves them verbatim', () => {
    const input = graphInput({
      documents: [
        {
          document: {
            id: 'doc_1',
            version: 1,
            title: '  Spaced title  ',
            publisher: '  Spaced publisher  ',
          },
        },
        { document: { id: 'doc_2', version: 1, title: '', publisher: '   ' } },
        { document: { id: 'doc_3', version: 1, title: 42, publisher: { name: 'Not a string' } } },
        { document: { id: 'doc_4', version: 1, title: null, publisher: undefined } },
      ],
      entities: ['doc_1', 'doc_2', 'doc_3', 'doc_4'].map((id) => ({
        entity_name: `Entity ${id}`,
        file_path: `${id}@v1`,
      })),
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(onlySource(model, 'Entity doc_1')).toMatchObject({
      title: '  Spaced title  ',
      publisher: '  Spaced publisher  ',
      url: null,
    });
    expect(onlySource(model, 'Entity doc_2')).toMatchObject({ title: null, publisher: null });
    expect(onlySource(model, 'Entity doc_3')).toMatchObject({ title: null, publisher: null });
    expect(onlySource(model, 'Entity doc_4')).toMatchObject({ title: null, publisher: null });
  });

  it('maps document URLs through the http(s) safety guard', () => {
    const urlCases: Array<[string, unknown, string | null]> = [
      ['doc_0', 'https://example.org/safe', 'https://example.org/safe'],
      ['doc_1', 'http://example.org/plain', 'http://example.org/plain'],
      ['doc_2', '  https://example.org/padded  ', 'https://example.org/padded'],
      ['doc_3', '\t https://example.org/tabbed \n', 'https://example.org/tabbed'],
      ['doc_4', 'javascript:alert(1)', null],
      ['doc_5', 'data:text/html,<script>alert(1)</script>', null],
      ['doc_6', 'file:///etc/passwd', null],
      ['doc_7', '//evil.example/path', null],
      ['doc_8', 'https://example.org/\r\nSet-Cookie: x', null],
      ['doc_9', 'https://example.org/\u0000null', null],
      ['doc_10', 'https://example.org/\u007fdel', null],
      ['doc_11', 'https://example.org/tab\tinside', null],
      ['doc_12', 'ftp://example.org/file', null],
      ['doc_13', '', null],
      ['doc_14', '   ', null],
      ['doc_15', 42, null],
      ['doc_16', ['https://example.org/list'], null],
    ];
    const input = graphInput({
      documents: urlCases.map(([id, url]) => ({
        document: { id, version: 1, title: `Title ${id}`, publisher: 'Publisher', url },
      })),
      entities: urlCases.map(([id]) => ({ entity_name: `Entity ${id}`, file_path: `${id}@v1` })),
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    for (const [id, , expected] of urlCases) {
      expect(onlySource(model, `Entity ${id}`).url, `URL case ${id}`).toBe(expected);
    }
  });

  it('preserves long multi-script Unicode text without truncation', () => {
    const longName = `Ünïcødé 漢字 привет مرحبا ${'🧪'.repeat(2000)} e\u0301`;
    const longDescription = `<script>not code</script> ${'δ'.repeat(12000)} 終`;
    const longKeyword = `ключевое-слово-${'東'.repeat(3000)}`;
    const longTitle = `Titel ${'ü'.repeat(5000)}`;
    const longPublisher = `Verlag ${'ß'.repeat(3000)}`;
    const input = graphInput({
      documents: [
        {
          document: {
            id: 'doc_1',
            version: 1,
            title: longTitle,
            publisher: longPublisher,
            url: 'https://example.org/unicode',
          },
        },
      ],
      entities: [
        {
          entity_name: longName,
          entity_type: longKeyword,
          description: longDescription,
          keywords: `${longKeyword}, second`,
          weight: 1,
          file_path: 'doc_1@v1',
        },
      ],
      relationships: [
        {
          src_id: longName,
          tgt_id: longName,
          description: longDescription,
          keywords: [longKeyword, 'second'],
          weight: 1,
          file_path: 'doc_1@v1',
        },
      ],
    });

    const model = buildRetrievalGraph(input);
    const node = nodeNamed(model, longName);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(node.name).toBe(longName);
    expect(node.name.length).toBe(longName.length);
    expect(node.entityTypes).toEqual([longKeyword]);
    expect(node.descriptions).toEqual([longDescription]);
    expect(node.descriptions[0]?.length).toBe(longDescription.length);
    expect(node.keywords).toEqual([longKeyword, 'second']);
    expect(onlySource(model, longName)).toMatchObject({
      title: longTitle,
      publisher: longPublisher,
      url: 'https://example.org/unicode',
    });
    const edge = edgeAt(model, 'relationship:0');
    expect(edge.sourceName).toBe(longName);
    expect(edge.targetName).toBe(longName);
    expect(edge.descriptions).toEqual([longDescription]);
    expect(edge.keywords).toEqual([longKeyword, 'second']);
  });

  it('keeps HTML and injection-like strings as literal text and never links file_path', () => {
    const htmlName = '<script>alert("entity")</script>';
    const otherName = '<img src=x onerror="alert(2)">';
    const htmlDescription = '<b>bold</b> &amp; <img src=x onerror=alert(1)>';
    const htmlTitle = '<a href="javascript:alert(3)">title</a>';
    const htmlPublisher = '"><script>alert(4)</script>';
    const input = graphInput({
      documents: [
        {
          document: {
            id: 'doc_1',
            version: 1,
            title: htmlTitle,
            publisher: htmlPublisher,
            url: 'javascript:alert(1)',
          },
        },
        {
          document: {
            id: 'doc_2',
            version: 2,
            title: htmlTitle,
            publisher: htmlPublisher,
            url: 'https://example.org/safe',
          },
        },
      ],
      entities: [
        {
          entity_name: htmlName,
          entity_type: '<i>type</i>',
          description: htmlDescription,
          keywords: `${htmlName}, <b>keyword</b>`,
          weight: 1,
          file_path: 'doc_1@v1<SEP>doc_2@v2',
        },
        {
          entity_name: otherName,
          description: htmlDescription,
          keywords: ['<img src=x>', 'normal'],
          file_path: 'https://evil.example/should-not-link',
        },
      ],
      relationships: [
        {
          src_id: htmlName,
          tgt_id: otherName,
          description: htmlDescription,
          keywords: `${otherName}, <svg onload=alert(1)>`,
          weight: 1,
          file_path: 'data:text/html,<script>alert(1)</script>',
        },
      ],
    });

    const model = buildRetrievalGraph(input);

    expect(model.notDrawable).toEqual({ entities: 0, relationships: 0 });
    expect(model.nodes.map((node) => node.name)).toEqual([htmlName, otherName]);
    const first = nodeNamed(model, htmlName);
    expect(first.entityTypes).toEqual(['<i>type</i>']);
    expect(first.descriptions).toEqual([htmlDescription]);
    expect(first.keywords).toEqual([htmlName, '<b>keyword</b>']);
    expect(first.sources).toEqual([
      {
        key: 'doc_1@v1',
        documentId: 'doc_1',
        version: 1,
        title: htmlTitle,
        publisher: htmlPublisher,
        url: null,
      },
      {
        key: 'doc_2@v2',
        documentId: 'doc_2',
        version: 2,
        title: htmlTitle,
        publisher: htmlPublisher,
        url: 'https://example.org/safe',
      },
    ]);
    const second = nodeNamed(model, otherName);
    expect(second.descriptions).toEqual([htmlDescription]);
    expect(second.keywords).toEqual(['<img src=x>', 'normal']);
    expect(second.sources).toEqual([]);
    const edge = edgeAt(model, 'relationship:0');
    expect(edge.sourceName).toBe(htmlName);
    expect(edge.targetName).toBe(otherName);
    expect(edge.descriptions).toEqual([htmlDescription]);
    expect(edge.keywords).toEqual([otherName, '<svg onload=alert(1)>']);
    expect(edge.sources).toEqual([]);
  });

  it('does not mutate a deeply frozen input', () => {
    const input = richGraph();
    const before = JSON.stringify(input);
    deepFreeze(input);

    const model = buildRetrievalGraph(input);

    expect(JSON.stringify(input)).toBe(before);
    expect(model.nodes.map((node) => node.name)).toEqual([
      'Rent',
      'Household',
      'Missing endpoint',
    ]);
    expect(model.notDrawable).toEqual({ entities: 1, relationships: 1 });
    expect(model.edges).toHaveLength(3);
  });

  it('performs no network, timer or DOM access while adapting', () => {
    const fetchSpy = vi.fn(() => {
      throw new Error('the adapter must not perform network requests');
    });
    const timerSpy = vi.fn(() => {
      throw new Error('the adapter must not schedule timers');
    });
    const consoleSpies = [
      vi.spyOn(console, 'log'),
      vi.spyOn(console, 'info'),
      vi.spyOn(console, 'warn'),
      vi.spyOn(console, 'error'),
      vi.spyOn(console, 'debug'),
    ].map((spy) => spy.mockImplementation(() => {}));
    vi.stubGlobal('fetch', fetchSpy);
    vi.stubGlobal('setTimeout', timerSpy);
    vi.stubGlobal('setInterval', timerSpy);
    vi.stubGlobal('queueMicrotask', timerSpy);

    try {
      const model = buildRetrievalGraph(richGraph());

      expect(model.nodes.map((node) => node.name)).toEqual([
        'Rent',
        'Household',
        'Missing endpoint',
      ]);
      expect(fetchSpy).not.toHaveBeenCalled();
      expect(timerSpy).not.toHaveBeenCalled();
      for (const spy of consoleSpies) expect(spy).not.toHaveBeenCalled();
      const host = globalThis as unknown as { document?: unknown; window?: unknown };
      expect(host.document).toBeUndefined();
      expect(host.window).toBeUndefined();
    } finally {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });

  it('returns identical ordering and synthetic ids on repeated calls', () => {
    const input = richGraph();

    const first = buildRetrievalGraph(input);
    const second = buildRetrievalGraph(input);
    const third = buildRetrievalGraph(
      JSON.parse(JSON.stringify(input)) as RawRetrievalGraphInput,
    );

    expect(second).toEqual(first);
    expect(third).toEqual(first);
    expect(first.nodes.map((node) => node.id)).toEqual(['node:0', 'node:1', 'node:2']);
    expect(first.nodes.map((node) => node.name)).toEqual([
      'Rent',
      'Household',
      'Missing endpoint',
    ]);
    expect(first.edges.map((edge) => edge.id)).toEqual([
      'relationship:0',
      'relationship:1',
      'relationship:2',
    ]);
    expect(first.notDrawable).toEqual({ entities: 1, relationships: 1 });
  });
});
