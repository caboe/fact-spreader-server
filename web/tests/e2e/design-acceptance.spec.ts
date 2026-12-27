import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

// Design acceptance for the v1.0 requirements (docs/Fact-Spreader_Design-Requirements.md).
// The editorial queue is rendered against contract-shaped fixtures, so the test needs no
// live credential or model budget. It checks the seven required widths, the shared shell
// (logo, skip link, navigation and filter toggles), the native confirmation dialog and the
// toast live region, and writes the acceptance captures to docs/screenshots/design/.

const SESSION = {
  user: {
    id: 'usr_editor',
    email: 'editor@test.invalid',
    display_name: 'Editor 1',
    permissions: ['documents:review', 'documents:submit', 'chat:use'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,
  totp_enabled: false,
};

function makeDocument(overrides: Record<string, unknown>) {
  return {
    id: 'doc_1',
    version: 1,
    content_hash: 'hash',
    title: 'Grundlagen des Klimawandels | Umweltbundesamt',
    publisher: 'UBA',
    authors: [],
    publication_date: '2026-01-02',
    url: 'https://example.com/report',
    doi: null,
    dataset_id: null,
    source_quality: 'B',
    source_quality_basis: { grade: 'B' },
    domain_tags: ['climate'],
    language: 'de',
    license: 'CC BY 4.0',
    redistribution: 'metadata_only',
    curator_organization: 'UBA',
    origin_instance_id: 'ins_1',
    origin_document_id: 'doc_1',
    provenance_chain: [],
    content_type: 'text/markdown',
    size_bytes: 1200,
    state: 'ready',
    warnings: [],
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

const READY_DOC = makeDocument({
  id: 'doc_1',
  version: 2,
  title: 'Grundlagen des Klimawandels | Umweltbundesamt',
  publisher: 'UBA',
  state: 'ready',
  source_quality: 'B',
});

const DUPLICATE_DOC = makeDocument({
  id: 'doc_2',
  title: 'Interkulturelles Angebot – Zwei Stunden Frauenschwimmen samstags in Kölner Bad',
  publisher: 'dpa',
  state: 'duplicate',
  source_quality: 'A',
  language: 'de',
  license: null,
  url: 'https://dpa-factchecking.com/germany/261118-99-31689',
  duplicate_of: 'doc_3',
  warnings: [
    { code: 'duplicate_suspected', message: 'A near-duplicate exists in the corpus.' },
    { code: 'single_source', message: 'Only one source supports this submission.' },
  ],
});

const DUPLICATE_TARGET = makeDocument({
  id: 'doc_3',
  title: 'Interkulturelles Angebot – Zwei Stunden Frauenschwimmen samstags in Kölner Bad',
  publisher: 'dpa',
  state: 'indexed',
  source_quality: 'A',
  language: 'de',
  duplicate_of: null,
});

const COUNTS = { ready: 2, warnings: 0, duplicates: 1, approved: 0, indexed: 657, failed: 0 };

async function mockEditorial(page: Page): Promise<string[]> {
  const deleted: string[] = [];
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SESSION) }),
  );
  await page.route('**/api/federation/peers**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":[]}' }),
  );
  await page.route('**/v1/review/queue**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        data: [READY_DOC, DUPLICATE_DOC],
        counts: COUNTS,
        total: 2,
        returned: 2,
        has_more: false,
      }),
    }),
  );
  await page.route('**/v1/review/indexing', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"active":[],"aborted":[]}' }),
  );
  await page.route('**/v1/documents/bulk/actions**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":[]}' }),
  );
  await page.route('**/v1/editor/contradictions**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":[],"counts":{"total":0,"open":0}}' }),
  );
  await page.route('**/v1/editor/gaps**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":[],"counts":{"total":0,"open":0}}' }),
  );
  for (const id of ['doc_1', 'doc_2', 'doc_3']) {
    await page.route(new RegExp(`/v1/documents/${id}/content$`), (route) =>
      route.fulfill({
        status: 200,
        contentType: 'text/markdown',
        body: '# Dokument\n\nDie Preise stiegen schneller als die Einkommen.',
      }),
    );
    await page.route(new RegExp(`/v1/documents/${id}$`), async (route) => {
      if (route.request().method() === 'DELETE') {
        deleted.push(route.request().url());
        await route.fulfill({ status: 204, body: '' });
        return;
      }
      const data = id === 'doc_1' ? READY_DOC : id === 'doc_2' ? DUPLICATE_DOC : DUPLICATE_TARGET;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
    });
  }
  return deleted;
}

/** Open the duplicate from the reference render so the captures show the same state. */
async function openDuplicate(page: Page): Promise<void> {
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await page.getByRole('button', { name: /Interkulturelles Angebot/ }).click();
  await expect(page.locator('.duplicate')).toBeVisible();
}

test('the queue has no horizontal overflow at the seven required widths', async ({ page }) => {
  await mockEditorial(page);
  await openDuplicate(page);
  for (const width of [375, 768, 1024, 1440, 2560, 3840, 11600]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForTimeout(120);
    const geometry = await page.evaluate(() => {
      const shell = document.querySelector('.workspace') as HTMLElement | null;
      const box = shell?.getBoundingClientRect();
      return {
        viewport: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        workspaceLeft: box?.left ?? -1,
        workspaceWidth: box?.width ?? -1,
      };
    });
    expect(geometry.scrollWidth, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(width + 1);
    expect(geometry.workspaceWidth, `workspace wider than 2240px at ${width}px`).toBeLessThanOrEqual(2241);
    if (width >= 2560) {
      expect(geometry.workspaceWidth, `bounded workspace at ${width}px`).toBeLessThanOrEqual(2241);
      expect(Math.abs(geometry.workspaceLeft - (width - geometry.workspaceWidth) / 2)).toBeLessThan(2);
    }
    await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
    await expect(page.locator('.content-column')).toHaveCount(0);
  }
});

test('ordinary pages render in an always centered content column', async ({ page }) => {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ error: { code: 'unauthenticated', message: 'Sign in.' } }),
    }),
  );
  await page.setViewportSize({ width: 2560, height: 900 });
  await page.goto('/login');
  const column = page.locator('.content-column');
  await expect(column).toBeVisible();
  const box = await column.boundingBox();
  if (!box) throw new Error('no bounding box for the content column');
  expect(box.width).toBeLessThanOrEqual(1153);
  expect(Math.abs(box.x - (2560 - box.width) / 2)).toBeLessThan(2);

  // Page content fills the centered column, not only the column being centered.
  await page.route('**/v1/personas**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ data: [{ id: 'factcheck:analyst', label: 'Analyst' }] }),
    }),
  );
  await mockEditorial(page);
  await page.setViewportSize({ width: 2560, height: 900 });
  await page.goto('/chat');
  await expect(page.getByRole('heading', { name: 'Chat with the check' })).toBeVisible();
  const chatColumn = await page.locator('.content-column').boundingBox();
  const composer = await page.locator('.composer').boundingBox();
  if (!chatColumn || !composer) throw new Error('no bounding box for the chat content');
  expect(Math.abs(composer.width - chatColumn.width)).toBeLessThan(2);
  expect(Math.abs(composer.x - chatColumn.x)).toBeLessThan(2);

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();
  const checkColumn = await page.locator('.content-column').boundingBox();
  const checker = await page.locator('.checker').boundingBox();
  if (!checkColumn || !checker) throw new Error('no bounding box for the check content');
  expect(Math.abs(checker.width - checkColumn.width)).toBeLessThan(2);

  // The editorial queue is the documented exception: it fills the bounded workspace.
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await expect(page.locator('.content-column')).toHaveCount(0);
});

test('main headings have 24px of space below them on every page', async ({ page }) => {
  // Regression guard: the base `h1` reset and per-page overrides left main headings with
  // 0px (or a few pixels) of space below them, touching intro text, forms or panels.
  const allPagesSession = {
    user: {
      id: 'usr_admin',
      email: 'admin@test.invalid',
      display_name: 'Admin 1',
      permissions: [
        'documents:review',
        'documents:submit',
        'chat:use',
        'search:use',
        'config:manage',
        'users:manage',
        'usage:read',
        'federation:manage',
      ],
    },
    csrf_token: 'csrf-test',
    totp_setup_required: false,
    totp_enabled: false,
  };

  await page.route('**/*', async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === '/api/auth/session') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(allPagesSession),
      });
      return;
    }
    if (pathname === '/api/setup/status') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ started: true, complete: true, steps: { totp: true } }),
      });
      return;
    }
    if (pathname === '/v1/review/queue') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          data: [],
          counts: { ready: 0, warnings: 0, duplicates: 0, approved: 0, indexed: 0, failed: 0 },
          total: 0,
          returned: 0,
          has_more: false,
        }),
      });
      return;
    }
    if (pathname.startsWith('/v1/') || pathname.startsWith('/api/')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ data: [] }),
      });
      return;
    }
    await route.continue();
  });

  const routes = [
    '/',
    '/archive',
    '/chat',
    '/retrieval',
    '/connect',
    '/submit',
    '/editorial',
    '/login',
    '/totp',
    '/setup',
    '/report/job_spacing',
    '/reports/res_spacing',
    '/settings/api-keys',
    '/admin',
    '/admin/providers',
    '/admin/roles',
    '/admin/users',
    '/admin/usage',
    '/admin/settings',
    '/admin/audit',
    '/admin/curation',
    '/admin/reindex',
    '/admin/federation',
  ];

  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const wrongGaps: string[] = [];
    for (const route of routes) {
      await page.goto(route);
      const heading = page.locator('main h1').first();
      await expect(heading, `${route} renders a visible main heading`).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      const gap = await heading.evaluate((element) => {
        const main = element.closest('main') ?? document.body;
        const bottom = element.getBoundingClientRect().bottom;
        let nearest = Number.POSITIVE_INFINITY;
        for (const next of main.querySelectorAll<HTMLElement>('*')) {
          if (next.contains(element) || element.contains(next)) continue;
          const style = getComputedStyle(next);
          if (
            style.display === 'none' ||
            style.visibility === 'hidden' ||
            style.position === 'fixed' ||
            style.position === 'absolute'
          ) {
            continue;
          }
          const box = next.getBoundingClientRect();
          if (box.height === 0 || box.width === 0) continue;
          if (box.top >= bottom - 0.5) nearest = Math.min(nearest, box.top - bottom);
        }
        return nearest;
      });
      if (!(Math.abs(gap - 24) < 0.5)) wrongGaps.push(`${route}: ${gap.toFixed(2)}px`);
    }
    expect(wrongGaps, `main-heading bottom space at ${width}px`).toEqual([]);
  }
});

test('the header carries the logo, the skip link and the navigation toggle', async ({ page }) => {
  await mockEditorial(page);
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto('/editorial');

  const logo = page.locator('header img.brand-mark');
  await expect(logo).toHaveAttribute('src', /Fact-Spreader_Logo_RGB-Haken\.svg/);
  expect(await logo.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
  const mobileSize = await logo.evaluate((element) => element.getBoundingClientRect().width);
  expect(mobileSize).toBeCloseTo(34, 0);

  // The wordmark uses the human-selected DejaVu Serif Bold (D153).
  await page.evaluate(() => document.fonts.ready);
  expect(await page.evaluate(() => document.fonts.check('700 24px "DejaVu Serif"'))).toBe(true);
  const brandStyle = await page.locator('.brand-name').evaluate((element) => {
    const style = getComputedStyle(element);
    return { family: style.fontFamily, weight: style.fontWeight };
  });
  expect(brandStyle.family.toLowerCase()).toContain('dejavu serif');
  expect(Number(brandStyle.weight)).toBe(700);

  await page.setViewportSize({ width: 768, height: 900 });
  const tabletSize = await logo.evaluate((element) => element.getBoundingClientRect().width);
  expect(tabletSize).toBeCloseTo(42, 0);

  // The skip link is the first Tab stop and leads to the main content.
  await page.setViewportSize({ width: 375, height: 900 });
  await page.keyboard.press('Tab');
  await expect(page.locator('.skip-link')).toBeFocused();

  // Mobile navigation: hidden by default, opened through the toggle.
  const toggle = page.locator('.nav-toggle');
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
});

test('the mobile filters toggle opens and closes the filter panel', async ({ page }) => {
  await mockEditorial(page);
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto('/editorial');
  const toggle = page.getByRole('button', { name: 'Search and filters' });
  const filters = page.locator('#editorial-filters');
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(filters).toBeHidden();
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(filters).toBeVisible();
  await expect(page.getByLabel('Show')).toBeVisible();
  await toggle.click();
  await expect(filters).toBeHidden();
});

test('the filter reset empties the filter fields', async ({ page }) => {
  await mockEditorial(page);
  await page.goto('/editorial');
  const search = page.getByPlaceholder('Title, publisher or URL');
  await search.fill('Klima');
  await page.getByRole('button', { name: 'Reset' }).click();
  await expect(search).toHaveValue('');
  await expect(page.getByLabel('Show')).toHaveValue('');
});

test('the duplicate dialog cancels with Escape and confirms with the delete button', async ({ page }) => {
  const deleted = await mockEditorial(page);
  await openDuplicate(page);

  await page.getByRole('button', { name: 'Delete this duplicate' }).click();
  const dialog = page.locator('dialog.confirm-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Delete submission?' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();

  await page.getByRole('button', { name: 'Delete this duplicate' }).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Document deleted.' })).toBeVisible();
  expect(deleted).toHaveLength(1);
  expect(deleted[0]).toContain('/v1/documents/doc_2');
});

test('the toggles are keyboard operable and the queue passes axe at phone and desktop widths', async ({ page }) => {
  await mockEditorial(page);
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto('/editorial');

  // The navigation and filter toggles are buttons reached by keyboard, not hover-only.
  await page.locator('.nav-toggle').focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.nav-toggle')).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(page.locator('.nav-toggle')).toHaveAttribute('aria-expanded', 'false');

  const filtersToggle = page.getByRole('button', { name: 'Search and filters' });
  await filtersToggle.focus();
  await page.keyboard.press('Enter');
  await expect(filtersToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('#editorial-filters')).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(page.locator('#editorial-filters')).toBeHidden();

  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const axe = await new AxeBuilder({ page }).analyze();
    const serious = axe.violations.filter(
      (violation) => violation.impact === 'serious' || violation.impact === 'critical',
    );
    expect(serious, JSON.stringify(serious.map((violation) => violation.id))).toEqual([]);
  }
});

test('the acceptance captures are written for the design report', async ({ page }) => {
  await mockEditorial(page);
  await openDuplicate(page);
  const out = '../docs/screenshots/design';
  await mkdir(out, { recursive: true });
  // A full-page capture renders the sticky header at the last scroll offset and paints the
  // fixed skip link where the viewport happened to be. Both are capture artefacts, not the
  // design: freeze the header in flow and hide the skip link for the screenshot only.
  await page.addStyleTag({
    content: '.site-header{position:static!important}.skip-link{display:none!important}',
  });
  for (const width of [375, 768, 1024, 1440, 2560, 3840, 11600]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.mouse.move(1, 1);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(150);
    await page.evaluate(async () => {
      await document.fonts.ready;
    });
    await page.screenshot({ path: `${out}/editorial-${width}.png`, fullPage: true, animations: 'disabled' });
  }

  // State captures for the design report: mobile navigation and filters open, the
  // confirmation dialog, and the toast live region.
  await page.setViewportSize({ width: 375, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator('.nav-toggle').click();
  await page.getByRole('button', { name: 'Search and filters' }).click();
  await page.mouse.move(1, 1);
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${out}/editorial-375-menus.png`, fullPage: true, animations: 'disabled' });

  await page.getByRole('button', { name: 'Delete this duplicate' }).click();
  await page.mouse.move(1, 1);
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${out}/editorial-375-dialog.png`, fullPage: false, animations: 'disabled' });
  await page.keyboard.press('Escape');

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.getByRole('button', { name: 'Delete this duplicate' }).click();
  const dialog = page.locator('dialog.confirm-dialog');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Document deleted.' })).toBeVisible();
  await page.screenshot({ path: `${out}/editorial-1440-toast.png`, fullPage: false, animations: 'disabled' });

  // An ordinary page for comparison: the same shell centers its content in the 72 rem
  // column while the editorial queue uses the full workspace.
  await page.route('**/v1/personas**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ data: [{ id: 'factcheck:analyst', label: 'Analyst' }] }),
    }),
  );
  await page.setViewportSize({ width: 2560, height: 1000 });
  await page.mouse.move(1, 1);
  await page.goto('/');
  await page.waitForTimeout(400);
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  await page.screenshot({ path: `${out}/check-2560.png`, fullPage: false, animations: 'disabled' });
});
