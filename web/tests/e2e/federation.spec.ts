import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { capture } from './helpers';

// Contract-shaped fixtures: the federation page and the imported queue entry render
// without a live peer, a TOTP credential or a model call.

const REVIEW_SESSION = {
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

const MANAGE_SESSION = {
  user: {
    id: 'usr_operator',
    email: 'operator@test.invalid',
    display_name: 'Operator',
    permissions: ['federation:manage', 'config:manage'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,

  totp_enabled: false,
};

function peer(overrides: Record<string, unknown> = {}) {
  return {
    id: 'peer_1',
    base_url: 'https://peer.example.org',
    instance_id: 'inst_peer',
    name: 'Peer Institute',
    status: 'active',
    blocked_reason: null,
    trust_cap: 'B',
    approval_mode: 'auto',
    approval_mode_by: 'usr_editor',
    approval_mode_at: '2026-12-04T10:00:00Z',
    auto_suspended: false,
    pull: true,
    serve: false,
    fingerprint: 'fP7uZ0m4a1Q9r2x8k5w3n6c0v4b7s1d8e2f5g9h3j6k',
    keys: [
      {
        kid: 'key_01J9',
        public_key: 'cHVibGljLWtleQ',
        fingerprint: 'fP7uZ0m4a1Q9r2x8k5w3n6c0v4b7s1d8e2f5g9h3j6k',
        created_at: '2026-01-10T09:12:00Z',
        retired_at: null,
      },
    ],
    last_sync_at: '2026-12-04T11:00:00Z',
    cursor_position: 42,
    consecutive_failures: 0,
    last_error: null,
    created_at: '2026-12-04T09:00:00Z',
    updated_at: '2026-12-04T11:00:00Z',
    ...overrides,
  };
}

const IMPORTED_DOCUMENT = {
  id: 'doc_imported',
  version: 1,
  content_hash: 'sha256:abc',
  title: 'Housing costs in the peer report',
  publisher: 'Peer Press',
  authors: ['A. Author'],
  publication_date: '2026-01-02',
  url: 'https://peer.example.org/report',
  doi: null,
  dataset_id: null,
  source_quality: 'B',
  source_quality_basis: {
    source: 'peer_declared',
    declared_grade: 'A',
    trust_cap: 'B',
    peer_instance_id: 'inst_peer',
  },
  domain_tags: ['housing'],
  language: 'en',
  license: 'CC-BY-4.0',
  redistribution: 'excerpts_only',
  curator_organization: null,
  origin_instance_id: 'inst_peer',
  origin_document_id: 'doc_peer_1',
  origin_version: 1,
  via_instance_id: 'inst_peer',
  peer_approved_at: '2026-12-03T17:00:00Z',
  peer_summary: {
    text: 'A report about local housing costs and the debate around the rent index.',
    kind: 'generated_summary',
    language: 'en',
    model_id: 'mdl_summary',
  },
  provenance_chain: [{ instance_id: 'inst_peer', approved_at: '2026-12-03T17:00:00Z' }],
  content_type: 'text/markdown',
  size_bytes: 640,
  state: 'ready',
  warnings: [
    {
      code: 'federation_auto_refused',
      message: 'Adoption did not apply to this document: four eyes. It stays in the review queue.',
    },
  ],
  duplicate_of: null,
  submitted_by: null,
  approval: null,
  figures: [],
  extraction: null,
  approval_preselected: false,
  created_at: '2026-12-04T08:00:00Z',
  updated_at: '2026-12-04T08:00:00Z',
  deleted: false,
};

async function mockSession(page: Page, session: unknown): Promise<void> {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(session),
    }),
  );
}

const OWN_KEY = {
  kid: 'key_instance',
  public_key: 'b3duLWtleQ',
  fingerprint: 'oWnFp0m4a1Q9r2x8k5w3n6c0v4b7s1d8e2f5g9h3j6k',
  created_at: '2026-12-04T09:00:00Z',
  retired_at: null,
};

async function mockPeers(page: Page, initial: unknown[]): Promise<void> {
  let peers = initial;
  await page.route('**/api/federation/keys**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === 'POST' && path.endsWith('/rotate')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          new_key: { ...OWN_KEY, kid: 'key_new' },
          previous_retired_at: '2026-12-05T18:00:00Z',
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([OWN_KEY]),
    });
  });
  await page.route('**/api/federation/peers**', async (route) => {
    const method = route.request().method();
    const path = new URL(route.request().url()).pathname;
    const id = path.split('/')[4];
    if (method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ data: peers, total: peers.length }),
      });
      return;
    }
    if (method === 'POST' && path === '/api/federation/peers') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const created = peer({ ...body, id: 'peer_2', instance_id: 'inst_new', name: 'New peer' });
      peers = [...peers, created];
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify(created),
      });
      return;
    }
    if (method === 'POST' && path.endsWith('/verify')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(peers[0]),
      });
      return;
    }
    if (method === 'POST' && path.endsWith('/sync')) {
      await route.fulfill({
        status: 202,
        contentType: 'application/json',
        body: JSON.stringify({ job_id: 'job_sync', state: 'queued', coalesced: false }),
      });
      return;
    }
    if (method === 'PATCH') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      peers = peers.map((item) =>
        (item as { id: string }).id === id ? { ...(item as object), ...body } : item,
      );
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(peers.find((item) => (item as { id: string }).id === id)),
      });
      return;
    }
    if (method === 'DELETE') {
      peers = peers.filter((item) => (item as { id: string }).id !== id);
      await route.fulfill({ status: 204, body: '' });
      return;
    }
    await route.fulfill({ status: 404, body: '{}' });
  });
}

async function mockEditorial(page: Page): Promise<void> {
  await page.route('**/v1/review/queue**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        data: [IMPORTED_DOCUMENT],
        counts: { received: 1, ready: 0, warnings: 0, duplicates: 0, approved: 0, indexed: 0 },
        total: 1,
        returned: 1,
        has_more: false,
      }),
    }),
  );
  await page.route('**/v1/editor/contradictions**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ data: [] }),
    }),
  );
  await page.route('**/v1/editor/gaps**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ data: [] }),
    }),
  );
  await page.route('**/v1/review/indexing**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ active: [], aborted: [] }),
    }),
  );
  await page.route('**/v1/documents/bulk/actions**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":[]}' }),
  );
  await page.route(/\/v1\/documents\/doc_imported$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(IMPORTED_DOCUMENT),
    }),
  );
  await page.route('**/v1/documents/doc_imported/content', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/markdown',
      body: '# Housing costs\n\nRent prices rose faster than incomes.',
    }),
  );
}

test('an editor reaches only the federation page and reviews the policy', async ({ page }) => {
  await mockSession(page, REVIEW_SESSION);
  await mockPeers(page, [
    peer({ auto_suspended: true, approval_mode_by: 'usr_editor' }),
  ]);
  await page.goto('/admin/federation');
  await expect(page.getByRole('heading', { name: 'Federation', level: 1 })).toBeVisible();
  await expect(page.getByText('Peer Institute')).toBeVisible();
  await expect(page.getByText('Adoption suspended')).toBeVisible();
  await expect(page.getByText('fP7uZ0m4a1Q9r2x8k5w3n6c0v4b7s1d8e2f5g9h3j6k').first()).toBeVisible();
  // The other admin tabs are not offered to a documents:review credential.
  await expect(page.getByRole('link', { name: 'Overview' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Register peer' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await expect(page.getByLabel('Trust cap')).toBeVisible();
  await expect(page.getByLabel('Pull from this peer')).toBeDisabled();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('the federation page styles its panels and form controls', async ({ page }) => {
  // A route style block that omits the shared panel and form rules leaves the page as
  // bare Tailwind-preflight output: transparent cards and borderless inputs.
  await mockSession(page, MANAGE_SESSION);
  await mockPeers(page, []);
  await page.goto('/admin/federation');
  const panel = page.locator('section.panel').filter({ hasText: 'Register a peer' });
  const panelStyle = await panel.evaluate((element) => {
    const style = getComputedStyle(element);
    return { background: style.backgroundColor, padding: style.paddingTop };
  });
  expect(panelStyle.background).not.toBe('rgba(0, 0, 0, 0)');
  expect(parseFloat(panelStyle.padding)).toBeGreaterThan(0);
  const inputStyle = await page.getByLabel('Base URL').evaluate((element) => {
    const style = getComputedStyle(element);
    return { border: style.borderTopWidth, padding: style.paddingTop };
  });
  expect(parseFloat(inputStyle.border)).toBeGreaterThan(0);
  expect(parseFloat(inputStyle.padding)).toBeGreaterThan(0);
});

test('an operator registers, verifies, syncs and removes a peer', async ({ page }) => {
  await mockSession(page, MANAGE_SESSION);
  await mockPeers(page, [peer()]);
  await page.goto('/admin/federation');
  await page.getByLabel('Base URL').fill('https://new.example.org');
  await page.getByRole('button', { name: 'Register peer' }).click();
  await expect(page.getByText('Peer registered.')).toBeVisible();
  await page.getByRole('button', { name: 'Verify identity' }).first().click();
  await expect(page.getByText('Identity verified.')).toBeVisible();
  await page.getByRole('button', { name: 'Sync now' }).first().click();
  await expect(page.getByText('Sync queued.')).toBeVisible();
  await page.getByLabel(/peers must refresh the key set/).check();
  await page.getByRole('button', { name: 'Rotate key' }).click();
  await expect(page.getByText('Key rotated; the previous key stays valid for 24 hours.')).toBeVisible();
  await page.locator('details').filter({ hasText: 'Remove peer' }).first().locator('summary').click();
  await page.getByLabel('Reason').first().fill('retired peer');
  await page.getByRole('button', { name: 'Remove registration' }).first().click();
  await expect(page.getByText('Peer removed.')).toBeVisible();
});

test('the editorial queue labels an imported document and its description', async ({ page }) => {
  await mockSession(page, REVIEW_SESSION);
  await mockPeers(page, [
    peer(),
    peer({
      id: 'peer_blocked',
      instance_id: 'inst_blocked',
      name: 'Old Peer',
      status: 'blocked',
      blocked_reason: 'peer_identity_changed',
    }),
  ]);
  await mockEditorial(page);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await expect(page.locator('.doc-meta .meta-accent').first()).toContainText('Peer Institute');
  await expect(page.getByText(/Federation needs attention: Old Peer is blocked/)).toBeVisible();
  await page.getByRole('button', { name: /Housing costs in the peer report/ }).first().click();
  await expect(page.getByText('Declared grade')).toBeVisible();
  await expect(page.getByText('Peer approval', { exact: true })).toBeVisible();
  await expect(page.getByText('Peer description')).toBeVisible();
  await expect(
    page.getByText('A report about local housing costs and the debate around the rent index.'),
  ).toBeVisible();
  await expect(page.getByLabel('Origin')).toBeVisible();
  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);
});

test('the new strings exist in every supported locale', async ({ page }) => {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(REVIEW_SESSION),
    }),
  );
  await mockPeers(page, [peer()]);
  for (const [lang, heading] of [
    ['de', 'Föderation'],
    ['fr', 'Fédération'],
    ['es', 'Federación'],
  ]) {
    await page.addInitScript((code) => localStorage.setItem('fs-lang', code), lang);
    await page.goto('/admin/federation');
    await expect(page.getByRole('heading', { name: heading, level: 1 })).toBeVisible();
    // A missing catalog entry renders the raw key, so no `federation.*` text may remain.
    await expect(page.getByText(/federation\./)).toHaveCount(0);
    await expect(page.getByText(/admin\./)).toHaveCount(0);
  }
});

test('the federation page and the imported queue have captures', async ({ page }) => {
  await mockSession(page, REVIEW_SESSION);
  await mockPeers(page, [
    peer({ auto_suspended: true }),
    peer({
      id: 'peer_3',
      instance_id: 'inst_second',
      name: 'Second Peer',
      approval_mode: 'review',
      pull: false,
      serve: true,
      last_sync_at: null,
      cursor_position: null,
    }),
    peer({
      id: 'peer_4',
      instance_id: 'inst_blocked',
      name: 'Old Peer',
      status: 'blocked',
      blocked_reason: 'peer_identity_changed',
      approval_mode: 'review',
      pull: false,
      serve: false,
      last_sync_at: null,
      cursor_position: null,
    }),
  ]);
  await page.goto('/admin/federation');
  await expect(page.getByRole('heading', { name: 'Federation', level: 1 })).toBeVisible();
  await capture(page, 'federation', '../docs/screenshots/phase-v2-3');
  await mockEditorial(page);
  await page.goto('/editorial');
  await page.getByRole('button', { name: /Housing costs in the peer report/ }).first().click();
  await expect(page.getByText('Peer description')).toBeVisible();
  await capture(page, 'editorial-imported', '../docs/screenshots/phase-v2-3');
});
