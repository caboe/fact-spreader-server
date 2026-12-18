import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { capture } from './helpers';
import { totp } from './totp';

const SESSION = {
  user: {
    id: 'usr_editor',
    email: 'editor@test.invalid',
    display_name: 'Editor',
    permissions: ['documents:submit', 'documents:review', 'chat:use'],
    direct_index_allowed: false,
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};

interface BatchFixtureFile {
  document_id: string;
  filename: string;
  state: string;
  warnings: { code: string; message: string }[];
  duplicate_of?: string | null;
  direct_indexed?: boolean;
}

interface BatchFixture {
  id: string;
  state: string;
  counts: {
    total: number;
    ready: number;
    warning: number;
    duplicate: number;
    failed: number;
    approved: number;
    direct_indexed: number;
  };
  estimated_usd: number;
  actual_usd: number;
  budget_remaining_usd: number;
  files: BatchFixtureFile[];
  warnings: { code: string; message: string }[];
  created_at: string;
  updated_at: string;
}

const BATCH: BatchFixture = {
  id: 'bch_test',
  state: 'processing',
  counts: {
    total: 2,
    ready: 1,
    warning: 0,
    duplicate: 0,
    failed: 1,
    approved: 0,
    direct_indexed: 0,
  },
  estimated_usd: 0.0012,
  actual_usd: 0,
  budget_remaining_usd: 4.5,
  files: [
    {
      document_id: 'doc_ready',
      filename: 'report.md',
      state: 'ready',
      warnings: [],
    },
    {
      document_id: 'doc_failed',
      filename: 'scan.png',
      state: 'failed',
      warnings: [],
    },
  ],
  warnings: [{ code: 'zip_sanitized', message: 'skipped unsafe path' }],
  created_at: '2026-11-17T10:00:00Z',
  updated_at: '2026-11-17T10:00:00Z',
};

const DUPLICATE_BATCH = {
  ...BATCH,
  state: 'review',
  counts: {
    total: 2,
    ready: 1,
    warning: 0,
    duplicate: 1,
    failed: 0,
    approved: 0,
    direct_indexed: 0,
  },
  files: [
    {
      document_id: 'doc_original',
      filename: 'report.md',
      state: 'ready',
      warnings: [],
      duplicate_of: null,
    },
    {
      document_id: 'doc_dup',
      filename: 'report-copy.md',
      state: 'duplicate',
      warnings: [{ code: 'duplicate_suspected', message: 'A near-duplicate of doc_original exists.' }],
      duplicate_of: 'doc_original',
    },
  ],
};

async function mockApi(
  page: Page,
  batch: BatchFixture = BATCH,
): Promise<{ submitted: boolean }> {
  const state = { submitted: false };
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SESSION) }),
  );
  await page.route('**/v1/instance', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ features: { direct_index: false } }),
    }),
  );
  await page.route('**/v1/documents/batches/estimate', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        estimate_usd: 7.5,
        budget_remaining_usd: 4.5,
        exceeds_budget: true,
        files: [
          { filename: 'report.md', size_bytes: 1200 },
          { filename: 'scan.png', size_bytes: 400 },
        ],
        warnings: [],
      }),
    }),
  );
  await page.route('**/v1/documents/batches', async (route) => {
    if (route.request().method() === 'POST') {
      state.submitted = true;
      await route.fulfill({
        status: 202,
        contentType: 'application/json',
        body: JSON.stringify({ batch }),
      });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ batch }) });
  });
  await page.route('**/v1/documents/batches/bch_test**', async (route) => {
    const url = route.request().url();
    if (url.endsWith('/retry')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ results: [{ document_id: 'doc_failed', error: 'parse_failed' }] }),
      });
      return;
    }
    if (url.endsWith('/approve')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ results: [{ document_id: 'doc_ready', state: 'approved' }] }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ batch }),
    });
  });
  return state;
}

test('a batch shows the estimate, the budget block and per-file states', async ({ page }) => {
  const state = await mockApi(page);
  await page.goto('/submit');
  await expect(page.getByRole('heading', { name: 'Submit documents' })).toBeVisible();

  await page.setInputFiles('#batch-files', [
    { name: 'report.md', mimeType: 'text/markdown', buffer: Buffer.from('# Report') },
    { name: 'scan.png', mimeType: 'image/png', buffer: Buffer.from('png') },
  ]);
  await page.getByRole('button', { name: 'Estimate cost' }).click();
  await expect(page.getByText('Estimated cost')).toBeVisible();
  await expect(page.getByText('Budget remaining')).toBeVisible();
  await expect(page.getByText(/estimate exceeds the remaining monthly budget/i)).toBeVisible();

  await expect(page.getByRole('button', { name: 'Submit batch' })).toBeDisabled();
  expect(state.submitted).toBe(false);
  await page.getByRole('checkbox', { name: 'Accept the overspend' }).check();
  await page.getByRole('button', { name: 'Submit batch' }).click();
  await expect(page.getByRole('heading', { name: /Batch bch_test/ })).toBeVisible();
  expect(state.submitted).toBe(true);

  await expect(page.getByText('report.md')).toBeVisible();
  await expect(page.getByText('scan.png')).toBeVisible();
  await expect(page.getByText('skipped unsafe path')).toBeVisible();
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'doc_failed' })).toBeVisible();

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('a failed URL shows its warning detail and explains an unavailable retry', async ({
  page,
}) => {
  const url = 'https://doi.org/10.1126/science.290.5499.2133';
  const failedUrlBatch: BatchFixture = {
    ...BATCH,
    state: 'partial',
    counts: {
      total: 1,
      ready: 0,
      warning: 0,
      duplicate: 0,
      failed: 1,
      approved: 0,
      direct_indexed: 0,
    },
    files: [
      {
        document_id: 'doc_url_failed',
        filename: url,
        state: 'failed',
        warnings: [
          {
            code: 'parse_warning',
            message:
              'The URL returned HTTP 403. The site may refuse automated access; download the document in a browser and upload the file instead.',
          },
        ],
      },
    ],
    warnings: [],
  };
  await mockApi(page, failedUrlBatch);
  await page.route('**/v1/documents/batches/bch_test/retry', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        results: [
          {
            document_id: 'doc_url_failed',
            error: 'retry_unavailable',
            message:
              'No content was stored, so there is nothing to retry. Submit the source again instead.',
          },
        ],
      }),
    }),
  );
  await page.addInitScript(() => localStorage.setItem('fs-batch', 'bch_test'));
  await page.goto('/submit');

  await expect(page.getByText(url)).toBeVisible();
  await expect(page.getByText(/Parse warning: The URL returned HTTP 403/)).toBeVisible();
  await page.getByRole('button', { name: 'Retry' }).click();
  const alert = page.getByRole('alert');
  await expect(alert).toContainText('doc_url_failed');
  await expect(alert).toContainText('Retry unavailable');
  await expect(alert).toContainText('No content was stored');
});

test('a duplicate batch file links to the original and can be deleted', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('fs-batch', 'bch_test'));
  await mockApi(page, DUPLICATE_BATCH);
  const deleted: string[] = [];
  await page.route(/\/v1\/documents\/doc_dup$/, async (route) => {
    if (route.request().method() === 'DELETE') {
      deleted.push(route.request().url());
      await route.fulfill({ status: 204, body: '' });
      return;
    }
    await route.fulfill({ status: 404, contentType: 'application/json', body: '{}' });
  });

  await page.goto('/submit');
  await expect(page.getByRole('heading', { name: /Batch bch_test/ })).toBeVisible();
  await expect(
    page.getByRole('link', { name: 'Open duplicate' }),
  ).toHaveAttribute('href', '/editorial?document=doc_original');

  page.on('dialog', async (dialog) => {
    await dialog.accept();
  });
  await page.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Duplicate deleted.' }),
  ).toBeVisible();
  expect(deleted).toHaveLength(1);
  expect(deleted[0]).toContain('/v1/documents/doc_dup');
});

const DIRECT_BATCH: BatchFixture = {
  ...BATCH,
  state: 'done',
  counts: {
    total: 2,
    ready: 0,
    warning: 1,
    duplicate: 0,
    failed: 0,
    approved: 1,
    direct_indexed: 1,
  },
  files: [
    {
      document_id: 'doc_direct',
      filename: 'clean.md',
      state: 'approved',
      warnings: [],
      direct_indexed: true,
    },
    {
      document_id: 'doc_queued',
      filename: 'no-licence.md',
      state: 'warning',
      warnings: [{ code: 'license_missing', message: 'No license is recorded.' }],
      direct_indexed: false,
    },
  ],
  warnings: [],
};

test('a licensed clean file is approved directly and the queued file is called out', async ({
  page,
}) => {
  await mockApi(page, DIRECT_BATCH);
  let submitted = '';
  const directSession = {
    ...SESSION,
    user: { ...SESSION.user, direct_index_allowed: true },
    totp_enabled: true,
  };
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(directSession) }),
  );
  await page.route('**/v1/instance', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ features: { direct_index: true } }),
    }),
  );
  await page.route('**/v1/documents/batches/estimate', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        estimate_usd: 0.01,
        budget_remaining_usd: 4.5,
        exceeds_budget: false,
        files: [{ filename: 'clean.md', size_bytes: 100 }],
        warnings: [],
      }),
    }),
  );
  await page.route('**/v1/documents/batches', async (route) => {
    if (route.request().method() === 'POST') {
      submitted = route.request().postData() ?? '';
    }
    await route.fulfill({
      status: 202,
      contentType: 'application/json',
      body: JSON.stringify({ batch: DIRECT_BATCH }),
    });
  });

  await page.goto('/submit');
  await expect(page.getByText('Direct indexing is on for this instance')).toBeVisible();
  await page.setInputFiles('#batch-files', [
    { name: 'clean.md', mimeType: 'text/markdown', buffer: Buffer.from('# Clean') },
  ]);
  await page.getByLabel('I confirm the licence permits this use and direct indexing.').check();
  await page.getByRole('button', { name: 'Estimate cost' }).click();
  await page.getByRole('button', { name: 'Submit batch' }).click();
  await expect(page.getByRole('heading', { name: /Batch bch_test/ })).toBeVisible();
  expect(submitted).toContain('"license_confirmed":true');
  await expect(
    page.getByRole('status').filter({ hasText: '1 directly indexed, 1 in the editorial queue.' }),
  ).toBeVisible();
  await expect(page.locator('tbody').getByText('Direct', { exact: true })).toBeVisible();
  await expect(page.getByText('Licence missing')).toBeVisible();
});

test('an enabled mode still queues when the account is not enabled', async ({ page }) => {
  await mockApi(page);
  await page.route('**/v1/instance', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ features: { direct_index: true } }),
    }),
  );
  await page.goto('/submit');
  await expect(
    page.getByText(/Direct indexing is on for this instance, but your account is not enabled/),
  ).toBeVisible();
  await expect(
    page.getByLabel('I confirm the licence permits this use and direct indexing.'),
  ).toHaveCount(0);
});

test('the batch screen has wide and narrow captures', async ({ page }) => {
  await mockApi(page);
  await page.goto('/submit');
  await page.setInputFiles('#batch-files', [
    { name: 'report.md', mimeType: 'text/markdown', buffer: Buffer.from('# Report') },
  ]);
  await page.getByRole('button', { name: 'Estimate cost' }).click();
  await expect(page.getByText('Estimated cost')).toBeVisible();
  await capture(page, 'submit', '../docs/screenshots/phase-8');
});

const editorEmail = process.env.FS_E2E_EDITOR_EMAIL ?? '';
const editorPassword = process.env.FS_E2E_EDITOR_PASSWORD ?? '';
const editorTotp = process.env.FS_E2E_EDITOR_TOTP ?? '';

test('live: a mixed batch completes, retries and approves', async ({ page }) => {
  test.skip(!editorEmail || !editorPassword || !editorTotp, 'editor E2E is not configured');
  test.setTimeout(180_000);
  const stamp = Date.now().toString(36);
  const title = `Batch live document ${stamp}`;
  const filename = `e2e-batch-${stamp}.md`;
  await page.goto('/login');
  await page.getByLabel('Email').fill(editorEmail);
  await page.getByLabel('Password').fill(editorPassword);
  await page.getByLabel(/TOTP/).fill(totp(editorTotp));
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();

  await page.goto('/submit');
  await page.setInputFiles('#batch-files', [
    {
      name: filename,
      mimeType: 'text/markdown',
      buffer: Buffer.from(
        `# ${title}\n\nThe Berlin population grew slightly in 2025. Vacancy stayed low.`,
      ),
    },
    { name: 'e2e-scan.png', mimeType: 'image/png', buffer: Buffer.from('not-an-image') },
  ]);
  await page.getByRole('button', { name: 'Estimate cost' }).click();
  await expect(page.getByText('Estimated cost')).toBeVisible();
  await page.getByRole('button', { name: 'Submit batch' }).click();
  await expect(page.getByRole('heading', { name: /Batch bch_/ })).toBeVisible();

  await expect(page.getByText(filename)).toBeVisible();
  await expect(page.getByText('e2e-scan.png')).toBeVisible();
  await expect(page.locator('.badge.state-failed')).toBeVisible({ timeout: 60_000 });
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'doc_' })).toBeVisible();

  await expect(page.getByRole('checkbox', { name: new RegExp(filename) })).toBeVisible({
    timeout: 60_000,
  });
  await page.getByRole('checkbox', { name: new RegExp(filename) }).check();
  await page.getByRole('checkbox', { name: /I confirm the licence/ }).check();
  await page.getByLabel('Source quality').selectOption('B');
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: '1 documents approved.' })).toBeVisible();

  // Wait for indexing, then withdraw so the corpus ends unchanged.
  await expect
    .poll(
      async () => {
        const response = await page.request.get(
          `/v1/review/queue?state=indexed&q=${encodeURIComponent(filename)}`,
        );
        const body = (await response.json()) as { data: { title: string }[] };
        return body.data.some((item) => item.title === filename);
      },
      { timeout: 90_000 },
    )
    .toBe(true);
  await page.goto('/editorial');
  await page.getByLabel('Show').selectOption('indexed');
  await page.getByLabel('Search').fill(filename);
  await page.locator('form.filters').getByRole('button', { name: 'Search' }).click();
  await page.getByRole('button', { name: new RegExp(filename) }).click();
  await page.getByLabel('Reason').fill('E2E cleanup');
  await page.getByRole('button', { name: 'Withdraw' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Withdrawn. New citations stop.' })).toBeVisible();
});
