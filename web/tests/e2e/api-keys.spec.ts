import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

const SESSION = {
  user: {
    id: 'usr_member',
    email: 'member@test.invalid',
    display_name: 'Member',
    permissions: ['chat:use', 'claims:submit', 'search:use', 'devices:manage'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};

function key(overrides: Record<string, unknown> = {}) {
  return {
    id: 'key_1',
    name: 'Old key',
    key_prefix: 'fc_live_old',
    permissions: ['claims:submit'],
    requests_per_day: null,
    text_chars: null,
    max_file_bytes: null,
    max_batch_files: null,
    llm_budget_usd: null,
    spent_usd: 0,
    remaining_usd: null,
    created_at: '2026-11-20T10:00:00Z',
    last_used_at: null,
    expires_at: null,
    revoked_at: null,
    ...overrides,
  };
}

test('a member creates a key once and revokes it', async ({ page }) => {
  let keys = [key()];
  const deleted: string[] = [];
  let createdBody = '';
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SESSION) }),
  );
  await page.route('**/api/api-keys', async (route) => {
    if (route.request().method() === 'POST') {
      createdBody = route.request().postData() ?? '';
      const created = key({
        id: 'key_2',
        name: 'CI key',
        key_prefix: 'fc_live_new',
        requests_per_day: 25,
        llm_budget_usd: 2.5,
        spent_usd: 0.5,
        remaining_usd: 2,
      });
      keys = [created, ...keys];
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({ key: created, token: 'fc_live_new_full_secret' }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(keys),
    });
  });
  await page.route(/\/api\/api-keys\/[^/]+$/, async (route) => {
    deleted.push(route.request().url());
    keys = keys.filter((item) => !route.request().url().endsWith(item.id));
    await route.fulfill({ status: 204 });
  });

  await page.goto('/settings/api-keys');
  await expect(page.getByRole('heading', { name: 'API keys' })).toBeVisible();
  await expect(page.getByText('Old key')).toBeVisible();

  await page.getByLabel('Name').fill('CI key');
  await page.getByText('Limits', { exact: true }).click();
  await page.getByLabel('Requests per day').fill('25');
  await page.getByLabel('Monthly LLM budget (USD)').fill('2.5');
  await page.getByRole('button', { name: 'Create key' }).click();

  await expect(page.getByText('fc_live_new_full_secret')).toBeVisible();
  await expect(page.getByText('Copy this key now')).toBeVisible();
  await expect(page.getByText('CI key')).toBeVisible();
  const payload = JSON.parse(createdBody) as {
    name: string;
    permissions: string[];
    requests_per_day: number;
    llm_budget_usd: number;
  };
  expect(payload).toMatchObject({
    name: 'CI key',
    permissions: ['claims:submit'],
    requests_per_day: 25,
    llm_budget_usd: 2.5,
  });

  page.on('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: 'Revoke' }).last().click();
  await expect(page.getByText('API key revoked.')).toBeVisible();
  expect(deleted).toHaveLength(1);
});

test('the API key page has no serious accessibility violations', async ({ page }) => {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SESSION) }),
  );
  await page.route('**/api/api-keys', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([key()]),
    }),
  );
  await page.goto('/settings/api-keys');
  await expect(page.getByRole('heading', { name: 'API keys' })).toBeVisible();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});
