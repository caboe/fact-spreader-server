import { expect, test, type Locator, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { totp } from './totp';

// Handbook screenshots for `handbook/content/`. Every image is a Playwright capture of the
// running app, not a mockup; the UI is the one users see.
//
// They are written to `handbook/content/assets/` (committed with the pages) and the
// handbook references them with page-relative paths, so the same tree works in the site
// build, the bundled instance handbook and a Markdown preview.
//
// The captures are deliberately narrow (800 CSS px, the width of the handbook text
// column) and use a 2x device scale, so text in the handbook is the size it is in the app.
// Only the light theme is captured: the pages are read as content, not as a theme demo.
//
// Credentials: a TOTP-enabled editor account, because the editorial queue is one of the
// screens (FS_E2E_EDITOR_EMAIL / FS_E2E_EDITOR_PASSWORD / FS_E2E_EDITOR_TOTP). The report
// screens additionally need FS_E2E_REPORT_JOB, the job id of a completed check with a
// persona narrative; without it, a run refreshes the other images and spends no model
// budget.
test.use({
  viewport: { width: 800, height: 1000 },
  deviceScaleFactor: 2,
  colorScheme: 'light',
});

const OUT = '../handbook/content/assets';

const editorEmail = process.env.FS_E2E_EDITOR_EMAIL ?? '';
const editorPassword = process.env.FS_E2E_EDITOR_PASSWORD ?? '';
const editorSecret = process.env.FS_E2E_EDITOR_TOTP ?? '';
const reportJob = process.env.FS_E2E_REPORT_JOB ?? '';
const hasEditor = Boolean(editorEmail && editorPassword);

// The example claim is the one the report screenshots show, so the check form and the
// report read as one example.
const exampleClaim = 'Human activities are the main cause of climate change.';

test.beforeAll(async () => {
  await mkdir(OUT, { recursive: true });
});

/** Wait for webfonts, drop the focus ring, and let the layout settle before a capture. */
async function settle(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await document.fonts.ready;
    (document.activeElement as HTMLElement | null)?.blur();
  });
  await page.waitForTimeout(150);
}

/** Capture one element exactly as it appears. */
async function captureElement(page: Page, name: string, locator: Locator): Promise<void> {
  await locator.scrollIntoViewIfNeeded();
  await settle(page);
  await locator.screenshot({ path: `${OUT}/${name}.png`, animations: 'disabled' });
}

/**
 * Capture the top of a tall element. Evidence cards contain whole source passages and are
 * taller than the handbook page should show, so the capture stops after `height` px. The
 * element is scrolled below the sticky app header first, because the clip rectangle is in
 * viewport coordinates.
 */
async function captureElementTop(
  page: Page,
  name: string,
  locator: Locator,
  height: number,
): Promise<void> {
  await locator.scrollIntoViewIfNeeded();
  const header = await page.locator('header').first().boundingBox();
  // The header is sticky and taller than one row at this viewport width, so keep the
  // element clear of it; otherwise the capture starts underneath the header.
  const offset = Math.round((header?.height ?? 0) + 24);
  const initial = await locator.boundingBox();
  if (!initial) throw new Error(`no bounding box for ${name}`);
  await page.evaluate((delta) => window.scrollBy(0, delta), Math.round(initial.y - offset));
  await page.waitForTimeout(150);
  const box = await locator.boundingBox();
  if (!box) throw new Error(`no bounding box for ${name}`);
  await page.screenshot({
    path: `${OUT}/${name}.png`,
    animations: 'disabled',
    clip: { x: box.x, y: box.y, width: box.width, height: Math.min(height, box.height) },
  });
}

async function signInEditor(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByLabel('Email').fill(editorEmail);
  await page.getByLabel('Password').fill(editorPassword);
  const submit = page.getByRole('button', { name: 'Sign in' });

  // TOTP codes are single-use for a 30 second step (audit finding M2), so a second
  // screenshot run inside the same step would be rejected. Retry once in the next step.
  for (let attempt = 0; attempt < 2; attempt += 1) {
    if (editorSecret) {
      await page.getByLabel(/TOTP/).fill(totp(editorSecret));
    }
    await submit.click();
    const signedIn = await Promise.race([
      page
        .getByRole('heading', { name: 'Check a claim' })
        .waitFor({ state: 'visible', timeout: 20_000 })
        .then(() => true),
      page
        .getByRole('alert')
        .waitFor({ state: 'visible', timeout: 20_000 })
        .then(() => false),
    ]).catch(() => false);
    if (signedIn) return;
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  }
  throw new Error('editor sign-in failed');
}

test('the handbook screens are captured', async ({ page }) => {
  test.skip(!hasEditor, 'FS_E2E_EDITOR_EMAIL/FS_E2E_EDITOR_PASSWORD are not set');
  await page.addInitScript(() => localStorage.setItem('fs-lang', 'en'));

  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await captureElement(page, 'sign-in', page.locator('section.card'));

  // One sign-in for the whole set: signing in again inside the same TOTP step would be
  // rejected as a replayed code.
  await signInEditor(page);

  await page.locator('textarea').first().fill(exampleClaim);
  await page.locator('select').first().selectOption({ label: 'Analyst' });
  await captureElement(page, 'check-form', page.locator('form.checker'));

  if (reportJob) {
    await page.goto(`/report/${reportJob}`);
    await expect(page.getByRole('heading', { name: 'Report', level: 1 })).toBeVisible();
    await expect(page.locator('#verdict-heading')).not.toBeEmpty();

    await captureElement(page, 'report-verdict', page.locator('article.report > header.verdict'));
    await captureElement(
      page,
      'report-statement',
      page.locator('article.report .statement').first(),
    );
    await captureElement(page, 'report-narrative', page.locator('article.report .narrative').first());
    const evidence = page
      .locator('article.report section')
      .filter({ has: page.locator('#evidence-heading') });
    await captureElementTop(page, 'report-evidence', evidence.locator('.evidence li').first(), 270);
  } else {
    test.info().annotations.push({
      type: 'note',
      description: 'report screens skipped: FS_E2E_REPORT_JOB is not set',
    });
  }

  await page.goto('/settings/api-keys');
  await expect(page.getByRole('heading', { name: 'API keys', level: 1 })).toBeVisible();
  await page.getByLabel('Name').fill('CI import script');
  await page.getByRole('checkbox', { name: 'claims:submit' }).check();
  await captureElement(page, 'api-key-create', page.locator('section.panel').first());

  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue', level: 1 })).toBeVisible();
  await expect(page.getByText('Indexing progress', { exact: true })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await settle(page);
  // The editorial page title is deliberately narrow (max-width 10ch), so the clip takes
  // its horizontal extent from the page grid, not from the heading.
  const top = await page.getByRole('heading', { level: 1 }).boundingBox();
  const pageColumn = await page.locator('.editorial-grid').boundingBox();
  const filters = await page.locator('form.filters').boundingBox();
  if (!top || !pageColumn || !filters) throw new Error('no bounding box for the editorial queue');
  await page.screenshot({
    path: `${OUT}/editorial-overview.png`,
    animations: 'disabled',
    clip: {
      x: pageColumn.x,
      y: top.y,
      width: pageColumn.width,
      height: Math.round(filters.y + filters.height + 16 - top.y),
    },
  });
});
