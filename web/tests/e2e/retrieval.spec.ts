import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { mkdir, stat } from 'node:fs/promises';

// Browser evidence for the retrieval knowledge graph (docs/PLAN_RETRIEVAL_GRAPH.md §4-5,
// steps 1-3). Every test mocks the session and /v1/retrieval, so no live model, backend or
// LightRAG call is involved. The list view is the keyboard-operable equivalent of the
// canvas; the detail panel is shared by both views.

const SESSION = {
  user: {
    id: 'usr_researcher',
    email: 'researcher@test.invalid',
    display_name: 'Researcher',
    permissions: ['search:use'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,
  totp_enabled: false,
};

type Json = Record<string, any>;

const CUT = {
  floor: 0.4,
  margin: 0.15,
  top_score: 0.91,
  cut_chunks: 3,
  cut_entities: 4,
  cut_relationships: 5,
};

const DOC_1 = {
  document: {
    id: 'doc_1',
    version: 1,
    title: 'Housing report',
    publisher: 'Test Institute',
    publication_date: '2026-01-02',
    source_quality: 'B',
    language: 'en',
    url: 'https://example.com/report',
    license: 'CC BY 4.0',
    redistribution: 'full_text',
  },
  chunks: [
    {
      chunk_id: 'chunk-1',
      reference_id: '1',
      content: 'Rent prices rose faster than incomes.',
      file_path: 'doc_1@v1',
      score: 0.91,
      order: 0,
    },
  ],
};

const DOC_2 = {
  document: {
    id: 'doc_2',
    version: 2,
    title: 'Rent bulletin',
    publisher: 'City statistics',
    publication_date: '2026-02-01',
    source_quality: 'A',
    language: 'en',
    url: 'https://example.org/rent',
    license: 'CC BY 4.0',
    redistribution: 'full_text',
  },
  chunks: [
    {
      chunk_id: 'chunk-2',
      reference_id: '2',
      content: 'Rents rose sharply in Berlin.',
      file_path: 'doc_2@v2',
      score: 0.86,
      order: 0,
    },
  ],
};

// A representative LightRAG v1.5.8 /query/data graph: typed entities, two connected pairs,
// a disconnected entity, descriptions, keywords (string and array), weights and <SEP>s.
const BASE_ENTITIES: Json[] = [
  {
    entity_name: 'Rent',
    entity_type: 'CONCEPT',
    description: 'Monthly payment for housing.',
    keywords: 'rent, tenancy',
    weight: 2.5,
    file_path: 'doc_1@v1',
  },
  {
    entity_name: 'Housing costs',
    entity_type: 'CONCEPT',
    description: 'Total cost of housing and utilities.',
    keywords: ['housing', 'cost of living'],
    weight: 1.5,
    file_path: 'doc_1@v1<SEP>doc_2@v2',
  },
  {
    entity_name: 'Inflation',
    entity_type: 'CONCEPT',
    description: 'General rise in prices.',
    keywords: 'prices, inflation',
    file_path: 'doc_2@v2',
  },
  {
    entity_name: 'Households',
    entity_type: 'CONCEPT',
    description: 'People sharing a home.',
    file_path: 'doc_1@v1',
  },
  {
    entity_name: 'Wage growth',
    entity_type: 'CONCEPT',
    description: 'Change in pay.',
    file_path: 'doc_2@v2',
  },
  { entity_name: 'Berlin', entity_type: 'PLACE', description: 'Capital city.', file_path: 'doc_2@v2' },
];

const BASE_RELATIONSHIPS: Json[] = [
  {
    src_id: 'Rent',
    tgt_id: 'Housing costs',
    description: 'Rent is part of housing costs.',
    keywords: 'component, cost',
    weight: 2,
    file_path: 'doc_1@v1',
  },
  {
    src_id: 'Housing costs',
    tgt_id: 'Inflation',
    description: 'Housing costs rose with inflation.',
    keywords: 'prices',
    weight: 1.2,
    file_path: 'doc_1@v1<SEP>doc_2@v2',
  },
  {
    src_id: 'Wage growth',
    tgt_id: 'Rent',
    description: 'Wages did not keep pace with rent.',
    keywords: 'affordability',
    weight: 1.5,
    file_path: 'doc_2@v2',
  },
  {
    src_id: 'Households',
    tgt_id: 'Housing costs',
    description: 'Households bear housing costs.',
    keywords: 'households',
    weight: 1,
    file_path: 'doc_1@v1',
  },
];

function baseResponse(query: string, overrides: Json = {}): Json {
  return {
    query,
    mode: 'hybrid',
    top_k: 12,
    chunk_top_k: 7,
    documents: [DOC_1, DOC_2],
    entities: BASE_ENTITIES,
    relationships: BASE_RELATIONSHIPS,
    relevance: CUT,
    returned_chunks: 2,
    dropped_chunks: 2,
    returned_entities: BASE_ENTITIES.length,
    dropped_entities: 1,
    returned_relationships: BASE_RELATIONSHIPS.length,
    dropped_relationships: 0,
    took_ms: 12,
    ...overrides,
  };
}

interface Hygiene {
  requests: string[];
  v1: string[];
  errors: string[];
  failed: string[];
}

function watch(page: Page): Hygiene {
  const state: Hygiene = { requests: [], v1: [], errors: [], failed: [] };
  page.on('request', (request) => {
    const url = request.url();
    state.requests.push(url);
    try {
      const parsed = new URL(url);
      if (parsed.pathname.startsWith('/v1/')) {
        state.v1.push(request.method() + ' ' + parsed.pathname);
      }
    } catch {
      // data: or about: URLs are not requests with a natural origin.
    }
  });
  page.on('console', (message) => {
    if (message.type() === 'error') state.errors.push('console: ' + message.text());
  });
  page.on('pageerror', (error) => state.errors.push('pageerror: ' + error.message));
  page.on('requestfailed', (request) => state.failed.push(request.url()));
  return state;
}

function expectClean(page: Page, state: Hygiene, posts = 1): void {
  const origin = new URL(page.url()).origin;
  expect(state.errors, 'browser console or page errors').toEqual([]);
  expect(state.failed, 'failed local resources').toEqual([]);
  const external = state.requests.filter(
    (url) => !url.startsWith(origin) && !url.startsWith('data:'),
  );
  expect(external, 'external requests').toEqual([]);
  expect(state.v1, 'API requests').toEqual(
    Array.from({ length: posts }, () => 'POST /v1/retrieval'),
  );
  const lightrag = state.requests.filter((url) => {
    if (url.includes('9621')) return true;
    try {
      const path = new URL(url).pathname;
      return path === '/query' || path.startsWith('/query/');
    } catch {
      return false;
    }
  });
  expect(lightrag, 'LightRAG requests').toEqual([]);
}

async function mockApi(
  page: Page,
  respond: (body: Json) => Json,
): Promise<Json[]> {
  const bodies: Json[] = [];
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(SESSION),
    }),
  );
  await page.route('**/v1/retrieval', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}');
    bodies.push(body);
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(respond(body)),
    });
  });
  return bodies;
}

async function submit(page: Page, query: string, includeGraph = true): Promise<void> {
  await page.getByLabel('Query').fill(query);
  const checkbox = page.getByLabel('Include entities and relationships');
  if (includeGraph) await checkbox.check();
  else await checkbox.uncheck();
  await page.getByRole('button', { name: 'Retrieve' }).click();
}

async function waitGraph(page: Page): Promise<void> {
  await expect(page.locator('.graph-panel')).toBeVisible();
  await expect(page.locator('.graph-stage')).toHaveAttribute('data-ready', 'true');
  await expect(page.locator('.graph-canvas canvas').first()).toBeVisible();
}

async function showList(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'List', exact: true }).click();
  await expect(page.locator('.graph-stage')).toHaveAttribute('data-view', 'list');
}

async function showGraph(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Graph', exact: true }).click();
  await expect(page.locator('.graph-stage')).toHaveAttribute('data-view', 'graph');
}

function rows(page: Page) {
  return page.locator('.graph-row');
}

function entitySection(page: Page) {
  return page.locator('section[aria-labelledby="retrieval-graph-entities"]');
}

function relationshipSection(page: Page) {
  return page.locator('section[aria-labelledby="retrieval-graph-relationships"]');
}

function detail(page: Page) {
  return page.locator('.graph-detail');
}

async function readZoom(page: Page): Promise<number> {
  const text = (await page.locator('[data-testid="zoom-readout"]').textContent()) ?? '';
  const match = /Zoom (\d+)%/.exec(text);
  return match ? Number(match[1]) : -1;
}

test('raw retrieval draws the returned graph with sources, controls and unchanged passage data', async ({
  page,
}) => {
  const bodies = await mockApi(page, (body) => baseResponse(body.query));
  const hygiene = watch(page);
  await page.goto('/retrieval');

  await expect(page.getByRole('heading', { name: 'Raw retrieval' })).toBeVisible();
  await expect(page.getByRole('note')).toContainText('not a fact check');
  await expect(page.locator('header').getByRole('link', { name: 'Raw retrieval' })).toBeVisible();

  const controls = [
    page.getByLabel('Retrieval mode'),
    page.getByLabel('Graph candidates'),
    page.getByLabel('Passages'),
    page.getByRole('button', { name: 'Retrieve' }),
  ];
  const heights = await Promise.all(
    controls.map(async (control) => (await control.boundingBox())?.height ?? 0),
  );
  expect(heights[0]).toBeGreaterThan(0);
  for (const height of heights) expect(height).toBeCloseTo(heights[0]!, 1);

  await expect(page.getByLabel('Graph candidates')).toHaveValue('10');
  await expect(page.getByLabel('Passages')).toHaveValue('20');

  await page.getByLabel('Query').fill('housing costs');
  await page.getByLabel('Retrieval mode').selectOption('hybrid');
  await page.getByLabel('Graph candidates').fill('12');
  await page.getByLabel('Passages').fill('7');
  await page.getByRole('button', { name: 'Retrieve' }).click();

  // Unchanged request body and passage/relevance/filtered presentation.
  await expect(page.getByRole('heading', { name: 'Housing report' })).toBeVisible();
  await expect(page.locator('.chunk p').first()).toContainText('Rent prices rose faster than incomes.');
  await expect(page.getByText(/Documents: 2 · Passages: 2 · 12 ms/)).toBeVisible();
  await expect(page.getByText(/Filtered out: passages 2/)).toBeVisible();
  await expect(
    page.getByText(
      /Relevance cut \(same as a check\): floor 0\.40, within 0\.15 of the best match 0\.910\. Below the cut: passages 3 · entities 4 · relationships 5/,
    ),
  ).toBeVisible();
  await expect(page.getByText(/Source quality B/)).toBeVisible();
  expect(bodies).toEqual([
    {
      query: 'housing costs',
      mode: 'hybrid',
      top_k: 12,
      chunk_top_k: 7,
      include_graph: true,
    },
  ]);

  // Graph panel: heading/subtitle/counts/canvas and the deterministic controls.
  const panel = page.locator('.graph-panel');
  await expect(panel.getByRole('heading', { name: 'Retrieved graph' })).toBeVisible();
  await expect(panel).toContainText(
    'Entities and relationships from the returned records. They are not verified facts, and a connection is not a verdict or a cause.',
  );
  await expect(page.locator('.graph-counts')).toHaveText('Entities: 6 · Relationships: 4');
  await waitGraph(page);
  const canvasBox = await page.locator('.graph-canvas canvas').first().boundingBox();
  expect(canvasBox?.width ?? 0).toBeGreaterThan(100);
  expect(canvasBox?.height ?? 0).toBeGreaterThan(100);
  await expect(page.locator('.graph-canvas')).toHaveAttribute(
    'aria-label',
    'Graph of 6 entities and 4 relationships',
  );

  // Every control is at least 44 x 44 px (design requirements §9).
  for (const name of ['Graph', 'List', 'Zoom in', 'Zoom out', 'Fit', 'Reset layout']) {
    const box = await page.getByRole('button', { name, exact: true }).boundingBox();
    expect(box?.width ?? 0, name + ' width').toBeGreaterThanOrEqual(44);
    expect(box?.height ?? 0, name + ' height').toBeGreaterThanOrEqual(44);
  }

  const initialZoom = await readZoom(page);
  expect(initialZoom).toBeGreaterThan(0);
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect.poll(() => readZoom(page)).toBeGreaterThan(initialZoom);
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await expect.poll(() => readZoom(page)).toBe(initialZoom);
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await page.getByRole('button', { name: 'Fit' }).click();
  await expect.poll(() => readZoom(page)).toBe(initialZoom);
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await page.getByRole('button', { name: 'Reset layout' }).click();
  await expect.poll(() => readZoom(page)).toBe(initialZoom);

  // List view: same records, selectable, with sources in the shared detail panel.
  await showList(page);
  await expect(page.locator('.graph-group h3')).toHaveText(['Entities (6)', 'Relationships (4)']);
  await expect(rows(page)).toHaveCount(10);
  await expect(entitySection(page)).toContainText('Berlin');
  await expect(entitySection(page)).toContainText('Monthly payment for housing.');
  const rowBox = await rows(page).first().boundingBox();
  expect(rowBox?.width ?? 0).toBeGreaterThanOrEqual(44);
  expect(rowBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  await entitySection(page).getByRole('button', { name: /^Rent Type/ }).click();
  const clearBox = await detail(page)
    .getByRole('button', { name: 'Clear selection' })
    .boundingBox();
  expect(clearBox?.width ?? 0).toBeGreaterThanOrEqual(44);
  expect(clearBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await expect(detail(page)).toContainText('Entity');
  await expect(detail(page).locator('.detail-title')).toHaveText('Rent');
  await expect(detail(page)).toContainText('Type');
  await expect(detail(page)).toContainText('CONCEPT');
  await expect(detail(page)).toContainText('Monthly payment for housing.');
  await expect(detail(page)).toContainText('rent, tenancy');
  await expect(detail(page)).toContainText('2.5');
  const rentLink = detail(page).getByRole('link', { name: 'Housing report' });
  await expect(rentLink).toHaveAttribute('href', 'https://example.com/report');
  await expect(rentLink).toHaveAttribute('target', '_blank');
  await expect(rentLink).toHaveAttribute('rel', 'noreferrer');
  await expect(detail(page)).toContainText('Test Institute');

  await relationshipSection(page)
    .getByRole('button', { name: /Housing costs ↔ Inflation/ })
    .click();
  await expect(detail(page)).toContainText('Relationship');
  await expect(detail(page).locator('.detail-title')).toHaveText('Housing costs ↔ Inflation');
  await expect(detail(page)).toContainText('Housing costs rose with inflation.');
  await expect(detail(page)).toContainText('prices');
  await expect(detail(page)).toContainText('1.2');
  // <SEP>-joined sources resolve to both documents in the response.
  await expect(detail(page).getByRole('link', { name: 'Housing report' })).toHaveAttribute(
    'href',
    'https://example.com/report',
  );
  await expect(detail(page).getByRole('link', { name: 'Rent bulletin' })).toHaveAttribute(
    'href',
    'https://example.org/rent',
  );
  await expect(detail(page)).toContainText('City statistics');

  await detail(page).getByRole('button', { name: 'Clear selection' }).click();
  await expect(detail(page)).toContainText(
    'Select an entity or relationship in the graph or the list to see its details and sources.',
  );

  // The graph-specific JSON disclosure is gone; Response JSON remains complete.
  await expect(page.locator('details.graph')).toHaveCount(0);
  await page.locator('details.json summary').click();
  await expect(page.locator('details.json pre')).toContainText('"entity_name": "Rent"');
  await expect(page.locator('details.json pre')).toContainText('"src_id": "Rent"');

  expectClean(page, hygiene, 1);
});

test('empty graph states are distinct and open no renderer', async ({ page }) => {
  await mockApi(page, (body) => {
    if (!body.include_graph) {
      return baseResponse(body.query, {
        entities: [],
        relationships: [],
        relevance: { ...CUT, cut_entities: 0, cut_relationships: 0 },
        returned_entities: 0,
        dropped_entities: 0,
        returned_relationships: 0,
        dropped_relationships: 0,
      });
    }
    return baseResponse(body.query, {
      entities: [],
      relationships: [],
      returned_entities: 0,
      dropped_entities: 0,
      returned_relationships: 0,
      dropped_relationships: 0,
    });
  });
  const hygiene = watch(page);
  await page.goto('/retrieval');

  await submit(page, 'off', false);
  await expect(
    page.getByText(
      'Entity and relationship data was not included in this query. Turn on "Include entities and relationships" and retrieve again.',
    ),
  ).toBeVisible();
  await expect(page.locator('.graph-panel')).toHaveCount(0);
  await expect(page.locator('.graph-canvas')).toHaveCount(0);
  await expect(page.locator('.graph-row')).toHaveCount(0);
  // Passages are still returned and shown when the graph was not requested.
  await expect(page.getByRole('heading', { name: 'Housing report' })).toBeVisible();

  await submit(page, 'empty', true);
  await expect(
    page.getByText('No entity or relationship survived the relevance and live-document filters for this query.'),
  ).toBeVisible();
  await expect(page.locator('.graph-panel')).toHaveCount(0);
  await expect(page.locator('.graph-canvas')).toHaveCount(0);
  await expect(page.locator('.graph-row')).toHaveCount(0);
  await expect(page.getByText('Entity and relationship data was not included in this query.')).toHaveCount(0);

  expectClean(page, hygiene, 2);
});

test('disconnected nodes, self-loops, cycles and parallel relationships stay distinct', async ({
  page,
}) => {
  const entities: Json[] = [
    { entity_name: 'Alpha', entity_type: 'CONCEPT', description: 'First node.', file_path: 'doc_1@v1' },
    { entity_name: 'Beta', entity_type: 'CONCEPT', description: 'Second node.', file_path: 'doc_1@v1' },
    { entity_name: 'Alone', entity_type: 'PLACE', description: 'Unconnected node.', file_path: 'doc_1@v1' },
  ];
  const relationships: Json[] = [
    { src_id: 'Alpha', tgt_id: 'Beta', description: 'First parallel relation.', file_path: 'doc_1@v1' },
    { src_id: 'Alpha', tgt_id: 'Beta', description: 'Second parallel relation.', file_path: 'doc_1@v1' },
    { src_id: 'Beta', tgt_id: 'Alpha', description: 'Cycle back.', file_path: 'doc_1@v1' },
    { src_id: 'Alpha', tgt_id: 'Alpha', description: 'Self loop.', file_path: 'doc_1@v1' },
  ];
  await mockApi(page, (body) =>
    baseResponse(body.query, {
      entities,
      relationships,
      returned_entities: entities.length,
      dropped_entities: 0,
      returned_relationships: relationships.length,
      dropped_relationships: 0,
    }),
  );
  const hygiene = watch(page);
  await page.goto('/retrieval');
  await submit(page, 'shapes');
  await waitGraph(page);

  await expect(page.locator('.graph-counts')).toHaveText('Entities: 3 · Relationships: 4');
  await expect(page.locator('.graph-canvas')).toHaveAttribute(
    'aria-label',
    'Graph of 3 entities and 4 relationships',
  );
  await showList(page);
  await expect(page.locator('.graph-group h3')).toHaveText(['Entities (3)', 'Relationships (4)']);
  await expect(rows(page)).toHaveCount(7);
  await expect(entitySection(page).getByRole('button', { name: /^Alone/ })).toBeVisible();
  await expect(relationshipSection(page).getByRole('button', { name: /^Alpha ↔ Alpha Self loop/ })).toBeVisible();
  await expect(relationshipSection(page).getByRole('button', { name: /^Beta ↔ Alpha Cycle back/ })).toBeVisible();

  // Two parallel relationships are two separate rows with their own details.
  const parallelFirst = relationshipSection(page).getByRole('button', {
    name: /^Alpha ↔ Beta First parallel relation/,
  });
  const parallelSecond = relationshipSection(page).getByRole('button', {
    name: /^Alpha ↔ Beta Second parallel relation/,
  });
  await expect(parallelFirst).toHaveCount(1);
  await expect(parallelSecond).toHaveCount(1);
  await parallelFirst.click();
  await expect(detail(page).locator('.detail-title')).toHaveText('Alpha ↔ Beta');
  await expect(detail(page)).toContainText('First parallel relation.');
  await parallelSecond.click();
  await expect(detail(page)).toContainText('Second parallel relation.');
  await expect(detail(page)).not.toContainText('First parallel relation.');

  expectClean(page, hygiene, 1);
});

test('relationship-only endpoints are marked and invent no metadata', async ({ page }) => {
  const entities: Json[] = [
    { entity_name: 'Known', entity_type: 'CONCEPT', description: 'Known entity.', file_path: 'doc_1@v1' },
  ];
  const relationships: Json[] = [
    { src_id: 'Known', tgt_id: 'Ghost', description: 'Links to ghost.', file_path: 'doc_1@v1' },
  ];
  await mockApi(page, (body) =>
    baseResponse(body.query, {
      entities,
      relationships,
      returned_entities: 1,
      dropped_entities: 0,
      returned_relationships: 1,
      dropped_relationships: 0,
    }),
  );
  const hygiene = watch(page);
  await page.goto('/retrieval');
  await submit(page, 'endpoint');
  await waitGraph(page);

  await expect(page.locator('.graph-counts')).toHaveText(
    'Entities: 1 · Relationships: 1 · Endpoint-only nodes: 1',
  );
  // The endpoint-only node is counted separately and never presented as an entity.
  await expect(page.locator('.graph-canvas')).toHaveAttribute(
    'aria-label',
    'Graph of 1 entities, 1 endpoint-only nodes and 1 relationships',
  );
  await showList(page);
  await expect(page.locator('.graph-group h3')).toHaveText([
    'Entities (1)',
    'Endpoint-only nodes (1)',
    'Relationships (1)',
  ]);
  await expect(rows(page)).toHaveCount(3);

  await page
    .locator('section[aria-labelledby="retrieval-graph-endpoint-only"]')
    .getByRole('button', { name: 'Ghost Endpoint only' })
    .click();
  await expect(detail(page)).toContainText('Endpoint only');
  await expect(detail(page)).not.toContainText('Entity');
  await expect(detail(page)).toContainText(
    'Only referenced as an endpoint of a returned relationship. No entity record was returned for this name.',
  );
  // No invented type, description, keywords, weight or source sections.
  await expect(detail(page).locator('dt')).toHaveCount(0);
  await expect(detail(page).getByRole('link')).toHaveCount(0);

  // The relationship itself still carries the real endpoints and source.
  await relationshipSection(page).getByRole('button', { name: /^Known ↔ Ghost/ }).click();
  await expect(detail(page).locator('.detail-title')).toHaveText('Known ↔ Ghost');
  await expect(detail(page)).toContainText('Endpoints');
  await expect(detail(page)).toContainText('Links to ghost.');
  await expect(detail(page).getByRole('link', { name: 'Housing report' })).toHaveAttribute(
    'href',
    'https://example.com/report',
  );

  expectClean(page, hygiene, 1);
});

test('malformed records are counted as not drawable and stay in Response JSON', async ({ page }) => {
  await mockApi(page, (body) => {
    if (body.query === 'bad') {
      return baseResponse(body.query, {
        entities: [{ entity_type: 'Thing', description: 'Missing name record.' }],
        relationships: [{ src_id: 'Orphan', description: 'Missing target record.' }],
        returned_entities: 1,
        dropped_entities: 0,
        returned_relationships: 1,
        dropped_relationships: 0,
      });
    }
    return baseResponse(body.query, {
      entities: [
        { description: 'Missing name.' },
        { entity_name: '  ' },
        { entity_name: 'Kind', entity_type: 'CONCEPT', description: 'Valid entity.', file_path: 'doc_1@v1' },
      ],
      relationships: [
        { src_id: 'Orphan', description: 'Missing target.' },
        { src_id: 'Kind', tgt_id: '' },
        { src_id: 'Kind', tgt_id: 'Other', description: 'Valid relation.', file_path: 'doc_1@v1' },
      ],
      returned_entities: 3,
      dropped_entities: 0,
      returned_relationships: 3,
      dropped_relationships: 0,
    });
  });
  const hygiene = watch(page);
  await page.goto('/retrieval');

  await submit(page, 'mixed');
  await waitGraph(page);
  await expect(page.locator('.graph-counts')).toHaveText(
    'Entities: 1 · Relationships: 1 · Endpoint-only nodes: 1',
  );
  await expect(page.getByRole('note').filter({ hasText: 'Not drawable' })).toHaveText(
    'Not drawable — entity records: 2, relationship records: 2 (a usable name or endpoint is missing). They remain in Response JSON.',
  );
  await showList(page);
  await expect(rows(page)).toHaveCount(3);
  await expect(entitySection(page)).toContainText('Kind');
  await expect(relationshipSection(page)).toContainText('Valid relation.');
  await page.locator('details.json summary').click();
  const mixedJson = (await page.locator('details.json pre').textContent()) ?? '';
  expect(mixedJson).toContain('Missing name.');
  expect(mixedJson).toContain('Missing target.');

  // A response whose records are all malformed opens the panel with the note but no
  // renderer at all; every raw record is still visible in Response JSON.
  await submit(page, 'bad');
  await expect(page.locator('.graph-panel')).toBeVisible();
  await expect(page.locator('.graph-counts')).toHaveText('Entities: 0 · Relationships: 0');
  await expect(page.getByRole('note').filter({ hasText: 'Not drawable' })).toHaveText(
    'Not drawable — entity records: 1, relationship records: 1 (a usable name or endpoint is missing). They remain in Response JSON.',
  );
  await expect(
    page.getByText('None of the returned graph records could be drawn. They remain in Response JSON.'),
  ).toBeVisible();
  await expect(page.locator('.graph-stage')).toHaveCount(0);
  await expect(page.locator('.graph-toolbar')).toHaveCount(0);
  await expect(page.locator('.graph-canvas')).toHaveCount(0);
  await expect(page.locator('.graph-row')).toHaveCount(0);
  await page.locator('details.json summary').click();
  const badJson = (await page.locator('details.json pre').textContent()) ?? '';
  expect(badJson).toContain('Missing name record.');
  expect(badJson).toContain('Missing target record.');

  expectClean(page, hygiene, 2);
});

test('a new submission replaces the previous graph, list and selection', async ({ page }) => {
  await mockApi(page, (body) => {
    const name = body.query === 'first' ? 'Alpha' : 'Beta';
    return baseResponse(body.query, {
      entities: [
        { entity_name: name, entity_type: 'CONCEPT', description: name + ' graph.', file_path: 'doc_1@v1' },
      ],
      relationships: [],
      returned_entities: 1,
      dropped_entities: 0,
      returned_relationships: 0,
      dropped_relationships: 0,
    });
  });
  const hygiene = watch(page);
  await page.goto('/retrieval');

  await submit(page, 'first');
  await waitGraph(page);
  await showList(page);
  await expect(rows(page)).toHaveCount(1);
  await expect(rows(page).first()).toContainText('Alpha');
  await rows(page).first().click();
  await expect(detail(page).locator('.detail-title')).toHaveText('Alpha');

  await submit(page, 'second');
  await waitGraph(page);
  await expect(page.locator('.graph-panel')).toHaveCount(1);
  await expect(page.locator('.graph-panel')).not.toContainText('Alpha');
  await showList(page);
  await expect(rows(page)).toHaveCount(1);
  await expect(rows(page).first()).toContainText('Beta');
  await expect(detail(page)).toContainText(
    'Select an entity or relationship in the graph or the list to see its details and sources.',
  );
  await showGraph(page);
  await expect(page.locator('.graph-canvas canvas').first()).toBeVisible();

  expectClean(page, hygiene, 2);
});

test('graph/list controls, selection, details and clearing are keyboard operable', async ({ page }) => {
  await mockApi(page, (body) => baseResponse(body.query));
  const hygiene = watch(page);
  await page.goto('/retrieval');
  await submit(page, 'keyboard');
  await waitGraph(page);

  // Switch to List with Enter, then Tab into the first row (its next DOM stop after the
  // view toggle) and show that focus is visible.
  await page.getByRole('button', { name: 'List', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.graph-stage')).toHaveAttribute('data-view', 'list');
  await page.keyboard.press('Tab');
  const firstRow = rows(page).first();
  await expect(firstRow).toBeFocused();
  const outline = await firstRow.evaluate((element) => {
    const style = getComputedStyle(element);
    return { style: style.outlineStyle, width: parseFloat(style.outlineWidth) };
  });
  expect(outline.style).not.toBe('none');
  expect(outline.width).toBeGreaterThan(0);

  await page.keyboard.press('Enter');
  await expect(firstRow).toHaveAttribute('aria-pressed', 'true');
  await expect(detail(page).locator('.detail-title')).toHaveText('Rent');
  await expect(detail(page)).toContainText('Monthly payment for housing.');

  // Tab through the remaining records to Clear selection and clear with Enter.
  let reachedClear = false;
  for (let step = 0; step < 15; step += 1) {
    const text = await page.evaluate(
      () => (document.activeElement as HTMLElement | null)?.textContent?.replace(/\s+/g, ' ').trim() ?? '',
    );
    if (text === 'Clear selection') {
      reachedClear = true;
      break;
    }
    await page.keyboard.press('Tab');
  }
  expect(reachedClear, 'Clear selection reached by keyboard').toBe(true);
  await page.keyboard.press('Enter');
  await expect(detail(page)).toContainText('Select an entity or relationship');
  await expect(firstRow).toHaveAttribute('aria-pressed', 'false');

  // Back to Graph with Enter; every graph control is reachable with Tab and activated
  // with Enter.
  await page.getByRole('button', { name: 'Graph', exact: true }).focus();
  await page.keyboard.press('Enter');
  await waitGraph(page);
  // The shown canvas is fitted by setView + ResizeObserver; wait for the readout to settle.
  await page.waitForTimeout(300);
  const startZoom = await readZoom(page);
  await page.keyboard.press('Tab'); // List
  await page.keyboard.press('Tab'); // Zoom in
  await expect(page.getByRole('button', { name: 'Zoom in' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect.poll(() => readZoom(page)).toBeGreaterThan(startZoom);
  await page.keyboard.press('Tab'); // Zoom out
  await expect(page.getByRole('button', { name: 'Zoom out' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect.poll(() => readZoom(page)).toBe(startZoom);
  await page.keyboard.press('Tab'); // Fit
  await expect(page.getByRole('button', { name: 'Fit' })).toBeFocused();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab'); // Reset layout
  await expect(page.getByRole('button', { name: 'Reset layout' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect.poll(() => readZoom(page)).toBe(startZoom);

  expectClean(page, hygiene, 1);
});

test('reduced motion is honoured and the graph controls still work', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await mockApi(page, (body) => baseResponse(body.query));
  const hygiene = watch(page);
  await page.goto('/retrieval');
  await submit(page, 'motion');
  await waitGraph(page);

  await expect(page.locator('.graph-stage')).toHaveAttribute('data-motion', 'reduced');
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
  const durations = await page.getByRole('button', { name: 'Zoom in' }).evaluate((element) =>
    getComputedStyle(element).transitionDuration,
  );
  for (const value of durations.split(',')) {
    expect(parseFloat(value)).toBeLessThanOrEqual(0.01);
  }
  const initial = await readZoom(page);
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect.poll(() => readZoom(page)).toBeGreaterThan(initial);
  await page.getByRole('button', { name: 'Reset layout' }).click();
  await expect.poll(() => readZoom(page)).toBe(initial);
  await expect.poll(async () => page.evaluate(() => document.getAnimations().length)).toBe(0);

  expectClean(page, hygiene, 1);
});

test('graph, list and selected-detail states pass axe at phone and desktop widths', async ({ page }) => {
  await mockApi(page, (body) => baseResponse(body.query));
  await page.goto('/retrieval');
  await submit(page, 'a11y');
  await waitGraph(page);

  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    const scan = async (): Promise<void> => {
      const axe = await new AxeBuilder({ page }).analyze();
      const serious = axe.violations.filter(
        (violation) => violation.impact === 'serious' || violation.impact === 'critical',
      );
      expect(
        serious,
        'axe at ' + width + 'px: ' + JSON.stringify(serious.map((violation) => violation.id)),
      ).toEqual([]);
    };
    await showGraph(page);
    await page.waitForTimeout(150);
    await scan();
    await showList(page);
    await scan();
    await entitySection(page).getByRole('button', { name: /^Rent Type/ }).click();
    await scan();
    await relationshipSection(page).getByRole('button', { name: /^Rent ↔ Housing costs/ }).click();
    await scan();
  }
});

test('the graph panel has no horizontal overflow at seven widths and writes captures', async ({ page }) => {
  test.setTimeout(180_000);
  await mockApi(page, (body) => {
    if (!body.include_graph) {
      return baseResponse(body.query, {
        entities: [],
        relationships: [],
        relevance: { ...CUT, cut_entities: 0, cut_relationships: 0 },
        returned_entities: 0,
        dropped_entities: 0,
        returned_relationships: 0,
        dropped_relationships: 0,
      });
    }
    if (body.query === 'empty') {
      return baseResponse(body.query, {
        entities: [],
        relationships: [],
        returned_entities: 0,
        dropped_entities: 0,
        returned_relationships: 0,
        dropped_relationships: 0,
      });
    }
    return baseResponse(body.query);
  });
  const hygiene = watch(page);
  const shots = '../docs/screenshots/retrieval-graph';
  const assets = '../handbook/content/assets';
  await mkdir(shots, { recursive: true });
  await mkdir(assets, { recursive: true });
  await page.goto('/retrieval');
  await submit(page, 'housing costs');
  await waitGraph(page);
  await page.addStyleTag({
    content: '.site-header{position:static!important}.skip-link{display:none!important}',
  });

  // Select a relationship so the detail panel and its two sources are part of the
  // seven-width captures; the selection survives the view switch.
  await showList(page);
  await relationshipSection(page)
    .getByRole('button', { name: /^Housing costs ↔ Inflation/ })
    .click();
  await showGraph(page);
  await page.waitForTimeout(150);

  for (const width of [375, 768, 1024, 1440, 2560, 3840, 11600]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.mouse.move(1, 1);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(220);
    await page.evaluate(async () => {
      await document.fonts.ready;
    });
    const geometry = await page.evaluate(() => {
      const panel = document.querySelector('.graph-panel')?.getBoundingClientRect();
      const column = document.querySelector('.content-column')?.getBoundingClientRect();
      const canvas = document.querySelector('.graph-canvas')?.getBoundingClientRect();
      const detail = document.querySelector('.graph-detail')?.getBoundingClientRect();
      return {
        viewport: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        panel: panel ? { left: panel.left, right: panel.right, width: panel.width } : null,
        column: column ? { left: column.left, right: column.right, width: column.width } : null,
        canvas: canvas ? { width: canvas.width, height: canvas.height } : null,
        detail: detail ? { left: detail.left, right: detail.right, width: detail.width } : null,
      };
    });
    expect(geometry.scrollWidth, 'horizontal overflow at ' + width + 'px').toBeLessThanOrEqual(width + 1);
    expect(geometry.panel, 'panel at ' + width).not.toBeNull();
    expect(geometry.canvas, 'canvas at ' + width).not.toBeNull();
    expect(geometry.detail, 'detail at ' + width).not.toBeNull();
    expect(geometry.panel!.left).toBeGreaterThanOrEqual(-1);
    expect(geometry.panel!.right).toBeLessThanOrEqual(width + 1);
    if (geometry.column) {
      expect(geometry.column.width).toBeLessThanOrEqual(1153);
      expect(Math.abs(geometry.column.left - (width - geometry.column.width) / 2)).toBeLessThan(2);
      expect(geometry.panel!.left).toBeGreaterThanOrEqual(geometry.column.left - 1);
      expect(geometry.panel!.right).toBeLessThanOrEqual(geometry.column.right + 1);
      expect(geometry.detail!.left).toBeGreaterThanOrEqual(geometry.column.left - 1);
      expect(geometry.detail!.right).toBeLessThanOrEqual(geometry.column.right + 1);
    }
    expect(geometry.canvas!.height).toBeLessThanOrEqual(500);
    await page.screenshot({
      path: shots + '/retrieval-' + width + '.png',
      fullPage: true,
      animations: 'disabled',
    });
  }

  // State captures for the report and the three handbook assets.
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(200);
  await showList(page);
  await relationshipSection(page)
    .getByRole('button', { name: /^Rent ↔ Housing costs/ })
    .click();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(150);
  await page.screenshot({ path: shots + '/retrieval-list-1440.png', fullPage: true, animations: 'disabled' });
  await page.locator('.graph-panel').screenshot({
    path: assets + '/raw-retrieval-list.png',
    animations: 'disabled',
  });

  await entitySection(page).getByRole('button', { name: /^Rent Type/ }).click();
  await showGraph(page);
  await page.waitForTimeout(200);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: shots + '/retrieval-detail-1440.png', fullPage: true, animations: 'disabled' });
  await page.locator('.graph-panel').screenshot({
    path: assets + '/raw-retrieval-graph.png',
    animations: 'disabled',
  });

  await page.setViewportSize({ width: 375, height: 900 });
  await page.waitForTimeout(250);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: assets + '/raw-retrieval-phone.png', fullPage: true, animations: 'disabled' });

  // Empty-state captures.
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/retrieval');
  await submit(page, 'off', false);
  await expect(page.locator('.graph-empty')).toContainText(
    'Entity and relationship data was not included in this query.',
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(150);
  await page.screenshot({ path: shots + '/retrieval-empty-off-1440.png', fullPage: true, animations: 'disabled' });
  await submit(page, 'empty', true);
  await expect(page.locator('.graph-empty')).toContainText(
    'No entity or relationship survived the relevance and live-document filters for this query.',
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(150);
  await page.screenshot({ path: shots + '/retrieval-empty-1440.png', fullPage: true, animations: 'disabled' });

  for (const file of [
    shots + '/retrieval-375.png',
    shots + '/retrieval-11600.png',
    shots + '/retrieval-list-1440.png',
    shots + '/retrieval-empty-1440.png',
    assets + '/raw-retrieval-graph.png',
    assets + '/raw-retrieval-list.png',
    assets + '/raw-retrieval-phone.png',
  ]) {
    expect((await stat(file)).size, file).toBeGreaterThan(20_000);
  }

  // The page was loaded a second time for the empty captures; two page loads and three
  // submits in total.
  expectClean(page, hygiene, 3);
});

test('long Unicode and injection-like text stay plain text and source URLs stay safe', async ({
  page,
}) => {
  const LONG_NAME = 'Ünïcødé ' + '长'.repeat(60) + ' ' + 'a'.repeat(120);
  const INJECTION_NAME = '<img src=x onerror=window.__injected=1> Entity';
  const INJECTION_DESCRIPTION = '<script>window.__injected=2</script> ' + 'd'.repeat(300);
  const LONG_DESCRIPTION = 'Beschreibung ' + 'ü'.repeat(260);
  const RELATION_DESCRIPTION = 'Relation <img src=y onerror=window.__injected=6> ' + 'r'.repeat(220);
  const SAFE_URL = 'https://example.com/' + 'p'.repeat(180);
  const docOne = {
    document: {
      id: 'doc_1',
      version: 1,
      title: '<b>Long report</b> <img src=x onerror=window.__injected=3>',
      publisher: 'Institute <i>p</i>',
      publication_date: '2026-01-02',
      source_quality: 'B',
      language: 'en',
      url: SAFE_URL,
      license: 'CC BY 4.0',
      redistribution: 'full_text',
    },
    chunks: [
      {
        chunk_id: 'chunk-1',
        reference_id: '1',
        content: 'Passage content.',
        file_path: 'doc_1@v1',
        score: 0.91,
        order: 0,
      },
    ],
  };
  const docTwo = {
    document: {
      id: 'doc_2',
      version: 2,
      title: 'Unsafe URL source',
      publisher: 'Unsafe publisher',
      publication_date: '2026-02-01',
      source_quality: 'A',
      language: 'en',
      url: 'javascript:window.__injected=5',
      license: 'CC BY 4.0',
      redistribution: 'full_text',
    },
    chunks: [],
  };
  const entities: Json[] = [
    {
      entity_name: INJECTION_NAME,
      entity_type: 'Type <b>bold</b>',
      description: INJECTION_DESCRIPTION,
      keywords: '<svg onload=window.__injected=4>, literal keyword',
      weight: 9.5,
      file_path: 'doc_1@v1<SEP>doc_2@v2',
    },
    {
      entity_name: LONG_NAME,
      entity_type: 'CONCEPT',
      description: LONG_DESCRIPTION,
      keywords: 'long',
      weight: 3.5,
      file_path: 'doc_1@v1',
    },
  ];
  const relationships: Json[] = [
    {
      src_id: INJECTION_NAME,
      tgt_id: LONG_NAME,
      description: RELATION_DESCRIPTION,
      keywords: 'rel',
      weight: 8.5,
      file_path: 'doc_1@v1<SEP>doc_2@v2',
    },
  ];
  await mockApi(page, (body) =>
    baseResponse(body.query, {
      documents: [docOne, docTwo],
      entities,
      relationships,
      returned_entities: 2,
      dropped_entities: 0,
      returned_relationships: 1,
      dropped_relationships: 0,
    }),
  );
  const hygiene = watch(page);
  let dialogs = 0;
  page.on('dialog', async (dialog) => {
    dialogs += 1;
    await dialog.dismiss();
  });
  await page.goto('/retrieval');
  await submit(page, 'adversarial');
  await waitGraph(page);
  await showList(page);

  await expect(rows(page)).toHaveCount(3);
  await expect(entitySection(page).locator('.graph-row-title')).toHaveText([
    INJECTION_NAME,
    LONG_NAME,
  ]);
  await expect(rows(page).locator('.graph-row-text')).toHaveText([
    INJECTION_DESCRIPTION,
    LONG_DESCRIPTION,
    RELATION_DESCRIPTION,
  ]);

  // Selecting the injected entity shows every value literally in the detail panel.
  await rows(page).first().click();
  const detailText = detail(page);
  await expect(detailText.locator('.detail-title')).toHaveText(INJECTION_NAME);
  const values = await detailText.locator('.detail-row dd').allTextContents();
  expect(values).toContain('Type <b>bold</b>');
  expect(values).toContain(INJECTION_DESCRIPTION);
  expect(values).toContain('<svg onload=window.__injected=4>, literal keyword');
  expect(values).toContain('9.5');
  // Only the safe http(s) URL becomes a link; the javascript: URL stays plain text.
  const links = detailText.locator('.source-list a');
  await expect(links).toHaveCount(1);
  await expect(links.first()).toHaveAttribute('href', SAFE_URL);
  await expect(links.first()).toHaveAttribute('target', '_blank');
  await expect(links.first()).toHaveAttribute('rel', 'noreferrer');
  await expect(detailText.locator('.source-list')).toContainText('Unsafe URL source');
  await expect(detailText.locator('.source-list')).toContainText('Unsafe publisher');
  await expect(
    page.locator('a[href^="javascript:"], a[href^="data:"], a[href^="file:"]'),
  ).toHaveCount(0);

  // No markup was executed or injected into the panel.
  await expect(
    page.locator('.graph-panel img, .graph-panel script, .graph-panel b, .graph-panel i, .graph-panel svg, .graph-panel dialog, .graph-panel [onerror], .graph-panel [onload]'),
  ).toHaveCount(0);
  await expect(page.locator('dialog[open]')).toHaveCount(0);
  expect(await page.evaluate(() => (window as any).__injected)).toBeUndefined();
  expect(dialogs).toBe(0);

  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.waitForTimeout(200);
    const geometry = await page.evaluate(() => {
      const panel = document.querySelector('.graph-panel')!.getBoundingClientRect();
      const elements = Array.from(
        document.querySelectorAll('.graph-panel .graph-row, .graph-panel .detail-row, .graph-panel .source-list li'),
      );
      const outside = elements.filter((element) => {
        const box = element.getBoundingClientRect();
        return box.left < panel.left - 1.5 || box.right > panel.right + 1.5;
      }).length;
      const clipped = elements.filter((element) => element.scrollWidth > element.clientWidth + 1).length;
      const shortRows = Array.from(document.querySelectorAll('.graph-panel .graph-row')).filter(
        (element) => element.getBoundingClientRect().height < 44 - 0.5,
      ).length;
      return {
        scrollWidth: document.documentElement.scrollWidth,
        viewport: window.innerWidth,
        outside,
        clipped,
        shortRows,
      };
    });
    expect(geometry.scrollWidth, 'overflow at ' + width).toBeLessThanOrEqual(width + 1);
    expect(geometry.outside, 'elements outside the panel at ' + width).toBe(0);
    expect(geometry.clipped, 'clipped text at ' + width).toBe(0);
    expect(geometry.shortRows, 'rows under 44px at ' + width).toBe(0);
  }

  expectClean(page, hygiene, 1);
});

test('a maximum API-sized graph renders in a bounded panel without overflow', async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  const entities: Json[] = [];
  const relationships: Json[] = [];
  for (let index = 0; index < 100; index += 1) {
    entities.push({
      entity_name: 'Entity ' + index,
      entity_type: index % 2 === 0 ? 'CONCEPT' : 'PLACE',
      description: 'Description for entity ' + index + ' ' + 'x'.repeat(40),
      keywords: 'topic' + index,
      file_path: 'doc_1@v1',
    });
    relationships.push({
      src_id: 'Entity ' + index,
      tgt_id: 'Entity ' + ((index + 1) % 100),
      description: 'Relation ' + index + ' connects two entities ' + 'y'.repeat(40),
      keywords: 'link' + index,
      weight: 1 + (index % 5),
      file_path: 'doc_1@v1',
    });
  }
  await mockApi(page, (body) =>
    baseResponse(body.query, {
      entities,
      relationships,
      returned_entities: 100,
      dropped_entities: 0,
      returned_relationships: 100,
      dropped_relationships: 0,
    }),
  );
  const hygiene = watch(page);
  await page.goto('/retrieval');
  const started = Date.now();
  await submit(page, 'maximum graph');
  await waitGraph(page);
  expect(Date.now() - started, 'layout and render time').toBeLessThan(30_000);

  await expect(page.locator('.graph-counts')).toHaveText('Entities: 100 · Relationships: 100');
  await expect(page.locator('.graph-canvas')).toHaveAttribute(
    'aria-label',
    'Graph of 100 entities and 100 relationships',
  );
  await showList(page);
  await expect(page.locator('.graph-group h3')).toHaveText(['Entities (100)', 'Relationships (100)']);
  await expect(rows(page)).toHaveCount(200);
  await expect(rows(page).first()).toContainText('Entity 0');

  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.waitForTimeout(250);
    await expect(page.locator('.graph-panel')).toBeVisible();
    const geometry = await page.evaluate(() => {
      const panel = document.querySelector('.graph-panel')!;
      const list = panel.querySelector('.graph-list') as HTMLElement | null;
      const panelBox = panel.getBoundingClientRect();
      return {
        scrollWidth: document.documentElement.scrollWidth,
        panelClipped: panel.scrollWidth > panel.clientWidth + 1,
        panelLeft: panelBox.left,
        panelRight: panelBox.right,
        viewport: window.innerWidth,
        listHeight: list ? list.getBoundingClientRect().height : 0,
      };
    });
    expect(geometry.scrollWidth, 'overflow at ' + width).toBeLessThanOrEqual(width + 1);
    expect(geometry.panelClipped, 'panel clipped at ' + width).toBe(false);
    expect(geometry.panelLeft).toBeGreaterThanOrEqual(-1);
    expect(geometry.panelRight).toBeLessThanOrEqual(width + 1);
    expect(geometry.listHeight).toBeLessThanOrEqual(500);
  }

  expectClean(page, hygiene, 1);
});
