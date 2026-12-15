import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { capture } from './helpers';

// The admin UI is exercised with contract-shaped fixtures so the test needs no TOTP
// credential and spends no model budget. The endpoints themselves have integration tests.
const ROLE_TEMPLATES: Record<string, string[]> = {
  admin: [
    'chat:use',
    'claims:submit',
    'claims:recheck',
    'search:use',
    'documents:submit',
    'documents:review',
    'quality:read',
    'config:manage',
    'methodology:manage',
    'users:manage',
    'federation:manage',
    'usage:read',
    'devices:manage',
  ],
  editor: [
    'chat:use',
    'claims:submit',
    'claims:recheck',
    'search:use',
    'documents:submit',
    'documents:review',
    'quality:read',
  ],
  researcher: ['chat:use', 'claims:submit', 'search:use'],
  user: ['chat:use', 'claims:submit', 'search:use'],
};

const PERMISSION_NAMES = ROLE_TEMPLATES.admin ?? [];
const TOTP_PERMISSIONS = new Set([
  'config:manage',
  'methodology:manage',
  'users:manage',
  'documents:review',
  'quality:read',
  'federation:manage',
  'devices:manage',
]);
const PERMISSIONS = {
  data: PERMISSION_NAMES.map((name) => ({
    name,
    roles: ['admin', 'editor', 'researcher', 'user'].filter((role) =>
      (ROLE_TEMPLATES[role] ?? []).includes(name),
    ),
    totp_required: TOTP_PERMISSIONS.has(name),
  })),
};

const SESSION = {
  user: {
    id: 'usr_test',
    email: 'operator@test.invalid',
    display_name: 'Operator',
    permissions: [...PERMISSION_NAMES],
    direct_index_allowed: false,
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};
let sessionState = { ...SESSION, user: { ...SESSION.user } };
let lastUserPatch: { id: string; body: Record<string, unknown> } | null = null;
let userPatchError = '';

const PROVIDERS = [
  {
    id: 'prv_1',
    name: 'deepseek',
    base_url: 'https://api.deepseek.com/v1',
    is_local: false,
    enabled: true,
    has_key: true,
    created_at: '2026-11-17T00:00:00Z',
  },
];
let providersState = PROVIDERS.map((provider) => ({ ...provider }));
let providerPosts: Record<string, unknown>[] = [];
let providerDeletes: string[] = [];

const MODELS = [
  {
    id: 'mdl_1',
    provider_id: 'prv_1',
    model_name: 'deepseek-flash',
    gateway_alias: null,
    source_model_id: null,
    capabilities: ['chat', 'structured_output'],
    tested_capabilities: ['chat', 'structured_output'],
    context_window: 128000,
    embedding_dim: null,
    multilingual: false,
    is_local: false,
    enabled: true,
    input_cost_per_mtok: 0.3,
    output_cost_per_mtok: 0.5,
    created_at: '2026-11-17T00:00:00Z',
  },
  {
    id: 'mdl_2',
    provider_id: 'prv_1',
    model_name: 'bge-m3',
    gateway_alias: null,
    source_model_id: null,
    capabilities: ['embedding'],
    tested_capabilities: ['embedding'],
    context_window: 8192,
    embedding_dim: 1024,
    multilingual: true,
    is_local: true,
    enabled: true,
    input_cost_per_mtok: 0,
    output_cost_per_mtok: 0,
    created_at: '2026-11-17T00:00:00Z',
  },
];

const ROLES = [
  {
    alias: 'fs-extract',
    label: 'extraction',
    required_capabilities: ['chat', 'structured_output'],
    min_context: 8192,
    multilingual: false,
    embedding_dim: null,
    model: MODELS[0],
    suitable: true,
    reasons: [],
  },
  {
    alias: 'fs-audit',
    label: 'audit',
    required_capabilities: ['chat', 'structured_output'],
    min_context: 8192,
    multilingual: true,
    embedding_dim: null,
    model: MODELS[0],
    suitable: false,
    reasons: ['not_multilingual'],
  },
  {
    alias: 'fs-embedding',
    label: 'corpus embeddings',
    required_capabilities: ['embedding'],
    min_context: null,
    multilingual: true,
    embedding_dim: 1024,
    model: null,
    suitable: false,
    reasons: ['capability_not_tested:embedding'],
  },
];

const USERS = {
  data: [
    {
      id: 'usr_test',
      email: 'operator@test.invalid',
      display_name: 'Operator',
      roles: ['admin'],
      permissions: [],
      effective_permissions: ['config:manage', 'users:manage', 'usage:read'],
      denied_permissions: [],
      requests_per_day: 500,
      text_chars: 20000,
      max_file_bytes: 20000000,
      max_batch_files: 100,
      llm_budget_usd: 15,
      is_active: true,
      totp_enabled: true,
      direct_index_allowed: false,
      direct_index_allowed_by: null,
      direct_index_allowed_at: null,
    },
    {
      id: 'usr_editor',
      email: 'editor@test.invalid',
      display_name: 'Editor',
      roles: ['editor', 'researcher'],
      permissions: ['documents:submit'],
      effective_permissions: [
        'chat:use',
        'claims:recheck',
        'claims:submit',
        'documents:review',
        'documents:submit',
        'quality:read',
      ],
      denied_permissions: ['search:use'],
      requests_per_day: 250,
      text_chars: 10000,
      max_file_bytes: 10000000,
      max_batch_files: 50,
      llm_budget_usd: 5,
      is_active: true,
      totp_enabled: true,
      direct_index_allowed: false,
      direct_index_allowed_by: null,
      direct_index_allowed_at: null,
    },
    {
      id: 'usr_user',
      email: 'reader@test.invalid',
      display_name: 'Reader',
      roles: ['user'],
      permissions: [],
      effective_permissions: ['chat:use', 'claims:submit', 'search:use'],
      denied_permissions: [],
      requests_per_day: 100,
      text_chars: 5000,
      max_file_bytes: 5000000,
      max_batch_files: 10,
      llm_budget_usd: 1,
      is_active: true,
      totp_enabled: false,
      direct_index_allowed: false,
      direct_index_allowed_by: null,
      direct_index_allowed_at: null,
    },
  ],
};

const INSTANCE_BUDGET = { monthly_budget_usd: 15, spent_usd: 1.25, remaining_usd: 13.75 };

const OPS = {
  active_indexing: 1,
  aborted_indexing: 2,
  budget_remaining_usd: 4.44,
  budget_low: true,
};

const AUDIT = {
  items: [
    {
      id: 'aud_1',
      actor_id: 'usr_test',
      actor_type: 'user',
      action: 'document_rejected',
      object_type: 'document',
      object_id: 'doc_1',
      detail: { reason: 'duplicate', batch: true },
      created_at: '2026-11-29T12:00:00Z',
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
};

const BACKUP = {
  last_backup_at: '2026-11-29T13:37:36Z',
  documents: 661,
  users: 5,
  raw_versions: 3,
  raw_bytes: 591367,
  git_commit: 'abcdef0123456789',
  sha256: 'abc123',
};

const FOUR_EYES = { enabled: false, source: 'environment' };
let fourEyesState = { ...FOUR_EYES };

type GateState = {
  min_quality: 'A' | 'B' | 'C' | 'D';
  default_min_quality: 'A' | 'B' | 'C' | 'D';
  updated_at: string | null;
  updated_by: string | null;
};
const GATE: GateState = {
  min_quality: 'B',
  default_min_quality: 'B',
  updated_at: null,
  updated_by: null,
};
let gateState: GateState = { ...GATE };
let gatePuts: { min_quality: string; note: string | null }[] = [];

type DirectIndexState = {
  enabled: boolean;
  effective: boolean;
  suspended_reason: 'four_eyes' | null;
  updated_at: string | null;
  updated_by: string | null;
};
const DIRECT_INDEX: DirectIndexState = {
  enabled: false,
  effective: false,
  suspended_reason: null,
  updated_at: null,
  updated_by: null,
};
let directIndexState: DirectIndexState = { ...DIRECT_INDEX };
let directIndexPuts: { enabled: boolean; note?: string | null }[] = [];

const RETENTION = {
  context_retention_days: 90,
  job_event_retention_days: 30,
  job_retention_days: 90,
  usage_event_retention_days: 90,
  audit_retention_days: 365,
  contexts_due: 2,
  job_events_due: 3,
  jobs_due: 1,
  usage_events_due: 4,
  audit_entries_due: 5,
  last_run_at: null,
  last_run: null,
};

const USAGE = {
  period: { from: '2026-11-01', to: '2026-11-17' },
  currency: 'USD',
  totals: { calls: 7, tokens_in: 100, tokens_out: 50, cost_usd: 0.0123 },
  cards: { check: 7 },
  series: [{ date: '2026-11-17', calls: 7, tokens_in: 100, tokens_out: 50, cost_usd: 0.0123 }],
  breakdowns: {
    consumer: [{ key: 'pipeline', calls: 7, tokens_in: 100, tokens_out: 50, cost_usd: 0.0123 }],
    role: [],
    provider: [],
    model: [],
  },
};

test.beforeEach(async ({ page }) => {
  fourEyesState = { ...FOUR_EYES };
  providersState = PROVIDERS.map((provider) => ({ ...provider }));
  providerPosts = [];
  providerDeletes = [];
  gateState = { ...GATE };
  gatePuts = [];
  directIndexState = { ...DIRECT_INDEX };
  directIndexPuts = [];
  sessionState = { ...SESSION, user: { ...SESSION.user } };
  lastUserPatch = null;
  userPatchError = '';
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(sessionState),
    }),
  );
  await page.route(/\/v1\/config\/providers$/, async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      providerPosts.push(body);
      const created = {
        id: 'prv_added',
        name: String(body.name),
        base_url: String(body.base_url),
        is_local: Boolean(body.is_local),
        enabled: true,
        has_key: Boolean(body.api_key),
        created_at: '2026-12-15T00:00:00Z',
      };
      providersState = [...providersState, created];
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({ provider: created, models: ['model-x'] }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(providersState),
    });
  });
  await page.route(/\/v1\/config\/providers\/[^/]+$/, async (route) => {
    if (route.request().method() !== 'DELETE') {
      await route.fallback();
      return;
    }
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop() ?? '');
    providerDeletes.push(id);
    if (id === 'prv_1') {
      await route.fulfill({
        status: 409,
        contentType: 'application/problem+json',
        body: JSON.stringify({
          type: 'https://fact-spreader.org/problems/provider_in_use',
          title: 'Provider in use',
          status: 409,
          code: 'provider_in_use',
          detail: 'The provider is still in use: model deepseek-flash, model bge-m3.',
          reasons: ['model deepseek-flash', 'model bge-m3'],
        }),
      });
      return;
    }
    providersState = providersState.filter((provider) => provider.id !== id);
    await route.fulfill({ status: 204, body: '' });
  });
  await page.route('**/v1/config/models', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MODELS) }),
  );
  await page.route('**/v1/config/roles**', async (route) => {
    if (route.request().method() === 'PUT') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...ROLES[0], suitable: true, reasons: [], model: MODELS[0] }),
      });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(ROLES) });
  });
  await page.route('**/v1/permissions', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(PERMISSIONS),
    }),
  );
  await page.route('**/v1/users', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(USERS) }),
  );
  await page.route('**/v1/users/*', async (route) => {
    if (route.request().method() !== 'PATCH') {
      await route.fallback();
      return;
    }
    const id = new URL(route.request().url()).pathname.split('/').pop() ?? '';
    const body = route.request().postDataJSON() as Record<string, unknown>;
    lastUserPatch = { id, body };
    if (userPatchError) {
      await route.fulfill({
        status: 409,
        contentType: 'application/problem+json',
        body: JSON.stringify({ code: userPatchError, detail: 'Refused.' }),
      });
      return;
    }
    const existing = USERS.data.find((user) => user.id === id);
    if (!existing) {
      await route.fulfill({ status: 404, body: '{}' });
      return;
    }
    const roles = (body.roles as string[] | undefined) ?? existing.roles;
    const grants = (body.permissions as string[] | undefined) ?? existing.permissions;
    const denied = (body.denied_permissions as string[] | undefined) ?? existing.denied_permissions;
    const granted = new Set<string>();
    for (const role of roles) for (const name of ROLE_TEMPLATES[role] ?? []) granted.add(name);
    for (const name of grants) granted.add(name);
    const effective = PERMISSION_NAMES.filter(
      (name) => granted.has(name) && !denied.includes(name),
    );
    const updated = {
      ...existing,
      ...body,
      roles,
      permissions: grants,
      denied_permissions: denied,
      effective_permissions: effective,
    };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(updated),
    });
  });
  await page.route('**/v1/usage/summary?**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(USAGE) }),
  );
  await page.route('**/v1/config/data-flow', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ allow_external: true, fallback_alias: null }),
    }),
  );
  await page.route('**/v1/config/budgets', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ roles: {} }) }),
  );
  await page.route('**/v1/config/ops', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(OPS),
    }),
  );
  await page.route('**/v1/config/audit**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(AUDIT),
    }),
  );
  await page.route('**/v1/config/instance-budget', async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as { monthly_budget_usd: number };
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          monthly_budget_usd: body.monthly_budget_usd,
          spent_usd: INSTANCE_BUDGET.spent_usd,
          remaining_usd: body.monthly_budget_usd - INSTANCE_BUDGET.spent_usd,
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(INSTANCE_BUDGET),
    });
  });
  await page.route('**/v1/config/backup', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(BACKUP),
    }),
  );
  await page.route('**/v1/config/four-eyes', async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as { enabled: boolean };
      fourEyesState = { enabled: body.enabled, source: 'instance' };
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(fourEyesState),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(fourEyesState),
    });
  });
  await page.route('**/v1/config/gate', async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as {
        min_quality: GateState['min_quality'];
        note?: string | null;
      };
      gatePuts.push({ min_quality: body.min_quality, note: body.note ?? null });
      gateState = {
        min_quality: body.min_quality,
        default_min_quality: 'B',
        updated_at: '2026-12-11T10:00:00Z',
        updated_by: 'Operator',
      };
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(gateState),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(gateState),
    });
  });
  await page.route('**/v1/config/direct-index', async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as {
        enabled: boolean;
        note?: string | null;
      };
      directIndexPuts.push(body);
      directIndexState = {
        enabled: body.enabled,
        effective: body.enabled && !fourEyesState.enabled,
        suspended_reason:
          body.enabled && fourEyesState.enabled ? 'four_eyes' : null,
        updated_at: '2026-12-12T10:00:00Z',
        updated_by: 'Operator',
      };
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(directIndexState),
      });
      return;
    }
    directIndexState = {
      ...directIndexState,
      effective: directIndexState.enabled && !fourEyesState.enabled,
      suspended_reason:
        directIndexState.enabled && fourEyesState.enabled ? 'four_eyes' : null,
    };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(directIndexState),
    });
  });
  await page.route('**/v1/config/retention', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(RETENTION),
    }),
  );
  await page.route('**/v1/config/retention/run', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        contexts_redacted: 2,
        job_events_deleted: 3,
        jobs_deleted: 1,
        usage_events_rolled_up: 4,
        usage_events_deleted: 0,
        dry_run: true,
      }),
    }),
  );
  await page.route('**/v1/instance', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ document_count: 1 }),
    }),
  );
});

test('the admin overview lists the registry state and passes axe', async ({ page }) => {
  await page.goto('/admin');
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
  await expect(page.getByText('Aborted indexing')).toBeVisible();
  await expect(page.getByText('$4.44')).toBeVisible();
  await expect(page.getByRole('link', { name: /1\s*Providers and models/ })).toBeVisible();
  await expect(page.getByRole('link', { name: /Users/ }).first()).toBeVisible();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('providers, roles, users and usage render the operator data', async ({ page }) => {
  await page.goto('/admin/providers');
  await expect(page.getByText('https://api.deepseek.com/v1')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'deepseek-flash' })).toBeVisible();

  await page.goto('/admin/roles');
  const extract = page.locator('article').filter({ has: page.getByRole('heading', { name: 'fs-extract' }) });
  await expect(extract).toBeVisible();
  await extract.getByRole('button', { name: 'Assign' }).click();
  await expect(extract.getByRole('status')).toContainText('role assigned');

  const audit = page.locator('article').filter({ has: page.getByRole('heading', { name: 'fs-audit' }) });
  await expect(audit.getByText('The model is not marked multilingual.')).toBeVisible();
  await expect(audit.getByRole('button', { name: 'Assign' })).toBeDisabled();
  await expect(audit.getByText('No model has the required capabilities tested yet.')).toBeVisible();
  await page.getByLabel('Show unsuitable models').check();
  const auditOption = audit.locator('option', { hasText: 'not marked multilingual' });
  await expect(auditOption).toBeDisabled();
  await page.getByLabel('Show unsuitable models').uncheck();
  await expect(auditOption).toHaveCount(0);

  // The form used to preselect the first base model, so every card offered the chat
  // model. The embedding card must preselect the tested embedding model instead.
  const embedding = page.locator('article').filter({ has: page.getByRole('heading', { name: 'fs-embedding' }) });
  await expect(embedding.locator('select')).toHaveValue('mdl_2');
  await expect(embedding.getByRole('button', { name: 'Assign' })).toBeEnabled();

  await page.goto('/admin/users');
  await expect(page.getByText('operator@test.invalid').first()).toBeVisible();
  await expect(page.getByRole('cell', { name: 'admin' })).toBeVisible();

  await page.goto('/admin/usage');
  await expect(page.getByText('$0.0123')).toBeVisible();
  await expect(page.getByText('pipeline')).toBeVisible();
});

test('providers can be added and deleted, and one in use is protected', async ({ page }) => {
  await page.goto('/admin/providers');
  await expect(
    page.getByRole('heading', { name: 'Providers and models', level: 1 }),
  ).toBeVisible();

  await page.getByRole('button', { name: 'Delete provider deepseek' }).click();
  let dialog = page.getByRole('dialog', { name: 'Delete provider?' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('deepseek');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  expect(providerDeletes).toEqual([]);

  await page.getByRole('button', { name: 'Delete provider deepseek' }).click();
  dialog = page.getByRole('dialog', { name: 'Delete provider?' });
  await dialog.getByRole('button', { name: 'Delete provider' }).click();
  await expect(page.getByText('The provider is still in use: model deepseek-flash')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'deepseek', exact: true })).toBeVisible();
  expect(providerDeletes).toEqual(['prv_1']);

  await page.getByLabel('Provider name').fill('openrouter');
  await page.getByLabel('Base URL').fill('https://openrouter.ai/api/v1');
  await page.getByLabel('API key', { exact: true }).fill('sk-new-secret');
  await page.getByRole('button', { name: 'Add provider' }).click();
  await expect(page.getByText(/Provider added/)).toBeVisible();
  await expect(page.getByRole('cell', { name: 'openrouter', exact: true })).toBeVisible();
  expect(providerPosts).toEqual([
    {
      name: 'openrouter',
      base_url: 'https://openrouter.ai/api/v1',
      api_key: 'sk-new-secret',
      is_local: false,
      test_connection: true,
    },
  ]);
  await expect(page.getByLabel('Provider name')).toHaveValue('');

  await page.getByRole('button', { name: 'Delete provider openrouter' }).click();
  dialog = page.getByRole('dialog', { name: 'Delete provider?' });
  await dialog.getByRole('button', { name: 'Delete provider' }).click();
  await expect(page.getByText('Provider deleted.')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'openrouter', exact: true })).toHaveCount(0);
  expect(providerDeletes).toEqual(['prv_1', 'prv_added']);

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('settings expose the data-flow policy and re-index stays disabled until confirmed', async ({
  page,
}) => {
  await page.goto('/admin/settings');
  await expect(page.getByRole('heading', { name: 'Data-flow policy' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Data retention' })).toBeVisible();
  await expect(page.getByLabel('Instance monthly budget (USD)')).toHaveValue('15');
  await expect(page.getByText('Spent this month: 1.25 USD')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Four-eyes approval' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Backups' })).toBeVisible();
  await expect(page.getByText('661 documents')).toBeVisible();
  await expect(
    page.getByLabel('Allow data to leave the instance (external providers)'),
  ).toBeChecked();
  const fourEyes = page.getByLabel(
    'Require a second reviewer for documents you submitted yourself',
  );
  await expect(fourEyes).not.toBeChecked();
  await fourEyes.check();
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  await expect(page.getByText('Currently set on this instance.')).toBeVisible();
  await page.getByRole('button', { name: 'Dry run' }).click();
  await expect(page.getByText('Dry run: 2 contexts would be redacted')).toBeVisible();
  await page.goto('/admin/reindex');
  const start = page.getByRole('button', { name: 'Start re-index' });
  await expect(start).toBeDisabled();
  await page.getByRole('checkbox').check();
  await expect(start).toBeEnabled();
});

test('the evidence gate defaults to B, warns before D and writes only on change', async ({
  page,
}) => {
  await page.goto('/admin/settings');
  const gate = page
    .locator('section.panel')
    .filter({ has: page.getByRole('heading', { name: 'Evidence gate' }) });
  const select = gate.getByLabel('Minimum source grade for a verdict');
  await expect(select).toHaveValue('B');
  await expect(gate.getByText('Default (B, never changed).')).toBeVisible();

  // A save that does not touch the gate writes no gate audit row.
  await page.getByLabel('Instance monthly budget (USD)').fill('20');
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(gatePuts).toHaveLength(0);

  // Choosing D shows the warning, and saving below B asks for confirmation.
  await select.selectOption('D');
  await expect(gate.getByText(/Lowering the minimum lets lower-graded/)).toBeVisible();
  let dialogMessage = '';
  page.once('dialog', async (dialog) => {
    dialogMessage = dialog.message();
    await dialog.accept();
  });
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(dialogMessage).toContain('Lowering the minimum');
  expect(gatePuts).toEqual([{ min_quality: 'D', note: null }]);
  await expect(select).toHaveValue('D');
  await expect(gate.getByText('Set by Operator on')).toBeVisible();

  // Restore B so later specs see the default instance value.
  await select.selectOption('B');
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(gatePuts).toHaveLength(2);
  expect(gatePuts[1]?.min_quality).toBe('B');
  await expect(select).toHaveValue('B');
});


test('direct indexing is off by default, warns and suspends under four eyes', async ({
  page,
}) => {
  await page.goto('/admin/settings');
  const panel = page
    .locator('section.panel')
    .filter({ has: page.getByRole('heading', { name: 'Direct indexing' }) });
  const toggle = panel.getByLabel(
    'Allow trusted accounts to index documents directly',
  );
  await expect(toggle).not.toBeChecked();
  await expect(panel.getByText('Off (never enabled).')).toBeVisible();

  await toggle.check();
  await expect(panel.getByText(/without editorial review/)).toBeVisible();
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(directIndexPuts).toEqual([{ enabled: true }]);
  await expect(panel.getByText('Set by Operator on')).toBeVisible();

  // Four-eyes suspends the stored mode and the panel says so.
  const fourEyes = page.getByLabel(
    'Require a second reviewer for documents you submitted yourself',
  );
  await fourEyes.check();
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  await expect(panel.getByText(/Suspended while four-eyes review is on/)).toBeVisible();
  expect(directIndexPuts).toHaveLength(1);

  // A save that changes neither the value nor the note writes no direct-index audit row.
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(directIndexPuts).toHaveLength(1);

  // Restore the default so later specs start from an off instance.
  await toggle.uncheck();
  await fourEyes.uncheck();
  await page.getByRole('button', { name: 'Save policies and budgets' }).click();
  await expect(page.getByText('Saved.')).toBeVisible();
  expect(directIndexPuts).toHaveLength(2);
  expect(directIndexPuts[1]).toEqual({ enabled: false, note: undefined });
});

test('the direct indexing switch shows the account hints and the table badge', async ({
  page,
}) => {
  await page.goto('/admin/users');
  const edit = editPanel(page);
  await edit.getByLabel('Email').selectOption('usr_user');
  const toggle = edit.getByLabel('Allow this account to index documents directly');
  await expect(toggle).toBeEnabled();
  await expect(edit.getByText(/no TOTP/)).toBeVisible();
  await expect(edit.getByText(/also needs documents:submit/)).toBeVisible();
  await toggle.check();
  await edit.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('User saved.')).toBeVisible();
  expect(lastUserPatch?.body.direct_index_allowed).toBe(true);
  await expect(page.getByText('Direct', { exact: true })).toBeVisible();

  // A manager with users:manage but without config:manage may not change the flag.
  sessionState = {
    ...SESSION,
    user: {
      ...SESSION.user,
      permissions: ['chat:use', 'claims:submit', 'search:use', 'users:manage'],
    },
  };
  await page.goto('/admin/users');
  const managerEdit = editPanel(page);
  await managerEdit.getByLabel('Email').selectOption('usr_user');
  await expect(
    managerEdit.getByLabel('Allow this account to index documents directly'),
  ).toBeDisabled();
  await expect(managerEdit.getByText(/needs config:manage/)).toBeVisible();
});

test('the audit log lists operator events and passes axe', async ({ page }) => {
  await page.goto('/admin/audit');
  await expect(page.getByRole('heading', { name: 'Audit log' })).toBeVisible();
  await expect(page.getByText('document_rejected')).toBeVisible();
  await expect(page.getByText('usr_test')).toBeVisible();
  await page.locator('details summary').first().click();
  await expect(page.getByText(/duplicate/)).toBeVisible();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

function editPanel(page: Page) {
  return page
    .locator('section.panel')
    .filter({ has: page.getByRole('heading', { name: 'Edit user' }) });
}

function permissionRow(page: Page, name: string) {
  return editPanel(page).locator('.permission-row').filter({ hasText: name });
}

test('the user editor keeps every role and edits one permission at a time', async ({ page }) => {
  await page.goto('/admin/users');
  await expect(page.getByRole('heading', { name: 'Users' })).toBeVisible();
  const edit = editPanel(page);
  await edit.getByLabel('Email').selectOption('usr_editor');

  // Regression: the old editor read roles[0] and collapsed a multi-role account on save.
  await expect(edit.getByRole('checkbox', { name: 'editor' })).toBeChecked();
  await expect(edit.getByRole('checkbox', { name: 'researcher' })).toBeChecked();
  await expect(edit.getByRole('checkbox', { name: 'admin' })).not.toBeChecked();

  await expect(
    permissionRow(page, 'search:use').getByRole('radio', { name: 'Deny' }),
  ).toBeChecked();
  await expect(
    permissionRow(page, 'documents:submit').getByRole('radio', { name: 'Allow' }),
  ).toBeChecked();
  await expect(
    permissionRow(page, 'chat:use').getByRole('radio', { name: 'Inherited' }),
  ).toBeChecked();

  const summary = edit.locator('.effective');
  await expect(summary.locator('.chip')).toHaveCount(6);
  await expect(summary).not.toContainText('search:use');
  await expect(summary).toContainText('quality:read');

  await permissionRow(page, 'search:use').getByRole('radio', { name: 'Allow' }).check();
  await permissionRow(page, 'quality:read').getByRole('radio', { name: 'Deny' }).check();
  await expect(summary).toContainText('search:use');
  await expect(summary).not.toContainText('quality:read');

  await edit.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('User saved.')).toBeVisible();
  expect(lastUserPatch).toEqual({
    id: 'usr_editor',
    body: {
      roles: ['editor', 'researcher'],
      permissions: ['search:use', 'documents:submit'],
      denied_permissions: ['quality:read'],
      requests_per_day: 250,
      text_chars: 10000,
      max_file_bytes: 10000000,
      max_batch_files: 50,
      llm_budget_usd: 5,
      direct_index_allowed: false,
    },
  });
  await expect(edit.getByRole('checkbox', { name: 'editor' })).toBeChecked();
  await expect(edit.getByRole('checkbox', { name: 'researcher' })).toBeChecked();

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('a delegated manager sees locked rights and a stronger account is read-only', async ({
  page,
}) => {
  sessionState = {
    ...SESSION,
    user: {
      ...SESSION.user,
      permissions: ['chat:use', 'claims:submit', 'search:use', 'users:manage'],
    },
  };
  await page.goto('/admin/users');
  const edit = editPanel(page);
  await edit.getByLabel('Email').selectOption('usr_user');

  await expect(page.getByText('You cannot grant or deny a right you do not hold.')).toBeVisible();
  await expect(
    permissionRow(page, 'config:manage').getByRole('radio', { name: 'Inherited' }),
  ).toBeDisabled();
  await expect(
    permissionRow(page, 'chat:use').getByRole('radio', { name: 'Inherited' }),
  ).toBeEnabled();
  await expect(edit.getByRole('checkbox', { name: 'editor' })).toBeDisabled();

  await edit.getByLabel('Email').selectOption('usr_test');
  await expect(edit.getByText(/This account holds rights you do not/)).toBeVisible();
  await expect(edit.getByRole('button', { name: 'Save' })).toBeDisabled();
});

test('a last-admin rejection is shown next to the save button', async ({ page }) => {
  await page.goto('/admin/users');
  const edit = editPanel(page);
  userPatchError = 'last_admin';
  await edit.getByRole('button', { name: 'Save' }).click();
  await expect(edit.getByRole('alert')).toContainText('at least one active administrator');
});


test('the admin screens have wide and narrow captures', async ({ page }) => {
  const screens: [string, string][] = [
    ['/admin', 'admin-overview'],
    ['/admin/providers', 'admin-providers'],
    ['/admin/roles', 'admin-roles'],
    ['/admin/users', 'admin-users'],
    ['/admin/usage', 'admin-usage'],
    ['/admin/settings', 'admin-settings'],
    ['/admin/reindex', 'admin-reindex'],
  ];
  for (const [path, name] of screens) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    await capture(page, name, '../docs/screenshots/phase-8');
  }
});
