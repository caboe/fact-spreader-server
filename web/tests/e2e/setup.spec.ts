import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { capture } from './helpers';

const SESSION = {
  user: {
    id: 'usr_admin',
    email: 'admin@test.invalid',
    display_name: 'Admin',
    permissions: ['config:manage', 'users:manage'],
    direct_index_allowed: false,
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};

type ConfiguredProvider = {
  name: string;
  base_url: string;
  is_local: boolean;
  models: string[];
  has_key?: boolean;
};

type OrganizationSetup = {
  name: string;
  organization: string | null;
  contact: string | null;
  overview_public: boolean;
  monthly_budget_usd: number | null;
  gate_min_quality: string | null;
  direct_index_enabled: boolean;
};

type EmbeddingTest = {
  model: string;
  multilingual: boolean;
  passed: boolean;
  dimension: number | null;
  detail: string;
  tested_at: string;
};

type AssignedModels = {
  chat_model: string;
  embedding_model: string;
  multilingual: boolean;
};

function statusObject() {
  return {
    started: false,
    complete: false,
    setup_token_required: true,
    steps: {
      admin: false,
      totp: false,
      organization: false,
      provider: false,
      models: false,
      moderation: false,
    },
    next_step: 'admin' as string | null,
    instance: null,
    embedding_dim: 1024,
    chat_provider: null as ConfiguredProvider | null,
    embedding_provider: null as ConfiguredProvider | null,
    organization_setup: null as OrganizationSetup | null,
    assigned_models: null as AssignedModels | null,
    embedding_test: null as EmbeddingTest | null,
  };
}

interface SetupMock {
  status: ReturnType<typeof statusObject>;
  completed: boolean;
  signedIn: boolean;
}

async function mockSetup(
  page: Page,
  signedIn: boolean,
  permissions: string[] = SESSION.user.permissions,
): Promise<SetupMock> {
  const state: SetupMock = { status: statusObject(), completed: false, signedIn };
  await page.route('**/api/auth/login', (route) => {
    // A successful sign-in turns the session on for the rest of the test.
    state.signedIn = true;
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...SESSION, permissions }),
    });
  });
  await page.route('**/api/auth/session', (route) => {
    if (state.signedIn) {
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...SESSION, user: { ...SESSION.user, permissions } }),
      });
    } else {
      route.fulfill({ status: 401, contentType: 'application/json', body: '{}' });
    }
  });
  await page.route('**/api/setup/status', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.status) }),
  );
  await page.route('**/api/setup/admin', async (route) => {
    state.status.steps.admin = true;
    state.status.next_step = 'totp';
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        user_id: 'usr_new',
        email: 'admin@test.invalid',
        totp_secret: 'JBSWY3DPEHPK3PXP',
        provisioning_uri: 'otpauth://totp/Fact%20Spreader:admin@test.invalid?secret=JBSWY3DPEHPK3PXP',
      }),
    });
  });
  await page.route('**/api/setup/admin/totp', async (route) => {
    state.status.steps.totp = true;
    state.status.next_step = 'organization';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ recovery_codes: ['fc-rec-one', 'fc-rec-two'] }),
    });
  });
  await page.route('**/api/setup/organization', async (route) => {
    const body = route.request().postDataJSON() as {
      name: string;
      organization?: string;
      contact?: string;
      overview_public?: boolean;
      monthly_budget_usd?: number;
      gate_min_quality?: string;
      direct_index_enabled?: boolean;
    };
    state.status.organization_setup = {
      name: body.name,
      organization: body.organization ?? null,
      contact: body.contact ?? null,
      overview_public: body.overview_public ?? false,
      monthly_budget_usd: body.monthly_budget_usd ?? null,
      gate_min_quality: body.gate_min_quality ?? null,
      direct_index_enabled: body.direct_index_enabled ?? false,
    };
    state.status.steps.organization = true;
    state.status.next_step = 'provider';
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.status) });
  });
  const testedUses = new Set<string>();
  await page.route('**/api/setup/provider', async (route) => {
    const body = route.request().postDataJSON() as {
      name: string;
      base_url: string;
      api_key?: string;
      is_local?: boolean;
      use?: 'chat' | 'embedding';
    };
    const use = body.use ?? 'chat';
    const models = use === 'chat' ? ['deepseek-flash', 'deepseek-reasoner'] : ['bge-m3'];
    testedUses.add(use);
    // A test without a new key keeps the stored one, as on the server.
    const previous = use === 'chat' ? state.status.chat_provider : state.status.embedding_provider;
    const configured = {
      name: body.name,
      base_url: body.base_url,
      is_local: body.is_local ?? false,
      models,
      has_key: Boolean(body.api_key) || Boolean(previous?.has_key),
    };
    if (use === 'chat') state.status.chat_provider = configured;
    else state.status.embedding_provider = configured;
    // A new embedding endpoint invalidates the earlier embedding test, as on the server.
    if (use === 'embedding') state.status.embedding_test = null;
    // Both uses must answer before the step closes; one provider may serve both.
    state.status.steps.provider = testedUses.has('chat') && testedUses.has('embedding');
    // A provider test invalidates the assignment and the moderation test.
    state.status.steps.models = false;
    state.status.steps.moderation = false;
    state.status.assigned_models = null;
    state.status.next_step = state.status.steps.provider ? 'models' : 'provider';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ provider_id: 'prv_new', models, tested_at: '2026-11-17T10:00:00Z' }),
    });
  });
  await page.route('**/api/setup/embedding-test', async (route) => {
    const body = route.request().postDataJSON() as { model: string; multilingual?: boolean };
    // "wrong-dim" answers with a vector of another length, as a real endpoint might.
    const passed = body.model !== 'wrong-dim';
    state.status.embedding_test = {
      model: body.model,
      multilingual: body.multilingual ?? true,
      passed,
      dimension: passed ? 1024 : 768,
      detail: passed ? 'dimension:1024' : 'dimension_mismatch:768:expected:1024',
      tested_at: '2026-11-17T10:00:00Z',
    };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(state.status.embedding_test),
    });
  });
  await page.route('**/api/setup/models', async (route) => {
    const body = route.request().postDataJSON() as {
      chat_model: string;
      embedding_model: string;
      multilingual?: boolean;
    };
    state.status.assigned_models = {
      chat_model: body.chat_model,
      embedding_model: body.embedding_model,
      multilingual: body.multilingual ?? true,
    };
    state.status.steps.models = true;
    // Re-assigning models makes the moderation result stale on the server.
    state.status.steps.moderation = false;
    state.status.next_step = 'moderation';
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ aliases: ['fs-chat'], chat_model: 'deepseek-flash', embedding_model: 'bge-m3' }),
    });
  });
  await page.route('**/api/setup/moderation-test', async (route) => {
    state.status.steps.moderation = true;
    state.status.next_step = null;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ backend: 'deepseek-flash', flagged: false, categories: [] }),
    });
  });
  await page.route('**/api/setup/complete', async (route) => {
    state.completed = true;
    state.status.complete = true;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ complete: true, instance_id: 'inst_new' }),
    });
  });
  return state;
}

test('the wizard creates the admin, shows the TOTP secret and recovery codes', async ({ page }) => {
  await mockSetup(page, false);
  await page.goto('/setup');
  await expect(page.getByRole('heading', { name: 'Set up Fact Spreader' })).toBeVisible();
  await page.getByLabel('Setup token').fill('setup-token');
  await page.getByLabel('Email').fill('admin@test.invalid');
  await page.getByLabel('Password').fill('Correct-horse-2026!');
  await page.getByLabel('Display name').fill('Admin');
  await page.getByRole('button', { name: 'Create administrator' }).click();
  await expect(page.getByText('JBSWY3DPEHPK3PXP', { exact: true })).toBeVisible();
  await page.getByLabel('Authenticator code').fill('123456');
  await page.getByRole('button', { name: 'Confirm TOTP' }).click();
  await expect(page.getByText('fc-rec-one')).toBeVisible();
  await expect(page.getByText('fc-rec-two')).toBeVisible();
});

test('the remaining wizard steps run to completion', async ({ page }) => {
  const state = await mockSetup(page, true);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/setup');
  await page.getByLabel('Instance name').fill('Fact Spreader Test');
  await page.getByLabel('Organization').fill('Test Org');
  await page.getByLabel('Monthly budget (USD)').fill('15');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByLabel('Provider name')).toBeVisible();

  await page.getByLabel('Provider name').fill('deepseek');
  await page.getByLabel('Base URL').fill('https://api.deepseek.com/v1');
  await page.getByLabel('API key').fill('sk-test');
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByRole('status').filter({ hasText: '2 models answered.' })).toBeVisible();

  // A chat endpoint alone does not close the step: the corpus needs an embedding
  // endpoint too, and the form points at that use for the second test.
  await expect(page.getByLabel('Chat model')).toHaveCount(0);
  await expect(page.getByLabel('Use for')).toHaveValue('embedding');
  await page.getByLabel('Provider name').fill('ollama-local');
  await page.getByLabel('Base URL').fill('http://host.docker.internal:11434/v1');
  await page.getByLabel('Local provider (Ollama)').check();
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByRole('status').filter({ hasText: '1 models answered.' })).toBeVisible();

  // The models step offers the ids each provider listed, even after the reload that
  // follows the test, and the fixed dimension is prefilled instead of blank.
  await expect(page.locator('#setup-chat-models option')).toHaveCount(2);
  await expect(page.locator('#setup-embedding-models option')).toHaveCount(1);
  // Chat models are never offered as embedding candidates (D139).
  await expect(page.locator('#setup-embedding-models option[value="deepseek-flash"]')).toHaveCount(0);
  await page.getByLabel('Chat model').fill('deepseek-flash');
  await page.getByLabel('Embedding model').fill('bge-m3');
  await expect(page.getByLabel('Embedding dimensions')).toHaveValue('1024');
  await expect(page.getByLabel('Embedding dimensions')).not.toBeEditable();
  // Saving needs a passing embedding test for this exact model.
  await expect(page.getByRole('button', { name: 'Save' })).toBeDisabled();
  await page.getByRole('button', { name: 'Test embedding' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Embedding works: 1024 dimensions.' })).toBeVisible();
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('button', { name: 'Run moderation test' })).toBeVisible();

  // Completed steps can be reopened before setup completes, with the saved values
  // prefilled; re-saving the model assignment reopens the moderation test.
  await page.getByRole('button', { name: /^Organization/ }).click();
  await expect(page.getByLabel('Instance name')).toHaveValue('Fact Spreader Test');
  await expect(page.getByLabel('Monthly budget (USD)')).toHaveValue('15');
  await page.getByRole('button', { name: /^Models/ }).click();
  await expect(page.getByLabel('Chat model')).toHaveValue('deepseek-flash');
  await expect(page.getByLabel('Embedding model')).toHaveValue('bge-m3');
  await page.getByRole('button', { name: 'Back to Provider' }).click();
  await expect(page.getByLabel('Provider name')).toBeVisible();
  await expect(page.getByText('ollama-local')).toBeVisible();
  await page.getByRole('button', { name: /^Models/ }).click();
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('button', { name: 'Run moderation test' })).toBeVisible();

  await page.getByRole('button', { name: 'Run moderation test' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Moderation passed.' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Complete setup' })).toBeVisible();
  await page.getByRole('button', { name: 'Complete setup' }).click();
  await expect.poll(() => state.completed).toBe(true);

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('the organization step offers B by default and sends the chosen gate minimum', async ({
  page,
}) => {
  const state = await mockSetup(page, true);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/setup');

  const wellGraded = page.getByRole('radio', { name: 'Only well-graded sources (B)' });
  const everyDocument = page.getByRole('radio', { name: 'Every document I approve (D)' });
  const directIndex = page.getByLabel(
    'Allow trusted accounts to index documents directly',
  );
  await expect(page.getByText('Which documents may settle a verdict?')).toBeVisible();
  await expect(wellGraded).toBeChecked();
  await expect(everyDocument).not.toBeChecked();
  await expect(directIndex).not.toBeChecked();

  // Choosing D sends the value with the rest of the organization step.
  await page.getByLabel('Instance name').fill('Fact Spreader Test');
  await everyDocument.check();
  await directIndex.check();
  await expect(page.getByText(/without editorial review/)).toBeVisible();
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByLabel('Provider name')).toBeVisible();
  expect(state.status.organization_setup?.gate_min_quality).toBe('D');
  expect(state.status.organization_setup?.direct_index_enabled).toBe(true);

  // Going back to the finished step shows the saved choices again.
  await page.getByRole('button', { name: /^Organization/ }).click();
  await expect(everyDocument).toBeChecked();
  await expect(wellGraded).not.toBeChecked();
  await expect(directIndex).toBeChecked();
});

test('a signed-in user without config:manage sees no setup content', async ({ page }) => {
  const state = await mockSetup(page, true, ['claims:submit']);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/setup');
  await expect(page.getByRole('heading', { name: 'Set up Fact Spreader' })).toHaveCount(0);
  await expect(page.getByLabel('Instance name')).toHaveCount(0);
});

test('a signed-out visitor is sent to login once the first admin can sign in', async ({ page }) => {
  const state = await mockSetup(page, false);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/setup');
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole('heading', { name: 'Set up Fact Spreader' })).toHaveCount(0);
});

test('the token-gated TOTP step stays reachable before the first admin can sign in', async ({
  page,
}) => {
  const state = await mockSetup(page, false);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.next_step = 'totp';
  await page.goto('/setup');
  await expect(page.getByRole('heading', { name: 'Set up Fact Spreader' })).toBeVisible();
  await expect(page.getByLabel('Authenticator code')).toBeVisible();
});

test('the setup screen has wide and narrow captures', async ({ page }) => {
  const state = await mockSetup(page, true);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/setup');
  await expect(page.getByRole('heading', { name: 'Set up Fact Spreader' })).toBeVisible();
  await capture(page, 'setup', '../docs/screenshots/phase-8');
});

test('an administrator on an unfinished instance is sent back to the wizard from any page', async ({
  page,
}) => {
  const state = await mockSetup(page, true);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/archive');
  await expect(page).toHaveURL(/\/setup$/);
  await expect(page.getByLabel('Instance name')).toBeVisible();
});

test('signing in on an unfinished instance continues in the wizard, not the app', async ({
  page,
}) => {
  const state = await mockSetup(page, false);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.next_step = 'organization';
  await page.goto('/login');
  await page.getByLabel('Email').fill('admin@test.invalid');
  await page.getByLabel('Password').fill('correct-horse-battery-9');
  await page.getByLabel(/TOTP code/).fill('123456');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/setup$/);
  await expect(page.getByLabel('Instance name')).toBeVisible();
});

test('going back keeps the saved provider, the key stays optional and the pills move between steps', async ({
  page,
}) => {
  const state = await mockSetup(page, true);
  state.status.started = true;
  state.status.steps.admin = true;
  state.status.steps.totp = true;
  state.status.steps.organization = true;
  state.status.next_step = 'provider';
  await page.goto('/setup');

  await page.getByLabel('Provider name').fill('deepseek');
  await page.getByLabel('Base URL').fill('https://api.deepseek.com/v1');
  await page.getByLabel('API key').fill('sk-test');
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByRole('status').filter({ hasText: '2 models answered.' })).toBeVisible();

  await page.getByLabel('Provider name').fill('ollama-local');
  await page.getByLabel('Base URL').fill('http://host.docker.internal:11434/v1');
  await page.getByLabel('Local provider (Ollama)').check();
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByRole('status').filter({ hasText: '1 models answered.' })).toBeVisible();

  // Both providers are stored and the models step is open. Going back shows the saved
  // provider again, and the stored key is not asked for a second time.
  await page.getByRole('button', { name: 'Back to Provider' }).click();
  await page.getByLabel('Use for').selectOption('chat');
  await expect(page.getByLabel('Provider name')).toHaveValue('deepseek');
  await expect(page.getByLabel('Base URL')).toHaveValue('https://api.deepseek.com/v1');
  await expect(page.getByLabel('API key')).toHaveValue('');
  await expect(page.getByLabel('API key')).toHaveAttribute(
    'placeholder',
    'A key is stored. Leave this empty to keep it.',
  );
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByRole('status').filter({ hasText: '2 models answered.' })).toBeVisible();

  // The pills reach every finished step and the next open one.
  await page.getByRole('button', { name: /^Organization/ }).click();
  await expect(page.getByLabel('Instance name')).toBeVisible();
  await page.getByRole('button', { name: /^Models/ }).click();
  await expect(page.getByLabel('Embedding model')).toBeVisible();
});
