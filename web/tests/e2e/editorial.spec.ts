import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { capture } from './helpers';
import { totp } from './totp';

// The editorial queue is exercised with contract-shaped fixtures so the test needs no
// TOTP credential; the live approval run is a separate, explicit check.
const SESSION = {
  user: {
    id: 'usr_editor',
    email: 'editor@test.invalid',
    display_name: 'Editor',
    permissions: ['documents:review', 'documents:submit', 'chat:use'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};

function document(overrides: Record<string, unknown>) {
  return {
    id: 'doc_1',
    version: 1,
    content_hash: 'hash',
    title: 'Housing costs and inflation',
    publisher: 'Test Institute',
    authors: [],
    publication_date: '2026-01-02',
    url: 'https://example.com/report',
    doi: null,
    dataset_id: null,
    source_quality: 'B',
    source_quality_basis: { grade: 'B' },
    domain_tags: ['housing'],
    language: 'en',
    license: 'CC BY 4.0',
    redistribution: 'metadata_only',
    curator_organization: 'Test Institute',
    origin_instance_id: 'ins_1',
    origin_document_id: 'doc_1',
    provenance_chain: [],
    content_type: 'text/markdown',
    size_bytes: 1200,
    state: 'warning',
    warnings: [{ code: 'single_source', message: 'Only one source supports this figure.' }],
    duplicate_of: null,
    submitted_by: 'usr_editor',
    approval: null,
    figures: [],
    approval_preselected: false,
    created_at: '2026-11-17T10:00:00Z',
    updated_at: '2026-11-17T10:00:00Z',
    deleted: false,
    ...overrides,
  };
}

interface BulkActionLike {
  id: string;
  action: Record<string, unknown>;
  status: string;
  mode: string;
  matched: number;
  eligible: number;
  changed: number;
  skipped: number;
  failed: number;
  skipped_reasons: Record<string, number>;
  filters: Record<string, unknown> | null;
  error: { code: string; message: string } | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

interface BulkPreviewBody {
  selector: { document_ids?: string[]; filters?: Record<string, unknown> };
  action: Record<string, unknown>;
}

function bulkAction(overrides: Partial<BulkActionLike> = {}): BulkActionLike {
  const now = '2026-12-15T10:00:00Z';
  return {
    id: 'bka_1',
    action: { kind: 'delete' },
    status: 'queued',
    mode: 'background',
    matched: 10,
    eligible: 10,
    changed: 0,
    skipped: 0,
    failed: 0,
    skipped_reasons: {},
    filters: null,
    error: null,
    expires_at: null,
    created_at: now,
    updated_at: now,
    started_at: now,
    finished_at: null,
    ...overrides,
  };
}

const FIGURE = {
  id: 'fig_1',
  page: 3,
  number: '1',
  caption: 'Rent index 2015–2025',
  description: 'A line chart of rent prices.',
  editor_checked: false,
};

const WARNING_DOC = document({
  id: 'doc_1',
  title: 'Housing costs and inflation',
  figures: [FIGURE],
});

const PRESELECTED_DOC = document({
  id: 'doc_2',
  title: 'Vacancy rates in Berlin',
  publisher: 'Test Office',
  state: 'ready',
  source_quality: 'C',
  warnings: [],
  approval_preselected: true,
  submitted_by: 'usr_other',
});

const INDEXING_DOC = document({
  id: 'doc_3',
  title: 'Indexing report',
  publisher: 'Test Office',
  state: 'indexing',
  source_quality: 'B',
  warnings: [],
});

const STALLED_DOC = document({
  id: 'doc_4',
  title: 'Stalled report',
  publisher: 'Test Office',
  state: 'indexing',
  source_quality: 'B',
  warnings: [],
});

const DUPLICATE_DOC = document({
  id: 'doc_6',
  title: 'Housing costs and inflation (copy)',
  state: 'duplicate',
  warnings: [
    { code: 'duplicate_suspected', message: 'A near-duplicate of doc_9 exists.' },
  ],
  duplicate_of: 'doc_9',
});

const DUPLICATE_TARGET = document({
  id: 'doc_9',
  title: 'Housing costs and inflation',
  state: 'approved',
  source_quality: 'A',
  warnings: [],
  duplicate_of: null,
});

const DIRECT_DOC = document({
  id: 'doc_7',
  title: 'Directly approved report',
  state: 'approved',
  source_quality: 'A',
  warnings: [],
  approval_preselected: false,
  approval: {
    approved_at: '2026-12-12T09:00:00Z',
    approved_by: 'usr_editor',
    note: 'Direct indexing: licence confirmed by the submitter.',
    method: 'direct',
    peer_instance_id: null,
  },
});

const UPLOADED_DOC = document({
  id: 'doc_10',
  title: 'API upload with quality override',
  state: 'ready',
  source_quality: 'A',
  source_quality_basis: { source: 'document_override', entry: 'submission' },
  redistribution: 'full_text',
  warnings: [],
  approval_preselected: true,
});

/** Routes for the duplicate pair; the returned list records DELETE calls. */
async function mockDuplicateApi(page: Page): Promise<string[]> {
  const deleted: string[] = [];
  for (const id of ['doc_6', 'doc_9']) {
    await page.route(new RegExp(`/v1/documents/${id}/content$`), (route) =>
      route.fulfill({
        status: 200,
        contentType: 'text/markdown',
        body: '# Housing report\n\nRent prices rose faster than incomes.',
      }),
    );
    await page.route(new RegExp(`/v1/documents/${id}$`), async (route) => {
      if (route.request().method() === 'DELETE') {
        deleted.push(route.request().url());
        await route.fulfill({ status: 204, body: '' });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(id === 'doc_9' ? DUPLICATE_TARGET : DUPLICATE_DOC),
      });
    });
  }
  return deleted;
}

const INDEXING_STATUS = {
  active: [
    {
      document_id: 'doc_3',
      title: 'Indexing report',
      state: 'indexing',
      job_id: 'job_3',
      job_state: 'running',
      attempts: 1,
      error: null,
      started_at: '2026-11-20T10:00:00Z',
      updated_at: '2026-11-20T10:00:00Z',
      stale: false,
    },
  ],
  aborted: [
    {
      document_id: 'doc_4',
      title: 'Stalled report',
      state: 'indexing',
      job_id: 'job_4',
      job_state: 'failed',
      attempts: 3,
      error: { code: 'retrieval_unavailable', message: 'LightRAG timed out.' },
      started_at: '2026-11-20T09:00:00Z',
      updated_at: '2026-11-20T09:10:00Z',
      stale: false,
    },
  ],
};

async function mockApi(
  page: Page,
  queueDocs: Record<string, unknown>[] = [WARNING_DOC, PRESELECTED_DOC],
  options: {
    indexingStatus?: unknown;
    counts?: Record<string, number>;
    /** Filter-scoped total; defaults to the returned page length (no has_more). */
    total?: number;
    /** Queued, running, paused or failed actions returned by the durable list. */
    bulkActions?: BulkActionLike[];
    /** Override fields of the preview response for one request. */
    bulkPreview?: (body: BulkPreviewBody, base: BulkActionLike) => Partial<BulkActionLike>;
    /** Override fields of the start response. */
    bulkStart?: (preview: BulkActionLike, body: BulkPreviewBody) => Partial<BulkActionLike>;
    /** Advance a queued or running action on each GET poll. */
    bulkPoll?: (action: BulkActionLike, pollCount: number) => Partial<BulkActionLike>;
    /** Apply the requested sort to queue fixtures, as the real endpoint does. */
    sortQueue?: boolean;
  } = {},
): Promise<{
  approvals: string[];
  patched: string[];
  qualities: string[];
  previewCalls: BulkPreviewBody[];
  startCalls: string[];
  retryCalls: string[];
  dismissCalls: string[];
  queueStates: string[];
  queueWarningCodes: string[];
  queueSorts: string[];
  restarts: string[];
}> {
  const approvals: string[] = [];
  const patched: string[] = [];
  const qualities: string[] = [];
  const previewCalls: BulkPreviewBody[] = [];
  const startCalls: string[] = [];
  const retryCalls: string[] = [];
  const dismissCalls: string[] = [];
  const queueStates: string[] = [];
  const queueWarningCodes: string[] = [];
  const queueSorts: string[] = [];
  const restarts: string[] = [];
  const actionStore = new Map<string, BulkActionLike>();
  const previewBodies = new Map<string, BulkPreviewBody>();
  const pollCounts = new Map<string, number>();
  const dismissed = new Set<string>();
  for (const action of options.bulkActions ?? []) actionStore.set(action.id, { ...action });
  let actionSeq = 0;
  const nowIso = () => new Date().toISOString();
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SESSION) }),
  );
  await page.route('**/v1/review/indexing', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(options.indexingStatus ?? INDEXING_STATUS),
    }),
  );
  await page.route(/\/v1\/documents\/doc_4\/restart-index$/, async (route) => {
    restarts.push(route.request().url());
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...STALLED_DOC, state: 'approved' }),
    });
  });
  await page.route('**/v1/review/queue**', (route) => {
    const search = new URL(route.request().url()).searchParams;
    const state = search.get('state') ?? '';
    const warningCode = search.get('warning_code') ?? '';
    const sort = search.get('sort') ?? '';
    const direction = search.get('direction') ?? 'asc';
    queueStates.push(state);
    queueWarningCodes.push(warningCode);
    queueSorts.push(`${sort}:${direction}`);
    const stateData = state === 'indexing' ? [INDEXING_DOC] : queueDocs;
    let data = warningCode
      ? stateData.filter((item) =>
          (item.warnings as { code: string }[] | undefined)?.some(
            (warning) => warning.code === warningCode,
          ),
        )
      : stateData;
    if (sort && options.sortQueue) {
      const value = (item: Record<string, unknown>): string | number | null => {
        if (sort === 'created_at' || sort === 'publication_date') {
          return typeof item[sort] === 'string' ? String(item[sort]) : null;
        }
        if (sort === 'source_quality') {
          return { A: 0, B: 1, C: 2, D: 3 }[String(item.source_quality)] ?? null;
        }
        return String(item[sort] ?? '')
          .trim()
          .toLowerCase();
      };
      const factor = direction === 'desc' ? -1 : 1;
      data = [...data].sort((left, right) => {
        const a = value(left);
        const b = value(right);
        if (a === null && b !== null) return 1;
        if (b === null && a !== null) return -1;
        if (a !== null && b !== null && a !== b) return a < b ? -factor : factor;
        return (
          String(left.created_at).localeCompare(String(right.created_at)) ||
          String(left.id).localeCompare(String(right.id))
        );
      });
    }
    const total = options.total ?? data.length;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        data,
        counts: options.counts ?? {
          ready: 1,
          warnings: 1,
          duplicates: 0,
          approved: 3,
          indexing: 2,
          indexed: 2,
          failed: 1,
        },
        total,
        returned: data.length,
        has_more: total > data.length,
      }),
    });
  });
  await page.route('**/v1/editor/contradictions**', async (route) => {
    if (route.request().method() === 'PATCH') {
      patched.push(route.request().url());
      await route.fulfill({ status: 200, contentType: 'application/json', body: '{"state":"acknowledged"}' });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        data: [
          {
            id: 'con_1',
            statement_text: 'Rents doubled between 2015 and 2025.',
            result_ids: ['res_1'],
            supporting: [{ result_id: 'res_1', document_id: 'doc_1' }],
            refuting: [{ result_id: 'res_2', document_id: 'doc_2' }],
            state: 'open',
            detected_at: '2026-11-17T09:00:00Z',
          },
        ],
        counts: { total: 1, open: 1 },
      }),
    });
  });
  await page.route('**/v1/editor/gaps**', async (route) => {
    if (route.request().method() === 'POST') {
      patched.push(route.request().url());
      await route.fulfill({
        status: 202,
        contentType: 'application/json',
        body: JSON.stringify({ jobs: [], skipped_budget: 0 }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        data: [
          {
            id: 'gap_1',
            normalized_topic: 'social housing',
            query: 'How large is the social housing stock?',
            language: 'en',
            topics: ['housing'],
            frequency: 4,
            sample_result_ids: ['res_1'],
            state: 'open',
            first_seen: '2026-11-10T00:00:00Z',
            last_seen: '2026-11-17T00:00:00Z',
          },
        ],
        counts: { total: 1, open: 1 },
      }),
    });
  });
  await page.route(/\/v1\/documents\/doc_1\/content$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/markdown',
      body: '# Housing report\n\nRent prices rose faster than incomes.',
    }),
  );
  await page.route(/\/v1\/documents\/doc_2\/content$/, (route) =>
    route.fulfill({ status: 200, contentType: 'text/markdown', body: '# Vacancy report' }),
  );
  await page.route(/\/v1\/documents\/doc_\d+$/, async (route) => {
    const base = route.request().url().endsWith('doc_2') ? PRESELECTED_DOC : WARNING_DOC;
    if (route.request().method() === 'PATCH') {
      const body = JSON.parse(route.request().postData() ?? '{}') as { source_quality?: string };
      qualities.push(route.request().postData() ?? '');
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...base, source_quality: body.source_quality ?? base.source_quality }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(base),
    });
  });
  await page.route('**/v1/documents/bulk/previews', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as BulkPreviewBody;
    previewCalls.push(body);
    const ids = body.selector.document_ids;
    const matched = ids ? ids.length : (options.total ?? queueDocs.length);
    const base: BulkActionLike = {
      id: `bka_${++actionSeq}`,
      action: body.action,
      status: 'preview',
      mode: matched > 200 ? 'background' : 'immediate',
      matched,
      eligible: matched,
      changed: 0,
      skipped: 0,
      failed: 0,
      skipped_reasons: {},
      filters: body.selector.filters ?? null,
      error: null,
      expires_at: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
      created_at: nowIso(),
      updated_at: nowIso(),
      started_at: null,
      finished_at: null,
    };
    const preview = { ...base, ...(options.bulkPreview?.(body, base) ?? {}) };
    actionStore.set(preview.id, preview);
    previewBodies.set(preview.id, body);
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify(preview),
    });
  });
  await page.route('**/v1/documents/bulk/actions**', async (route) => {
    const request = route.request();
    const method = request.method();
    const url = new URL(request.url());
    const match = url.pathname.match(
      /\/v1\/documents\/bulk\/actions(?:\/([^/]+))?(?:\/(start|retry|dismiss))?$/,
    );
    const id = match?.[1] ?? '';
    const suffix = match?.[2] ?? '';
    if (!id) {
      if (method === 'GET') {
        const data = [...actionStore.values()].filter(
          (item) =>
            ['queued', 'running', 'paused', 'failed'].includes(item.status) &&
            !dismissed.has(item.id),
        );
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ data }),
        });
        return;
      }
      await route.fulfill({ status: 405, contentType: 'application/json', body: '{}' });
      return;
    }
    const stored = actionStore.get(id);
    if (!stored) {
      await route.fulfill({
        status: 404,
        contentType: 'application/json',
        body: JSON.stringify({ error: { code: 'not_found', message: 'Not found' } }),
      });
      return;
    }
    if (suffix === 'start' && method === 'POST') {
      startCalls.push(id);
      const body = previewBodies.get(id) ?? { selector: {}, action: stored.action };
      const immediate = stored.mode === 'immediate';
      const base: BulkActionLike = {
        ...stored,
        status: immediate ? 'completed' : 'queued',
        changed: immediate ? stored.eligible : 0,
        skipped: stored.skipped,
        failed: 0,
        started_at: nowIso(),
        finished_at: immediate ? nowIso() : null,
        updated_at: nowIso(),
      };
      const next = { ...base, ...(options.bulkStart?.(stored, body) ?? {}) };
      actionStore.set(next.id, next);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(next),
      });
      return;
    }
    if (suffix === 'retry' && method === 'POST') {
      retryCalls.push(id);
      const next: BulkActionLike = {
        ...stored,
        status: 'queued',
        error: null,
        finished_at: null,
        updated_at: nowIso(),
      };
      actionStore.set(next.id, next);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(next),
      });
      return;
    }
    if (suffix === 'dismiss' && method === 'POST') {
      dismissCalls.push(id);
      dismissed.add(id);
      const next: BulkActionLike = { ...stored, updated_at: nowIso() };
      actionStore.set(next.id, next);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(next),
      });
      return;
    }
    if (!suffix && method === 'GET') {
      const count = (pollCounts.get(id) ?? 0) + 1;
      pollCounts.set(id, count);
      const next = { ...stored, ...(options.bulkPoll?.(stored, count) ?? {}) };
      actionStore.set(next.id, next);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(next),
      });
      return;
    }
    await route.fulfill({ status: 405, contentType: 'application/json', body: '{}' });
  });
  await page.route(/\/v1\/documents\/doc_\d+\/approve$/, async (route) => {
    approvals.push(route.request().postData() ?? '');
    const id = route.request().url().includes('doc_2') ? 'doc_2' : 'doc_1';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...(id === 'doc_2' ? PRESELECTED_DOC : WARNING_DOC),
        state: 'approved',
        approval_preselected: false,
        approval: { approved_at: '2026-11-17T12:00:00Z', approved_by: 'usr_editor', note: null },
      }),
    });
  });
  await page.route(/\/v1\/documents\/doc_\d+\/figures\/fig_1$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...WARNING_DOC,
        figures: [{ ...FIGURE, description: 'Corrected chart', editor_checked: true }],
      }),
    }),
  );
  return {
    approvals,
    patched,
    qualities,
    previewCalls,
    startCalls,
    retryCalls,
    dismissCalls,
    queueStates,
    queueWarningCodes,
    queueSorts,
    restarts,
  };
}

async function openBatchEditing(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Open batch editing', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Close batch editing', exact: true })).toHaveAttribute(
    'aria-expanded',
    'true',
  );
}

test('the queue sorts on the server, shows its dates, and clears the selection on a reorder', async ({
  page,
}) => {
  const calls = await mockApi(
    page,
    [
      {
        ...WARNING_DOC,
        title: 'Alpha archive',
        created_at: '2026-01-01T10:00:00Z',
        publication_date: '2026-01-01',
        source_quality: 'C',
      },
      {
        ...PRESELECTED_DOC,
        title: 'Zulu newest',
        created_at: '2026-03-01T10:00:00Z',
        publication_date: null,
        source_quality: 'A',
      },
      {
        ...INDEXING_DOC,
        title: 'Echo record',
        created_at: '2026-02-01T10:00:00Z',
        publication_date: '2026-02-01',
        source_quality: 'B',
      },
    ],
    { sortQueue: true },
  );
  await page.goto('/editorial');
  const titles = page.locator('.doc-title');
  await expect(titles).toHaveText(['Alpha archive', 'Echo record', 'Zulu newest']);

  await page.getByLabel('Sort by').selectOption('source_quality');
  await expect(titles).toHaveText(['Zulu newest', 'Echo record', 'Alpha archive']);
  await expect.poll(() => calls.queueSorts.at(-1)).toBe('source_quality:asc');

  await page.locator('.doc-list input[type="checkbox"]').first().check();
  await expect(page.locator('.selected-count')).toHaveText('1 selected');
  await page.getByLabel('Sort by').selectOption('title');
  await expect(titles).toHaveText(['Alpha archive', 'Echo record', 'Zulu newest']);
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await expect.poll(() => calls.queueSorts.at(-1)).toBe('title:asc');

  const direction = page.getByRole('button', { name: /Sort direction:/ });
  await expect(direction).toContainText('A to Z');
  await direction.click();
  await expect(titles).toHaveText(['Zulu newest', 'Echo record', 'Alpha archive']);
  await expect.poll(() => calls.queueSorts.at(-1)).toBe('title:desc');

  await page.getByLabel('Sort by').selectOption('publication_date');
  await expect(titles).toHaveText(['Echo record', 'Alpha archive', 'Zulu newest']);
  await direction.click();
  await expect(titles).toHaveText(['Alpha archive', 'Echo record', 'Zulu newest']);
  await expect.poll(() => calls.queueSorts.at(-1)).toBe('publication_date:asc');

  const oldDocument = page.locator('.doc-card').filter({ hasText: 'Alpha archive' });
  await expect(oldDocument.locator('.doc-dates')).toContainText('Submitted');
  await expect(oldDocument.locator('.doc-dates')).toContainText('Published');
  const newDocument = page.locator('.doc-card').filter({ hasText: 'Zulu newest' });
  await expect(newDocument.locator('.doc-dates')).toContainText('No publication date');

  await page.getByLabel('Show').selectOption('ready');
  await expect.poll(() => calls.queueSorts.at(-1)).toBe('publication_date:asc');
  await expect(titles).toHaveText(['Alpha archive', 'Echo record', 'Zulu newest']);

  await page.setViewportSize({ width: 375, height: 900 });
  expect(
    await page.evaluate(
      () => window.document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  for (const control of [page.getByLabel('Sort by'), page.getByRole('button', { name: /Sort direction:/ })]) {
    const box = await control.boundingBox();
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(box?.width ?? 0).toBeGreaterThanOrEqual(44);
  }
});

test('batch editing starts closed and can be opened and closed', async ({ page }) => {
  await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Batch editing' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Open batch editing', exact: true })).toHaveAttribute(
    'aria-expanded',
    'false',
  );
  await expect(page.getByRole('button', { name: /^Loaded page/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^All matches/ })).toHaveCount(0);

  await openBatchEditing(page);
  await expect(page.locator('#batch-editing-panel')).toBeVisible();
  await page.getByRole('button', { name: /^All matches/ }).click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');

  await page.getByRole('button', { name: 'Close batch editing', exact: true }).click();
  await expect(page.locator('#batch-editing-panel')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^All matches/ })).toHaveCount(0);
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await expect(page.getByRole('button', { name: 'Open batch editing', exact: true })).toHaveAttribute(
    'aria-expanded',
    'false',
  );
});

test('a directly approved document names its method and stays withdrawable', async ({ page }) => {
  await mockApi(page, [DIRECT_DOC]);
  let withdrawn = '';
  await page.route(new RegExp('/v1/documents/doc_7/content$'), (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/markdown',
      body: '# Directly approved report\n\nThe body.',
    }),
  );
  await page.route(new RegExp('/v1/documents/doc_7$'), (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(DIRECT_DOC),
    }),
  );
  await page.route(new RegExp('/v1/documents/doc_7/withdraw$'), async (route) => {
    withdrawn = route.request().postData() ?? '';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...DIRECT_DOC, state: 'withdrawn' }),
    });
  });

  await page.goto('/editorial');
  await expect(page.getByRole('button', { name: /Directly approved report/ })).toBeVisible();
  await expect(page.locator('.meta-approved').first()).toHaveText('Direct');
  await page.getByRole('button', { name: /Directly approved report/ }).click();
  await expect(page.getByText('Directly approved by the submitter')).toBeVisible();
  await expect(page.getByText('Direct indexing: licence confirmed by the submitter.')).toBeVisible();
  await page.getByLabel('Reason').fill('Wrong file, editor withdraws it.');
  await page.getByRole('button', { name: 'Withdraw' }).click();
  await expect(
    page
      .getByRole('region', { name: 'Document', exact: true })
      .getByText('Withdrawn', { exact: true }),
  ).toBeVisible();
  expect(withdrawn).toContain('Wrong file');
});

test('an editor reviews, corrects and approves documents', async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await expect(page.getByRole('button', { name: /Housing costs and inflation/ })).toBeVisible();
  await expect(page.getByText('Only one source supports this figure.')).toBeVisible();

  await page.getByRole('button', { name: /Housing costs and inflation/ }).click();
  await expect(page.getByRole('heading', { name: 'Housing costs and inflation' })).toBeVisible();
  await expect(page.getByText('Rent prices rose faster than incomes.')).toBeVisible();

  await page.getByLabel('Description').fill('Corrected chart');
  await page.getByRole('button', { name: 'Save description' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Figure description saved.' })).toBeVisible();

  const detailQuality = page.locator('.detail .approval-quality');
  const detailRedistribution = page.locator('.detail .approval-redistribution');
  await expect(detailQuality).toHaveValue('B');
  await expect(detailRedistribution).toHaveValue('metadata_only');
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeDisabled();
  await page.locator('.detail').getByRole('checkbox', { name: /I confirm the licence/ }).check();
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeEnabled();
  await detailQuality.selectOption('C');
  await detailRedistribution.selectOption('excerpts_only');
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Approved. Indexing started.' })).toBeVisible();
  expect(calls.approvals[0]).toContain('"license_confirmed":true');
  expect(calls.approvals[0]).toContain('"source_quality":"C"');
  expect(calls.approvals[0]).toContain('"redistribution":"excerpts_only"');

  await page.getByRole('tab', { name: /Contradictions/ }).click();
  await expect(page.getByText('Rents doubled between 2015 and 2025.')).toBeVisible();
  await page.getByRole('button', { name: 'Acknowledge' }).click();
  await expect.poll(() => calls.patched.length).toBeGreaterThan(0);

  await page.getByRole('tab', { name: /Corpus gaps/ }).click();
  await expect(page.getByText('How large is the social housing stock?')).toBeVisible();
  await page.getByRole('button', { name: 'Recheck' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Rechecks queued: 0' })).toBeVisible();

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('approval starts from the stored upload props after the detail is loaded', async ({ page }) => {
  const staleListing = { ...UPLOADED_DOC, source_quality: 'D', redistribution: 'metadata_only' };
  await mockApi(page, [staleListing]);
  await page.route(/\/v1\/documents\/doc_10$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(UPLOADED_DOC),
    }),
  );
  await page.route(/\/v1\/documents\/doc_10\/content$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/markdown',
      body: '# Uploaded report\n\nThe report body.',
    }),
  );

  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: UPLOADED_DOC.title })).toBeVisible();
  await expect(page.locator('.detail .approval-quality')).toHaveValue('A');
  await expect(page.locator('.detail .approval-redistribution')).toHaveValue('full_text');
  await page.locator('.detail').getByRole('checkbox', { name: /I confirm the licence/ }).check();
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeEnabled();
});

test('an editor changes the quality of the loaded page through the bulk dialog', async ({ page }) => {
  const calls = await mockApi(page, [
    { ...WARNING_DOC, state: 'approved' },
    { ...PRESELECTED_DOC, state: 'approved' },
  ]);
  await page.goto('/editorial');
  await expect(page.getByText('Vacancy rates in Berlin')).toBeVisible();

  await openBatchEditing(page);
  // The loaded-page scope is chosen up front, before any row is checked.
  await page.getByRole('button', { name: /^Loaded page/ }).click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await expect(page.getByRole('button', { name: /^Loaded page/ })).toHaveAttribute('aria-pressed', 'true');
  const rowCheckboxes = page.locator('.doc-list input[type="checkbox"]');
  await expect(rowCheckboxes.first()).toBeChecked();
  await expect(rowCheckboxes.first()).toBeEnabled();

  await page.getByRole('button', { name: 'Change source quality', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Change source quality' })).toBeVisible();
  await expect(dialog).toContainText('2 selected of 2 loaded documents (2 match the current filters).');
  await expect(dialog.getByRole('button', { name: 'Preview changes' })).toBeDisabled();

  await dialog.getByLabel('Source quality').selectOption('B');
  await dialog.getByLabel('Note (optional)').fill('Batch review');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Matched' }).locator('dd')).toHaveText('2');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Eligible' }).locator('dd')).toHaveText('2');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Skipped' }).locator('dd')).toHaveText('0');
  await expect(dialog.getByRole('button', { name: 'Apply quality' })).toBeEnabled();
  await dialog.getByRole('button', { name: 'Apply quality' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: 'Source quality updated: 2 changed, 0 skipped.' }),
  ).toBeVisible();
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.previewCalls[0]).toEqual({
    selector: { document_ids: ['doc_1', 'doc_2'] },
    action: { kind: 'quality', source_quality: 'B', note: 'Batch review' },
  });
  expect(calls.startCalls).toHaveLength(1);

  await page.locator('.row-quality').first().selectOption('A');
  await expect(page.getByText('Source quality updated.', { exact: true })).toBeVisible();
  expect(calls.qualities.at(-1)).toContain('"source_quality":"A"');
});

test('an editor selects every match up front and changes the quality through the dialog', async ({ page }) => {
  const calls = await mockApi(
    page,
    [
      { ...WARNING_DOC, state: 'approved' },
      { ...PRESELECTED_DOC, state: 'approved' },
    ],
    {
      total: 5,
      bulkPreview: () => ({
        matched: 5,
        eligible: 3,
        skipped: 2,
        skipped_reasons: { invalid_state: 2 },
      }),
    },
  );
  await page.goto('/editorial');
  await expect(page.getByText('Showing 2 of 5 matching documents.')).toBeVisible();

  // Apply one filter so the preview selector must carry it and omit empty fields.
  await page.getByLabel('Show').selectOption('all');
  await expect(page.getByText('Showing 2 of 5 matching documents.')).toBeVisible();

  await openBatchEditing(page);
  await page.getByRole('button', { name: /^All matches/ }).click();
  await expect(
    page
      .getByRole('status')
      .filter({ hasText: 'All 5 matching documents are selected, including 3 not loaded on this page.' }),
  ).toBeVisible();
  await expect(page.locator('.selected-count')).toHaveText('5 selected');
  // Approval stays page-scoped, so it is not offered for all matches.
  await expect(page.getByRole('button', { name: /Approve selected/ })).toHaveCount(0);
  await expect(page.getByText('Approval applies to the page selection only.')).toBeVisible();
  const rowCheckboxes = page.locator('.doc-list input[type="checkbox"]');
  await expect(rowCheckboxes.first()).toBeChecked();
  await expect(rowCheckboxes.first()).toBeDisabled();

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);

  await page.getByRole('button', { name: 'Change source quality', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await expect(
    dialog,
  ).toContainText('All 5 documents matching the current filters, including unloaded matches (page shows 2).');
  await expect(dialog).toContainText('Filters: State: All states');
  await dialog.getByLabel('Source quality').selectOption('B');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Matched' }).locator('dd')).toHaveText('5');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Eligible' }).locator('dd')).toHaveText('3');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Skipped' }).locator('dd')).toHaveText('2');
  await expect(dialog.locator('.skip-reasons li')).toContainText('Not in an eligible state');
  await expect(dialog.locator('.skip-reasons li strong')).toHaveText('2');

  // Changing the setting invalidates the reviewed preview until it is previewed again.
  await dialog.getByLabel('Source quality').selectOption('C');
  await expect(dialog.getByRole('button', { name: 'Apply quality' })).toBeDisabled();
  await expect(dialog.getByText('Settings changed. Preview the selection again.')).toBeVisible();
  await dialog.getByLabel('Source quality').selectOption('B');
  await expect(dialog.getByRole('button', { name: 'Apply quality' })).toBeEnabled();

  await dialog.getByRole('button', { name: 'Apply quality' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: 'Source quality updated: 3 changed, 2 skipped.' }),
  ).toBeVisible();
  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.previewCalls[0]?.selector).toEqual({ filters: { state: 'all' } });
  expect(calls.previewCalls[0]?.action).toEqual({
    kind: 'quality',
    source_quality: 'B',
    note: null,
  });
  expect(calls.startCalls).toHaveLength(1);
  // The scope, banner and page selection end with the completed action.
  await expect(page.getByText(/matching documents are selected/)).toHaveCount(0);
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
});

test('an editor deletes matching documents after reviewing counts in the dialog', async ({ page }) => {
  const calls = await mockApi(page, [WARNING_DOC, PRESELECTED_DOC], {
    total: 4,
    bulkPreview: () => ({
      matched: 4,
      eligible: 1,
      skipped: 3,
      skipped_reasons: { invalid_state: 3 },
    }),
  });
  await page.goto('/editorial');
  await expect(page.getByText('Showing 2 of 4 matching documents.')).toBeVisible();

  await openBatchEditing(page);
  await page.getByRole('button', { name: /^All matches/ }).click();
  await expect(
    page
      .getByRole('status')
      .filter({ hasText: 'All 4 matching documents are selected, including 2 not loaded on this page.' }),
  ).toBeVisible();
  await expect(page.locator('.selected-count')).toHaveText('4 selected');

  await page.getByRole('button', { name: 'Delete selected', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Delete documents' })).toBeVisible();
  await expect(dialog).toContainText('Deleting is permanent and cannot be undone.');
  await expect(dialog).toContainText('Filters: State: Pending');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Matched' }).locator('dd')).toHaveText('4');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Eligible' }).locator('dd')).toHaveText('1');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Skipped' }).locator('dd')).toHaveText('3');
  await expect(dialog.locator('.skip-reasons li strong')).toHaveText('3');
  await dialog.getByRole('button', { name: 'Delete 1' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: '1 documents deleted, 3 skipped.' }),
  ).toBeVisible();

  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.previewCalls[0]?.selector).toEqual({ filters: {} });
  expect(calls.previewCalls[0]?.action).toEqual({ kind: 'delete' });
  expect(calls.startCalls).toHaveLength(1);
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
});

test('an expired preview asks for a fresh preview before starting', async ({ page }) => {
  const calls = await mockApi(page, [WARNING_DOC, PRESELECTED_DOC]);
  await page.route(/\/v1\/documents\/bulk\/actions\/[^/]+\/start$/, (route) =>
    route.fulfill({
      status: 410,
      contentType: 'application/json',
      body: JSON.stringify({
        error: {
          code: 'preview_expired',
          message: 'The reviewed selection expired. Preview the selection again.',
        },
      }),
    }),
  );
  await page.goto('/editorial');
  await openBatchEditing(page);
  await page.getByRole('button', { name: /^Loaded page/ }).click();
  await page.getByRole('button', { name: 'Change source quality', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await dialog.getByLabel('Source quality').selectOption('B');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog.getByRole('button', { name: 'Apply quality' })).toBeEnabled();
  await dialog.getByRole('button', { name: 'Apply quality' }).click();
  await expect(dialog.getByRole('alert')).toContainText(
    'The preview expired. Preview the selection again.',
  );
  await expect(dialog.getByRole('button', { name: 'Apply quality' })).toBeDisabled();
  await expect(dialog.getByRole('button', { name: 'Preview changes' })).toBeEnabled();
  expect(calls.previewCalls).toHaveLength(1);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
});

test('the selection toolbar and bulk dialog fit a narrow screen', async ({ page }) => {
  await mockApi(page, [WARNING_DOC, PRESELECTED_DOC], { total: 5 });
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto('/editorial');
  await openBatchEditing(page);
  await page.getByRole('button', { name: /^All matches/ }).click();
  await expect(page.locator('.bulk-toolbar')).toBeVisible();
  let pageWidth = await page.evaluate(() => window.document.documentElement.scrollWidth);
  expect(pageWidth).toBeLessThanOrEqual(376);

  await page
    .locator('.bulk-toolbar')
    .getByRole('button', { name: 'Change source quality', exact: true })
    .click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('Source quality').selectOption('B');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog.locator('.preview-counts')).toBeVisible();
  pageWidth = await page.evaluate(() => window.document.documentElement.scrollWidth);
  expect(pageWidth).toBeLessThanOrEqual(376);
  const dialogOverflow = await dialog.evaluate((element) => element.scrollWidth - element.clientWidth);
  expect(dialogOverflow).toBeLessThanOrEqual(1);

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('the selection scopes are chosen up front and clear on filters, search and tabs', async ({ page }) => {
  await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByText('Vacancy rates in Berlin')).toBeVisible();
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await openBatchEditing(page);
  const loadedScope = page.getByRole('button', { name: /^Loaded page/ });
  const matchingScope = page.getByRole('button', { name: /^All matches/ });
  await expect(loadedScope).toHaveAttribute('aria-pressed', 'false');
  await expect(matchingScope).toHaveAttribute('aria-pressed', 'false');

  // Choosing all matches works before any row is checked, even when all are loaded.
  await matchingScope.click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await expect(matchingScope).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('All 2 matching documents are selected.')).toBeVisible();
  const rowCheckboxes = page.locator('.doc-list input[type="checkbox"]');
  await expect(rowCheckboxes.first()).toBeChecked();
  await expect(rowCheckboxes.first()).toBeDisabled();

  await page.getByRole('button', { name: 'Clear selection', exact: true }).click();
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await expect(matchingScope).toHaveAttribute('aria-pressed', 'false');

  // The loaded-page scope selects the page rows and still allows row checkboxes.
  await loadedScope.click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await expect(loadedScope).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('All 2 loaded documents are selected.')).toBeVisible();
  await expect(rowCheckboxes.first()).toBeEnabled();
  await rowCheckboxes.first().uncheck();
  await expect(page.locator('.selected-count')).toHaveText('1 selected');
  await expect(page.getByText('1 selected on this page.')).toBeVisible();

  // Changing a filter clears the selection.
  await matchingScope.click();
  await page.getByLabel('Show').selectOption('all');
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await expect(matchingScope).toHaveAttribute('aria-pressed', 'false');

  // Changing the search clears the selection even before the search is submitted.
  await matchingScope.click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await page.getByPlaceholder('Title, publisher or URL').fill('housing');
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await expect(page.getByText(/matching documents are selected/)).toHaveCount(0);

  // Changing the tab clears the selection.
  await page.getByRole('tab', { name: /^Queue/ }).click();
  await matchingScope.click();
  await expect(page.locator('.selected-count')).toHaveText('2 selected');
  await page.getByRole('tab', { name: /Contradictions/ }).click();
  await page.getByRole('tab', { name: /^Queue/ }).click();
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
  await expect(page.getByText(/matching documents are selected/)).toHaveCount(0);
});

test('an editor filters warnings by type and keeps that filter in bulk actions', async ({ page }) => {
  const licenseDoc = {
    ...WARNING_DOC,
    warnings: [{ code: 'license_missing', message: 'No license is recorded.' }],
  };
  const parseDoc = {
    ...PRESELECTED_DOC,
    state: 'warning',
    warnings: [{ code: 'parse_warning', message: 'Check the extracted text.' }],
    approval_preselected: false,
  };
  const calls = await mockApi(page, [licenseDoc, parseDoc], { total: 2 });
  await page.goto('/editorial');

  await expect(page.getByLabel('Warning type')).toHaveCount(0);
  await page.getByLabel('Show').selectOption('warning');
  const warningType = page.getByLabel('Warning type');
  await expect(warningType).toBeVisible();
  await expect(warningType).toHaveValue('');
  await expect(warningType.locator('option[value="license_missing"]')).toHaveText(
    'Licence missing',
  );

  await warningType.selectOption('license_missing');
  await expect.poll(() => calls.queueWarningCodes.at(-1)).toBe('license_missing');
  await expect(page.getByRole('button', { name: /Housing costs and inflation/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Vacancy rates in Berlin/ })).toHaveCount(0);

  await openBatchEditing(page);
  await page.getByRole('button', { name: /^All matches/ }).click();
  await page.getByRole('button', { name: 'Delete selected', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Filters: State: With warnings · Warning type: Licence missing');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await dialog.getByRole('button', { name: 'Delete 2' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: '2 documents deleted, 0 skipped.' }),
  ).toBeVisible();

  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.previewCalls[0]?.selector).toEqual({
    filters: { state: 'warning', warning_code: 'license_missing' },
  });
  expect(calls.startCalls).toHaveLength(1);

  await page.getByLabel('Show').selectOption('ready');
  await expect(warningType).toHaveCount(0);
  await page.getByLabel('Show').selectOption('warning');
  await expect(warningType).toBeVisible();
  await expect(warningType).toHaveValue('');

  await warningType.selectOption('license_missing');
  await page.getByRole('button', { name: 'Show failed' }).click();
  await expect(warningType).toHaveCount(0);
  await expect.poll(() => calls.queueWarningCodes.at(-1)).toBe('');
});

test('redistribution is read-only in the detail and changes through the bulk dialog', async ({ page }) => {
  let current = { ...WARNING_DOC, state: 'approved', redistribution: 'metadata_only' };
  const calls = await mockApi(page, [current], {
    counts: { ready: 0, warnings: 0, duplicates: 0, approved: 1, indexing: 0, indexed: 0, failed: 0 },
    bulkPreview: () => ({ matched: 1, eligible: 1, skipped: 0 }),
    bulkStart: () => {
      current = { ...current, redistribution: 'excerpts_only' };
      return { status: 'completed', changed: 1, skipped: 0 };
    },
  });
  await page.route(/\/v1\/documents\/doc_1$/, async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fallback();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(current),
    });
  });
  await page.goto('/editorial');
  await expect(page.locator('.detail').getByRole('heading', { name: 'Housing costs and inflation' })).toBeVisible();
  await expect(page.locator('.meta-grid .redistribution-value')).toHaveText('Metadata only');
  // The detail metadata form no longer offers a redistribution select.
  await expect(page.locator('.meta-grid select')).toHaveCount(0);

  await page.locator('.detail').getByRole('button', { name: 'Change redistribution' }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Change redistribution' })).toBeVisible();
  await expect(dialog).toContainText('This document: Housing costs and inflation');
  await expect(dialog.getByLabel('Redistribution')).toHaveValue('metadata_only');
  const previewButton = dialog.getByRole('button', { name: 'Preview changes' });
  await expect(previewButton).toBeDisabled();
  await dialog.getByLabel('Redistribution').selectOption('excerpts_only');
  await dialog.getByLabel('Reason').fill('Quotes cleared.');
  await expect(previewButton).toBeEnabled();
  await previewButton.click();
  await expect(dialog).toContainText('This changes future federation exports only.');
  await expect(dialog.locator('.preview-count').filter({ hasText: 'Eligible' }).locator('dd')).toHaveText('1');
  await dialog.getByRole('button', { name: 'Apply redistribution' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: 'Redistribution updated: 1 changed, 0 skipped.' }),
  ).toBeVisible();
  await expect(page.locator('.meta-grid .redistribution-value')).toHaveText('Excerpts only');
  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.previewCalls[0]).toEqual({
    selector: { document_ids: ['doc_1'] },
    action: {
      kind: 'redistribution',
      redistribution: 'excerpts_only',
      reason: 'Quotes cleared.',
    },
  });
  expect(calls.startCalls).toHaveLength(1);
});

test('a background batch action keeps a progress strip after the dialog closes', async ({ page }) => {
  let polls = 0;
  const calls = await mockApi(page, [WARNING_DOC, PRESELECTED_DOC], {
    total: 250,
    bulkPreview: () => ({
      matched: 250,
      eligible: 250,
      skipped: 0,
      mode: 'background',
    }),
    bulkStart: () => ({
      status: 'queued',
      mode: 'background',
      matched: 250,
      eligible: 250,
      changed: 0,
      skipped: 0,
    }),
    bulkPoll: (_action, count) => {
      polls = count;
      return count === 1
        ? { status: 'running', changed: 200, skipped: 0 }
        : {
            status: 'completed',
            changed: 250,
            skipped: 0,
            finished_at: new Date().toISOString(),
          };
    },
  });
  await page.goto('/editorial');
  await expect(page.getByText('Showing 2 of 250 matching documents.')).toBeVisible();
  await openBatchEditing(page);
  await page.getByRole('button', { name: /^All matches/ }).click();
  await page.getByRole('button', { name: 'Delete selected', exact: true }).click();
  const dialog = page.locator('dialog.bulk-dialog');
  await dialog.getByRole('button', { name: 'Preview changes' }).click();
  await expect(dialog).toContainText('including unloaded matches (page shows 2).');
  await expect(dialog).toContainText(
    'This action will continue in the background after you start.',
  );
  await expect(dialog.getByRole('button', { name: 'Delete 250' })).toBeEnabled();
  await dialog.getByRole('button', { name: 'Delete 250' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page
      .getByRole('status')
      .filter({ hasText: 'Batch action queued. Progress is shown while you work.' }),
  ).toBeVisible();
  const strip = page.locator('.bulk-strip');
  await expect(strip).toBeVisible();
  await expect(strip).toContainText('Batch actions');
  await expect(strip).toContainText('Delete');
  await expect(
    page.getByRole('status').filter({ hasText: '250 documents deleted, 0 skipped.' }),
  ).toBeVisible({ timeout: 15_000 });
  await expect(strip).toHaveCount(0);
  expect(calls.previewCalls).toHaveLength(1);
  expect(calls.startCalls).toHaveLength(1);
  expect(polls).toBeGreaterThanOrEqual(2);
});

test('failed batch actions stay visible with retry and dismiss controls', async ({ page }) => {
  const calls = await mockApi(page, [WARNING_DOC, PRESELECTED_DOC], {
    bulkActions: [
      bulkAction({
        id: 'bka_failed',
        action: { kind: 'quality', source_quality: 'B' },
        status: 'failed',
        error: { code: 'bulk_action_failed', message: 'Worker crashed' },
        matched: 400,
        eligible: 390,
        skipped: 10,
        changed: 300,
      }),
      bulkAction({
        id: 'bka_paused',
        action: { kind: 'delete' },
        status: 'paused',
        error: { code: 'permission_revoked', message: 'Revoked' },
        matched: 6,
        eligible: 6,
        skipped: 0,
        changed: 2,
      }),
    ],
    bulkPoll: () => ({ status: 'running', changed: 3 }),
  });
  await page.goto('/editorial');
  const strip = page.locator('.bulk-strip');
  await expect(strip).toBeVisible();
  await expect(strip).toContainText('Source quality → B');
  await expect(strip).toContainText('The batch action failed and can be retried.');
  await expect(strip).toContainText('The reviewing account no longer has editorial permission.');

  const paused = strip.locator('.strip-item').filter({ hasText: 'Delete' });
  await paused.getByRole('button', { name: 'Retry: Delete' }).click();
  await expect.poll(() => calls.retryCalls).toEqual(['bka_paused']);
  await expect(
    page.getByRole('status').filter({ hasText: 'Batch action queued again.' }),
  ).toBeVisible();
  await expect(paused).toContainText('Running');

  const failed = strip
    .locator('.strip-item')
    .filter({ hasText: 'The batch action failed and can be retried.' });
  await failed.getByRole('button', { name: 'Dismiss: Source quality → B' }).click();
  await expect.poll(() => calls.dismissCalls).toEqual(['bka_failed']);
  await expect(failed).toHaveCount(0);
});

test('the count cards filter the queue and the indexing progress is visible', async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByText(/2 of 7 approved documents indexed/)).toBeVisible();
  await expect(page.getByText('Indexing report')).toBeVisible();
  await expect(page.getByText('Stalled report')).toBeVisible();
  await expect(page.getByText(/Failed documents: 1/)).toBeVisible();

  const warnings = page.locator('.stat').filter({ hasText: 'Warnings' });
  await warnings.click();
  await expect(page.getByLabel('Show')).toHaveValue('warning');
  await expect(warnings).toHaveAttribute('aria-pressed', 'true');
  expect(calls.queueStates).toContain('warning');

  const ready = page.locator('.stat').filter({ hasText: 'Ready' });
  await ready.click();
  await expect(page.getByLabel('Show')).toHaveValue('ready');
  await expect(ready).toHaveAttribute('aria-pressed', 'true');
  expect(calls.queueStates).toContain('ready');

  await page.getByRole('button', { name: 'Restart indexing' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Indexing restarted.' }),
  ).toBeVisible();
  expect(calls.restarts).toHaveLength(1);
});

test('a failed index job stays restartable without an approved cohort', async ({ page }) => {
  const failedDoc = document({
    id: 'doc_5',
    title: 'Failed report',
    publisher: 'Test Office',
    state: 'failed',
    warnings: [],
  });
  const restarts: string[] = [];
  await mockApi(page, [failedDoc], {
    indexingStatus: {
      active: [],
      aborted: [
        {
          document_id: 'doc_5',
          title: 'Failed report',
          state: 'failed',
          job_id: 'job_5',
          job_state: 'failed',
          attempts: 1,
          error: { code: 'internal_error', message: 'LightRAGError' },
          started_at: '2026-11-20T09:00:00Z',
          updated_at: '2026-11-20T09:10:00Z',
          stale: false,
        },
      ],
    },
    counts: {
      ready: 0,
      warnings: 0,
      duplicates: 0,
      approved: 0,
      indexing: 0,
      indexed: 0,
      failed: 1,
    },
  });
  await page.route(/\/v1\/documents\/doc_5\/restart-index$/, async (route) => {
    restarts.push(route.request().url());
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...failedDoc, state: 'approved' }),
    });
  });

  await page.goto('/editorial');
  await expect(page.getByText(/Aborted indexing \(1\)/)).toBeVisible();
  await expect(page.getByText('Failed documents: 1.')).toBeVisible();
  await page.getByRole('button', { name: 'Restart indexing' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Indexing restarted.' }),
  ).toBeVisible();
  expect(restarts).toHaveLength(1);
});

test('an editor approves all selected documents with one source quality', async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByText('Vacancy rates in Berlin')).toBeVisible();
  await openBatchEditing(page);
  await page.getByRole('button', { name: /^Loaded page/ }).click();
  const toolbar = page.locator('.bulk-toolbar');
  const approve = toolbar.getByRole('button', { name: /Approve selected/ });
  await expect(approve).toBeDisabled();
  await toolbar.getByRole('checkbox', { name: /batch approval/ }).check();
  await expect(approve).toBeDisabled();
  await toolbar.locator('.batch-quality-select').selectOption('B');
  await toolbar.locator('.batch-redistribution-select').selectOption('excerpts_only');
  await expect(approve).toBeEnabled();
  await approve.click();
  await expect(page.getByRole('status').filter({ hasText: '2 documents approved.' })).toBeVisible();
  expect(calls.approvals).toHaveLength(2);
  expect(calls.approvals[0]).toContain('"source_quality":"B"');
  expect(calls.approvals[0]).toContain('"redistribution":"excerpts_only"');
  await expect(page.locator('.selected-count')).toHaveText('0 selected');
});

test('batch approval starts from shared document props and stays editable', async ({ page }) => {
  const calls = await mockApi(page, [
    document({ ...WARNING_DOC, source_quality: 'A', redistribution: 'full_text' }),
    document({ ...PRESELECTED_DOC, source_quality: 'A', redistribution: 'full_text' }),
  ]);
  await page.goto('/editorial');
  await expect(page.getByText('Vacancy rates in Berlin')).toBeVisible();
  await openBatchEditing(page);
  await page.getByRole('button', { name: /^Loaded page/ }).click();
  const toolbar = page.locator('.bulk-toolbar');
  await expect(toolbar.locator('.batch-quality-select')).toHaveValue('A');
  await expect(toolbar.locator('.batch-redistribution-select')).toHaveValue('full_text');
  await toolbar.getByRole('checkbox', { name: /batch approval/ }).check();
  const approve = toolbar.getByRole('button', { name: /Approve selected/ });
  await expect(approve).toBeEnabled();
  await toolbar.locator('.batch-quality-select').selectOption('B');
  await expect(approve).toBeEnabled();
  await approve.click();
  await expect(page.getByRole('status').filter({ hasText: '2 documents approved.' })).toBeVisible();
  expect(calls.approvals).toHaveLength(2);
  expect(calls.approvals[0]).toContain('"source_quality":"B"');
  expect(calls.approvals[0]).toContain('"redistribution":"full_text"');
});

test('a duplicate links to its original and can be deleted', async ({ page }) => {
  await mockApi(page, [DUPLICATE_DOC], {
    counts: {
      ready: 0,
      warnings: 0,
      duplicates: 1,
      approved: 1,
      indexing: 0,
      indexed: 0,
      failed: 0,
    },
  });
  const deleted = await mockDuplicateApi(page);
  await page.goto('/editorial');

  await page.getByRole('button', { name: /Housing costs and inflation \(copy\)/ }).click();
  const duplicate = page.locator('.duplicate');
  await expect(duplicate.getByRole('heading', { name: 'Suspected duplicate' })).toBeVisible();
  await expect(page.locator('.detail .warnings')).toContainText('Possible duplicate');
  await expect(page.locator('.detail .warnings')).not.toContainText('duplicate_suspected');
  await expect(duplicate.getByText(DUPLICATE_TARGET.title)).toBeVisible();

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);

  await duplicate.getByRole('button', { name: 'Open suspected duplicate' }).click();
  await expect(
    page.locator('.detail').getByRole('heading', { name: DUPLICATE_TARGET.title }),
  ).toBeVisible();
  await expect(page.locator('.detail')).toContainText('Approved');

  await page.getByRole('button', { name: /Housing costs and inflation \(copy\)/ }).click();
  await page.getByRole('button', { name: 'Delete this duplicate' }).click();
  const duplicateDialog = page.locator('dialog.confirm-dialog');
  await expect(duplicateDialog).toBeVisible();
  await expect(duplicateDialog).toContainText('Housing costs and inflation (copy)');
  await duplicateDialog.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Document deleted.' }),
  ).toBeVisible();
  expect(deleted).toHaveLength(1);
  expect(deleted[0]).toContain('/v1/documents/doc_6');
});

test('a document deep link opens the suspected duplicate target', async ({ page }) => {
  await mockApi(page, [DUPLICATE_DOC]);
  await mockDuplicateApi(page);
  await page.goto('/editorial?document=doc_9');
  await expect(
    page.locator('.detail').getByRole('heading', { name: DUPLICATE_TARGET.title }),
  ).toBeVisible();
  await expect(page.locator('.detail')).toContainText('Approved');
});

test('the editorial queue has wide and narrow captures', async ({ page }) => {
  await mockApi(page);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await capture(page, 'editorial', '../docs/screenshots/phase-8');
});

// Live run: needs FS_E2E_EDITOR_EMAIL/PASSWORD/TOTP and a queued warning document.
// It approves that document and withdraws it again, so the corpus ends unchanged.
const editorEmail = process.env.FS_E2E_EDITOR_EMAIL ?? '';
const editorPassword = process.env.FS_E2E_EDITOR_PASSWORD ?? '';
const editorTotp = process.env.FS_E2E_EDITOR_TOTP ?? '';
const liveTitle = process.env.FS_E2E_EDITOR_DOC ?? '';

test('live: the editor approves and withdraws a queued document', async ({ page }) => {
  test.skip(!editorEmail || !editorPassword || !editorTotp || !liveTitle, 'editor E2E is not configured');
  await page.goto('/login');
  await page.getByLabel('Email').fill(editorEmail);
  await page.getByLabel('Password').fill(editorPassword);
  await page.getByLabel(/TOTP/).fill(totp(editorTotp));
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();

  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  const entry = page.getByRole('button', { name: new RegExp(liveTitle) });
  await expect(entry).toBeVisible();
  await entry.click();
  await page.locator('.detail').getByRole('checkbox', { name: /I confirm the licence/ }).check();
  await page.locator('.detail .approval-quality').selectOption('B');
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Approved. Indexing started.' })).toBeVisible();

  // Wait until the worker has indexed the document, so withdrawal exercises the real
  // delete path rather than racing the indexer.
  await expect
    .poll(
      async () => {
        const response = await page.request.get('/v1/review/queue?state=indexed');
        const body = (await response.json()) as {
          data: { title: string; state: string }[];
        };
        return body.data.some((item) => item.title === liveTitle && item.state === 'indexed');
      },
      { timeout: 90_000 },
    )
    .toBe(true);

  await page.reload();
  await page.getByLabel('Show').selectOption('indexed');
  await page.getByRole('button', { name: new RegExp(liveTitle) }).click();
  await page.getByLabel('Reason').fill('E2E cleanup');
  await page.getByRole('button', { name: 'Withdraw' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Withdrawn. New citations stop.' })).toBeVisible();
});
