import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// The sign-in overlay is UI-only, so a contract-shaped session and mocked API endpoints
// keep these tests independent of a live credential and of TOTP.

const SESSION = {
  user: {
    id: 'usr_editor',
    email: 'editor@test.invalid',
    display_name: 'Editor',
    permissions: ['claims:submit', 'documents:review', 'search:use', 'chat:use'],
  },
  csrf_token: 'csrf-test',
  totp_setup_required: false,
  totp_enabled: false,
};

const UNAUTHORIZED = {
  type: 'https://fact-spreader.org/problems/authentication_required',
  title: 'Authentication required',
  status: 401,
  detail: 'The session is expired.',
  code: 'authentication_required',
};

const EMPTY_QUEUE = {
  data: [],
  counts: { ready: 0, warnings: 0, duplicates: 0, approved: 0, indexing: 0, indexed: 0 },
  total: 0,
  returned: 0,
  has_more: false,
};

/**
 * Serves the session endpoint and the editorial endpoints from one `signedIn` flag, so a
 * test can expire the session while the page is open.
 */
interface SessionState {
  signedIn: boolean;
  requests: number;
  unavailable: boolean;
  name: string;
  /** Delays the response already selected for a request, like a reply that arrives late. */
  hold: Promise<void> | null;
}

function sessionState(signedIn: boolean): SessionState {
  return { signedIn, requests: 0, unavailable: false, name: 'Editor', hold: null };
}

async function mockEditorial(page: Page, state: SessionState): Promise<void> {
  const session = () =>
    state.unavailable
      ? { status: 503, contentType: 'application/problem+json', body: '{}' }
      : state.signedIn
      ? {
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            ...SESSION,
            user: { ...SESSION.user, display_name: state.name },
          }),
        }
      : { status: 401, contentType: 'application/problem+json', body: JSON.stringify(UNAUTHORIZED) };
  await page.route('**/api/auth/session', async (route) => {
    state.requests += 1;
    const answer = session();
    await state.hold;
    return route.fulfill(answer);
  });
  for (const pattern of ['**/v1/review/queue**', '**/v1/review/indexing**']) {
    await page.route(pattern, (route) =>
      state.signedIn
        ? route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify(
              pattern.includes('indexing') ? { active: [], aborted: [] } : EMPTY_QUEUE,
            ),
          })
        : route.fulfill({
            status: 401,
            contentType: 'application/problem+json',
            body: JSON.stringify(UNAUTHORIZED),
          }),
    );
  }
  for (const pattern of [
    '**/v1/editor/contradictions**',
    '**/v1/editor/gaps**',
    '**/api/federation/peers**',
    '**/v1/documents/bulk/actions**',
  ]) {
    await page.route(pattern, (route) =>
      state.signedIn
        ? route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ data: [], counts: { total: 0, open: 0 } }),
          })
        : route.fulfill({
            status: 401,
            contentType: 'application/problem+json',
            body: JSON.stringify(UNAUTHORIZED),
          }),
    );
  }
}

test('a page that needs a session raises the sign-in overlay over a greyed backdrop', async ({
  page,
}) => {
  const state = sessionState(false);
  await mockEditorial(page, state);
  await page.route('**/api/auth/login', (route) => {
    state.signedIn = true;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(SESSION),
    });
  });

  await page.goto('/editorial');

  const dialog = page.getByRole('dialog', { name: 'Sign in to continue' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Email')).toBeVisible();
  await expect(dialog.getByLabel('Password')).toBeVisible();

  // The overlay is a modal dialog, and its backdrop greys the page behind it.
  const surface = await page.evaluate(() => {
    const element = document.querySelector('dialog');
    if (!element) return null;
    return {
      modal: element.matches(':modal'),
      backdrop: getComputedStyle(element, '::backdrop').backgroundColor,
      pageVisible: Boolean(document.querySelector('main')),
    };
  });
  expect(surface?.modal).toBe(true);
  expect(surface?.backdrop).toBe('rgba(15, 23, 42, 0.55)');
  expect(surface?.pageVisible).toBe(true);

  const axe = await new AxeBuilder({ page }).analyze();
  const serious = axe.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(serious, JSON.stringify(serious.map((item) => item.id))).toEqual([]);

  // Signing in inside the overlay keeps the address and reloads the page with the session.
  await dialog.getByLabel('Email').fill('editor@test.invalid');
  await dialog.getByLabel('Password').fill('correct horse battery staple');
  await dialog.getByRole('button', { name: 'Sign in' }).click();

  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('header').getByRole('button', { name: 'Editor' })).toBeVisible();
});

test('closing the overlay without signing in returns to the start page', async ({ page }) => {
  await mockEditorial(page, sessionState(false));

  await page.goto('/editorial');
  await expect(page.getByRole('dialog', { name: 'Sign in to continue' })).toBeVisible();

  await page.keyboard.press('Escape');

  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();
});

test('an action that needs a session opens the overlay instead of the inline hint', async ({
  page,
}) => {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 401,
      contentType: 'application/problem+json',
      body: JSON.stringify(UNAUTHORIZED),
    }),
  );

  await page.goto('/');
  await expect(page.getByRole('dialog')).toHaveCount(0);

  await page.getByRole('textbox').fill('The Berlin Wall fell in 1989.');
  await page.getByRole('button', { name: 'Check', exact: true }).click();

  const dialog = page.getByRole('dialog', { name: 'Sign in to continue' });
  await expect(dialog).toBeVisible();
  // On a page that works signed out, closing just leaves the visitor where they were.
  await dialog.getByRole('button', { name: 'Close' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page).toHaveURL(/\/$/);
});

test('an expired session raises the overlay on the next request and names the expiry', async ({
  page,
}) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.route('**/api/auth/login', (route) => {
    state.signedIn = true;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(SESSION),
    });
  });

  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();

  // The tab stays open; the server-side session ends before the next request.
  state.signedIn = false;
  await page.getByRole('searchbox').fill('housing');
  await page.getByRole('button', { name: 'Search', exact: true }).click();

  const dialog = page.getByRole('dialog', { name: 'Your session has expired' });
  await expect(dialog).toBeVisible();

  await dialog.getByLabel('Email').fill('editor@test.invalid');
  await dialog.getByLabel('Password').fill('correct horse battery staple');
  await dialog.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
});

test('returning to a page checks an ended session at once and shows the expiry', async ({
  page,
}) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();

  state.signedIn = false;
  const before = state.requests;
  // A focus and the visibility change of the same return share one request.
  await page.evaluate(() => {
    window.dispatchEvent(new Event('focus'));
    document.dispatchEvent(new Event('visibilitychange'));
  });

  const dialog = page.getByRole('dialog', { name: 'Your session has expired' });
  await expect(dialog).toBeVisible();
  await expect(page).toHaveURL(/\/editorial$/);
  expect(state.requests - before).toBe(1);
});

test('a signed-in public page checks the session on focus and asks again after expiry', async ({
  page,
}) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.goto('/');
  await expect(page.locator('header').getByRole('button', { name: 'Editor' })).toBeVisible();

  state.signedIn = false;
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));

  await expect(page.getByRole('dialog', { name: 'Your session has expired' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();
});

test('focus neither checks nor prompts a visitor who never signed in', async ({ page }) => {
  const state = sessionState(false);
  await mockEditorial(page, state);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();

  const before = state.requests;
  await page.evaluate(() => {
    window.dispatchEvent(new Event('focus'));
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.waitForTimeout(150);

  expect(state.requests).toBe(before);
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('a valid session on focus refreshes the header without a prompt or reload', async ({ page }) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();

  state.name = 'Editor Renamed';
  const answer = page.waitForResponse('**/api/auth/session');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await answer;

  await expect(
    page.locator('header').getByRole('button', { name: 'Editor Renamed' }),
  ).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
});

test('a failed session check keeps the sign-in and shows no prompt', async ({ page }) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.goto('/editorial');
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();

  state.unavailable = true;
  const answer = page.waitForResponse('**/api/auth/session');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  expect((await answer).status()).toBe(503);

  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('header').getByRole('button', { name: 'Editor' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Editorial queue' })).toBeVisible();
});

test('a late session reply cannot sign a tab back in after signing out', async ({ page }) => {
  const state = sessionState(true);
  await mockEditorial(page, state);
  await page.route('**/api/auth/logout', (route) =>
    route.fulfill({ status: 204, body: '' }),
  );
  await page.goto('/');
  await expect(page.locator('header').getByRole('button', { name: 'Editor' })).toBeVisible();

  let release = () => {};
  state.hold = new Promise<void>((resolve) => (release = resolve));
  const before = state.requests;
  const late = page.waitForResponse('**/api/auth/session');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect.poll(() => state.requests).toBe(before + 1);

  await page.locator('header').getByRole('button', { name: 'Editor' }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(/\/login$/);
  state.signedIn = false;
  release();
  await late;
  await page.waitForTimeout(100);

  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('header').getByRole('button', { name: 'Editor' })).toHaveCount(0);
});
