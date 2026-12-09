/**
 * When the sign-in overlay takes over, and which pages cannot be used signed out.
 *
 * A page that only reads approved corpus data can be shown to an anonymous visitor; a page
 * whose first request answers `401 authentication_required` (PROTOCOL §1.1) cannot. The
 * overlay is raised from three places: the route guard for those pages, a 401 on any
 * request while this tab believed it was signed in, and a session re-check when the tab
 * returns from the background after a long time.
 */
import { get, writable } from 'svelte/store';
import { session } from './session';

/** True while the sign-in overlay covers the page. */
export const loginRequired = writable(false);

/** True when a session existed and is gone; the overlay copy names that case. */
export const loginExpired = writable(false);

/**
 * Set by `api.ts` when a request answers `401 authentication_required`. The layout decides
 * from the route and the known session whether that is a sign-in problem.
 */
export const authenticationFailed = writable(false);

// Pages without a meaningful signed-out state: their first request answers 401. The home
// page is deliberately absent, because it is readable and usable up to the submit action,
// and so are the sign-in, setup and second-factor pages. A page added here shows the
// overlay instead of a broken-looking page.
const PROTECTED_PREFIXES = [
  '/admin',
  '/archive',
  '/chat',
  '/claim',
  '/connect',
  '/editorial',
  '/report',
  '/retrieval',
  '/settings',
  '/submit',
];

/** True for a page path that only works with a signed-in session. */
export function requiresLogin(pathname: string): boolean {
  return PROTECTED_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

/**
 * Raise the overlay. The expired copy is chosen from the session the tab still holds: a
 * null store means this tab never had one, so the visitor sees the neutral wording.
 */
export function promptLogin(): void {
  loginExpired.set(get(session) !== null);
  session.set(null);
  loginRequired.set(true);
}

export function clearLoginPrompt(): void {
  loginRequired.set(false);
}
