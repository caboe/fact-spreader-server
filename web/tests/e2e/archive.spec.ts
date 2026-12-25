import { expect, test } from '@playwright/test';
import { capture, hasCredentials, signIn } from './helpers';

test.describe.configure({ mode: 'serial' });

test('the archive applies optional UTC date bounds and rejects a reversed range', async ({ page }) => {
  const rawEntries: [string, string, string][] = [
    ['fc_before', 'Before range', '2026-02-01T23:59:59Z'],
    ['fc_start', 'Range starts here', '2026-02-02T00:00:00Z'],
    ['fc_middle', 'February middle', '2026-02-03T12:00:00Z'],
    ['fc_end', 'Range ends here', '2026-02-04T23:59:59.999999Z'],
    ['fc_after', 'After range', '2026-02-05T00:00:00Z'],
  ];
  const entries = rawEntries.map(([result_id, claim_text, created_at]) => ({
    result_id,
    claim_text,
    overall_verdict: 'true',
    language: 'en',
    created_at,
    preliminary: false,
    has_contradiction: false,
  }));
  const requests: URL[] = [];
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        user: {
          id: 'usr_archive',
          email: 'archive@test.invalid',
          display_name: 'Archive viewer',
          permissions: [],
        },
        csrf_token: 'csrf-test',
        totp_setup_required: false,
        totp_enabled: false,
      }),
    }),
  );
  await page.route('**/v1/claims**', async (route) => {
    const url = new URL(route.request().url());
    requests.push(url);
    const from = url.searchParams.get('from');
    const to = url.searchParams.get('to');
    const data = entries.filter((entry) => {
      const day = entry.created_at.slice(0, 10);
      return (!from || day >= from) && (!to || day <= to);
    });
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ data, next_cursor: null }),
    });
  });

  await page.goto('/archive');
  await expect(page.getByRole('heading', { name: 'Archive' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'After range' })).toBeVisible();
  const after = page.locator('time[title="2026-02-05T00:00:00.000Z"]');
  await expect(after).toContainText('UTC');

  const from = page.getByLabel('From (optional)');
  const to = page.getByLabel('To (optional)');
  await from.fill('2026-02-02');
  await to.fill('2026-02-04');
  await page.getByRole('button', { name: 'Search checked claims' }).click();
  await expect(page.getByRole('link', { name: 'Range starts here' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'February middle' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Range ends here' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Before range' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'After range' })).toHaveCount(0);
  await expect.poll(() => requests.at(-1)?.searchParams.get('from')).toBe('2026-02-02');
  await expect.poll(() => requests.at(-1)?.searchParams.get('to')).toBe('2026-02-04');

  await from.fill('');
  await to.fill('2026-02-02');
  await page.getByRole('button', { name: 'Search checked claims' }).click();
  await expect(page.getByRole('link', { name: 'Before range' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Range starts here' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'February middle' })).toHaveCount(0);
  await expect.poll(() => requests.at(-1)?.searchParams.get('from')).toBeNull();

  const requestCount = requests.length;
  await from.fill('2026-02-05');
  await to.fill('2026-02-04');
  await page.getByRole('button', { name: 'Search checked claims' }).click();
  await expect(page.getByRole('alert')).toContainText(
    'The end date must not be before the start date.',
  );
  await expect(from).toHaveAttribute('aria-invalid', 'true');
  await page.waitForTimeout(100);
  expect(requests).toHaveLength(requestCount);

  await page.setViewportSize({ width: 375, height: 900 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBe(true);
  for (const input of [from, to]) {
    const box = await input.boundingBox();
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(box?.width ?? 0).toBeGreaterThanOrEqual(44);
  }
});

test('the archive finds a checked claim and accepts feedback', async ({ page }) => {
  test.skip(!hasCredentials, 'FS_E2E_EMAIL/FS_E2E_PASSWORD are not set');
  await signIn(page);
  await page.goto('/archive');
  // Search the whole archive: this account may not own the earlier checks.
  const mine = page.getByRole('checkbox');
  if (await mine.isChecked()) await mine.uncheck();
  await page.getByRole('searchbox').fill('Berlin');
  await page.getByRole('button', { name: 'Search checked claims' }).click();
  const entry = page.getByRole('link', { name: /Berlin Wall/ }).first();
  await expect(entry).toBeVisible();
  await capture(page, 'archive');
  await entry.click();
  await expect(page.getByRole('heading', { name: 'Version' })).toBeVisible();
  await page.getByRole('button', { name: 'helpful', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('helpful');
  await capture(page, 'claim');
});
