/**
 * Pure adapter from the raw-retrieval wire response to the retrieval graph render model.
 *
 * PLAN_RETRIEVAL_GRAPH.md decisions 4-5 and step 1: the graph is another rendering of the
 * already filtered `RawRetrievalResponse`, so this module only reads plain data. It never
 * touches the DOM, the network, timers or the input object, and it never treats record text
 * as markup or a URL. Source references are resolved only against documents present in the
 * same response; `file_path` is a lookup key, never a link.
 */
import type { components } from './openapi';
import { safeHttpUrl } from './urls';

export type RawRetrievalGraphInput = Pick<
  components['schemas']['RawRetrievalResponse'],
  'documents' | 'entities' | 'relationships'
>;

export interface SourceDocumentRef {
  key: string;
  documentId: string;
  version: number;
  title: string | null;
  publisher: string | null;
  url: string | null;
}

export interface GraphNode {
  id: string;
  name: string;
  endpointOnly: boolean;
  entityTypes: string[];
  descriptions: string[];
  keywords: string[];
  weight: number | null;
  sources: SourceDocumentRef[];
}

export interface GraphEdge {
  id: string;
  sourceId: string;
  targetId: string;
  sourceName: string;
  targetName: string;
  descriptions: string[];
  keywords: string[];
  weight: number | null;
  sources: SourceDocumentRef[];
}

export interface RetrievalGraphModel {
  nodes: GraphNode[];
  edges: GraphEdge[];
  notDrawable: { entities: number; relationships: number };
}

type UnknownRecord = Record<string, unknown>;

interface ResolvedDocument {
  key: string;
  documentId: string;
  version: number;
  title: string | null;
  publisher: string | null;
  url: string | null;
}

interface MutableNode {
  id: string;
  name: string;
  endpointOnly: boolean;
  entityTypes: string[];
  entityTypeSet: Set<string>;
  descriptions: string[];
  descriptionSet: Set<string>;
  keywords: string[];
  keywordSet: Set<string>;
  weight: number | null;
  sources: SourceDocumentRef[];
  sourceKeySet: Set<string>;
}

/** Same pattern as `backend/app/services/source_refs.py`; fullmatch rejects spoofing. */
const SOURCE_REFERENCE = /^(doc_[A-Za-z0-9]+)@v(\d+)$/;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isUsableName(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

/**
 * Optional plain text (title, publisher, entity type, description): preserve a non-blank
 * string verbatim, and treat blank or wrong-typed values as absent.
 */
function optionalText(value: unknown): string | null {
  return typeof value === 'string' && value.trim().length > 0 ? value : null;
}

function optionalUrl(value: unknown): string | null {
  return typeof value === 'string' ? safeHttpUrl(value) : null;
}

function finiteWeight(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/**
 * Parse LightRAG keywords given either as a comma-separated string or as an array. Only
 * string tokens are kept, trimmed and deduplicated in first-seen order; wrong-typed values
 * and blank tokens are ignored rather than treated as malformed records.
 */
function parseKeywords(value: unknown): string[] {
  let parts: unknown[];
  if (typeof value === 'string') {
    parts = value.split(',');
  } else if (Array.isArray(value)) {
    parts = value;
  } else {
    return [];
  }
  const keywords: string[] = [];
  const seen = new Set<string>();
  for (const part of parts) {
    if (typeof part !== 'string') continue;
    const keyword = part.trim();
    if (!keyword || seen.has(keyword)) continue;
    seen.add(keyword);
    keywords.push(keyword);
  }
  return keywords;
}

function appendUnique(target: string[], seen: Set<string>, values: readonly string[]): void {
  for (const value of values) {
    if (seen.has(value)) continue;
    seen.add(value);
    target.push(value);
  }
}

function appendSources(
  target: SourceDocumentRef[],
  seen: Set<string>,
  values: readonly SourceDocumentRef[],
): void {
  for (const value of values) {
    if (seen.has(value.key)) continue;
    seen.add(value.key);
    target.push(value);
  }
}

function buildDocumentIndex(value: unknown): Map<string, ResolvedDocument> {
  const index = new Map<string, ResolvedDocument>();
  if (!Array.isArray(value)) return index;
  for (const entry of value) {
    if (!isRecord(entry)) continue;
    const summary = entry.document;
    if (!isRecord(summary)) continue;
    const { id, version } = summary;
    if (
      typeof id !== 'string' ||
      typeof version !== 'number' ||
      !Number.isFinite(version) ||
      !Number.isInteger(version)
    ) {
      continue;
    }
    const key = `${id}@v${version}`;
    // First matching document wins when the response repeats an id/version key.
    if (index.has(key)) continue;
    index.set(key, {
      key,
      documentId: id,
      version,
      title: optionalText(summary.title),
      publisher: optionalText(summary.publisher),
      url: optionalUrl(summary.url),
    });
  }
  return index;
}

function parseSourceReference(part: string): { id: string; version: number } | null {
  const match = SOURCE_REFERENCE.exec(part.trim());
  if (match === null) return null;
  const [, id, digits] = match;
  if (id === undefined || digits === undefined) return null;
  const version = Number.parseInt(digits, 10);
  if (!Number.isFinite(version)) return null;
  return { id, version };
}

function resolveSources(
  filePath: unknown,
  documents: Map<string, ResolvedDocument>,
): SourceDocumentRef[] {
  if (typeof filePath !== 'string') return [];
  const sources: SourceDocumentRef[] = [];
  const seen = new Set<string>();
  for (const part of filePath.split('<SEP>')) {
    const reference = parseSourceReference(part);
    if (reference === null) continue;
    const key = `${reference.id}@v${reference.version}`;
    if (seen.has(key)) continue;
    const document = documents.get(key);
    if (document === undefined) continue;
    seen.add(key);
    sources.push({
      key: document.key,
      documentId: document.documentId,
      version: document.version,
      title: document.title,
      publisher: document.publisher,
      url: document.url,
    });
  }
  return sources;
}

function createNode(id: string, name: string, endpointOnly: boolean): MutableNode {
  return {
    id,
    name,
    endpointOnly,
    entityTypes: [],
    entityTypeSet: new Set<string>(),
    descriptions: [],
    descriptionSet: new Set<string>(),
    keywords: [],
    keywordSet: new Set<string>(),
    weight: null,
    sources: [],
    sourceKeySet: new Set<string>(),
  };
}

function mergeEntityRecord(
  node: MutableNode,
  record: UnknownRecord,
  documents: Map<string, ResolvedDocument>,
): void {
  const entityType = optionalText(record.entity_type);
  if (entityType !== null) appendUnique(node.entityTypes, node.entityTypeSet, [entityType]);

  const description = optionalText(record.description);
  if (description !== null) {
    appendUnique(node.descriptions, node.descriptionSet, [description]);
  }

  appendUnique(node.keywords, node.keywordSet, parseKeywords(record.keywords));

  // Keep the first finite weight; an absent or wrong-typed earlier record does not block it.
  if (node.weight === null) node.weight = finiteWeight(record.weight);

  appendSources(node.sources, node.sourceKeySet, resolveSources(record.file_path, documents));
}

function resolveEndpointNode(
  name: string,
  nodesByName: Map<string, MutableNode>,
  nodes: MutableNode[],
): MutableNode {
  const existing = nodesByName.get(name);
  if (existing !== undefined) return existing;
  const node = createNode(`node:${nodes.length}`, name, true);
  nodesByName.set(name, node);
  nodes.push(node);
  return node;
}

export function buildRetrievalGraph(input: RawRetrievalGraphInput): RetrievalGraphModel {
  // Defend against a missing or wrong-typed top-level container as well as its collections.
  const source: UnknownRecord = isRecord(input) ? input : {};
  const documents = buildDocumentIndex(source.documents);
  const entities = Array.isArray(source.entities) ? source.entities : [];
  const relationships = Array.isArray(source.relationships) ? source.relationships : [];

  const nodesByName = new Map<string, MutableNode>();
  const nodes: MutableNode[] = [];
  let notDrawableEntities = 0;

  // Entities come first, in first-appearance order; exact original names are identities.
  for (const record of entities) {
    if (!isRecord(record)) {
      notDrawableEntities += 1;
      continue;
    }
    const name = record.entity_name;
    if (!isUsableName(name)) {
      notDrawableEntities += 1;
      continue;
    }
    let node = nodesByName.get(name);
    if (node === undefined) {
      node = createNode(`node:${nodes.length}`, name, false);
      nodesByName.set(name, node);
      nodes.push(node);
    }
    mergeEntityRecord(node, record, documents);
  }

  const edges: GraphEdge[] = [];
  let notDrawableRelationships = 0;

  // Relationships keep their input order; each valid record yields one distinct edge.
  for (let index = 0; index < relationships.length; index += 1) {
    const record = relationships[index];
    if (!isRecord(record)) {
      notDrawableRelationships += 1;
      continue;
    }
    const sourceName = record.src_id;
    const targetName = record.tgt_id;
    if (!isUsableName(sourceName) || !isUsableName(targetName)) {
      notDrawableRelationships += 1;
      continue;
    }

    // Endpoint-only nodes are created on first encounter, source before target.
    const sourceNode = resolveEndpointNode(sourceName, nodesByName, nodes);
    const targetNode = resolveEndpointNode(targetName, nodesByName, nodes);
    const description = optionalText(record.description);

    edges.push({
      id: `relationship:${index}`,
      sourceId: sourceNode.id,
      targetId: targetNode.id,
      sourceName,
      targetName,
      descriptions: description === null ? [] : [description],
      keywords: parseKeywords(record.keywords),
      weight: finiteWeight(record.weight),
      sources: resolveSources(record.file_path, documents),
    });
  }

  return {
    nodes: nodes.map((node) => ({
      id: node.id,
      name: node.name,
      endpointOnly: node.endpointOnly,
      entityTypes: node.entityTypes,
      descriptions: node.descriptions,
      keywords: node.keywords,
      weight: node.weight,
      sources: node.sources,
    })),
    edges,
    notDrawable: { entities: notDrawableEntities, relationships: notDrawableRelationships },
  };
}
