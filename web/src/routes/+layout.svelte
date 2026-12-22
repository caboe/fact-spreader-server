<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { get } from 'svelte/store';
  import { afterNavigate, goto } from '$app/navigation';
  import { dev } from '$app/environment';
  import { page } from '$app/stores';
  import { getSession, logout, setupStatus, type SessionInfo } from '$lib/api';
  import {
    authenticationFailed,
    clearLoginPrompt,
    loginRequired,
    promptLogin,
    requiresLogin,
  } from '$lib/auth';
  import ConfirmDialog from '$lib/ConfirmDialog.svelte';
  import LoginOverlay from '$lib/LoginOverlay.svelte';
  import { session, sessionLoaded } from '$lib/session';
  import ToastRegion from '$lib/ToastRegion.svelte';
  import { LANG_LABELS, LANGS, initialLang, lang, setLang, t, type Lang } from '$lib/i18n';
  import '../app.css';
  const tr = $derived($t);

  let { children } = $props();

  interface InstallPrompt extends Event {
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: string }>;
  }

  let menuOpen = $state(false);
  let navOpen = $state(false);
  let accountEl = $state<HTMLDivElement | null>(null);
  let accountButton = $state<HTMLButtonElement | null>(null);
  let installPrompt = $state<InstallPrompt | null>(null);
  let iosHint = $state(false);
  let installDismissed = $state(false);
  let removePromptListener: (() => void) | null = null;

  // The editorial queue owns the full twelve-column workspace of the design requirements.
  // Every other page renders its content in the centered reading column of the shell.
  const FULL_WIDTH_ROUTES = ['/editorial'];
  const isFullWidthPage = $derived(
    FULL_WIDTH_ROUTES.some(
      (route) => $page.url.pathname === route || $page.url.pathname.startsWith(route + '/'),
    ),
  );

  function isCurrent(path: string): boolean {
    return path === '/' ? $page.url.pathname === '/' : $page.url.pathname.startsWith(path);
  }

  // A disclosure menu must not survive a route change or a click elsewhere.
  afterNavigate((navigation) => {
    menuOpen = false;
    navOpen = false;
    const path = navigation.to?.url.pathname ?? '';
    void enforceSetup(path);
    // The route guard: a page without a usable signed-out state raises the overlay as
    // soon as it is reached, before its first request returns 401.
    if ($sessionLoaded && !$session && requiresLogin(path)) promptLogin();
  });

  // A request answered 401 `authentication_required`. One refused route is not proof that
  // the session is gone (a page may probe an optional endpoint), so ask the session
  // endpoint before the overlay covers the page. This is also the path that catches an
  // expired session when the visitor acts on a page they were already on.
  $effect(() => {
    if (!$authenticationFailed) return;
    authenticationFailed.set(false);
    if (!$loginRequired) void verifySession();
  });

  // Until the first-run setup is complete, an administrator is sent to the wizard from any
  // page. The server already refuses checks, research and chat with 503 setup_required
  // (D47); this keeps the rest of the application from looking usable meanwhile. Only the
  // wizard, sign-in and the handbook stay reachable. Once the instance is complete the
  // check is not repeated during the page's lifetime.
  const SETUP_FREE_PATHS = ['/setup', '/login', '/totp', '/handbook'];
  let setupComplete = false;
  async function enforceSetup(path: string): Promise<void> {
    if (setupComplete) return;
    if (SETUP_FREE_PATHS.some((free) => path === free || path.startsWith(`${free}/`))) return;
    if (!$session?.user.permissions.includes('config:manage')) return;
    try {
      const status = await setupStatus();
      if (status.complete) {
        setupComplete = true;
        return;
      }
      await goto('/setup');
    } catch {
      // The backend is unreachable or the status is hidden: the page shows its own error.
    }
  }

  function closeOnOutside(event: PointerEvent): void {
    if (!menuOpen) return;
    const target = event.target;
    if (target instanceof Node && accountEl && !accountEl.contains(target)) menuOpen = false;
  }

  function closeOnEscape(event: KeyboardEvent): void {
    if (event.key !== 'Escape') return;
    if (menuOpen) {
      menuOpen = false;
      accountButton?.focus();
      return;
    }
    if (navOpen) navOpen = false;
  }

  onMount(() => {
    document.addEventListener('pointerdown', closeOnOutside);
    document.addEventListener('keydown', closeOnEscape);
    window.addEventListener('focus', checkOnReturn);
    document.addEventListener('visibilitychange', checkOnReturn);
    window.addEventListener('pageshow', checkOnReturn);
  });

  // A tab left open keeps yesterday's session in memory. Whenever the window or tab
  // becomes active again, ask the server before the first click can fail. Focus covers
  // switching windows or tabs, visibility covers mobile restores, and pageshow covers a
  // page restored from the back-forward cache. One request serves all three triggers.
  function checkOnReturn(event: Event): void {
    if (event.type === 'visibilitychange' && document.visibilityState !== 'visible') return;
    if (event.type === 'pageshow' && !(event as PageTransitionEvent).persisted) return;
    void verifySession();
  }

  let sessionCheck: Promise<void> | null = null;

  /**
   * Ask the server whether the session this tab holds still exists. Only a definitive 401
   * ends the session; a failed request leaves the page as it is for the next request to
   * judge. A check that overlaps a sign-in or sign-out must not overrule it, so a result
   * is applied only while the session it started with is still the current one.
   */
  function verifySession(): Promise<void> {
    if (sessionCheck) return sessionCheck;
    const before = get(session);
    // A visitor who never signed in has no session to validate on a public page. Pages
    // that need one already raise the prompt through the route guard.
    if (before === null && !requiresLogin(window.location.pathname)) return Promise.resolve();
    sessionCheck = (async () => {
      let current: SessionInfo | null;
      try {
        current = await getSession();
      } catch {
        return; // unreachable or hidden status; the next real request decides
      }
      if (get(session) !== before) return;
      if (current) {
        session.set(current);
        clearLoginPrompt();
        return;
      }
      // promptLogin reads the stale session still in the store for the expired copy. An
      // open dialog may be mid-sign-in: keep its copy and let the result of that try win.
      if (get(loginRequired)) {
        session.set(null);
        return;
      }
      promptLogin();
    })().finally(() => {
      sessionCheck = null;
    });
    return sessionCheck;
  }

  onMount(async () => {
    if (!dev && 'serviceWorker' in navigator) {
      navigator.serviceWorker.register('/service-worker.js').catch(() => {
        /* installability is a progressive enhancement */
      });
    }
    const capture = (event: Event) => {
      event.preventDefault();
      installPrompt = event as InstallPrompt;
    };
    window.addEventListener('beforeinstallprompt', capture);
    removePromptListener = () => window.removeEventListener('beforeinstallprompt', capture);
    const standalone =
      window.matchMedia('(display-mode: standalone)').matches ||
      (navigator as { standalone?: boolean }).standalone === true;
    const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
    installDismissed = localStorage.getItem('fs-pwa-dismissed') === '1';
    iosHint = ios && !standalone;

    setLang(initialLang());
    try {
      const loaded = await getSession();
      session.set(loaded);
      sessionLoaded.set(true);
      if (loaded) {
        // A session that arrived after an early 401 (or a sign-in in another tab) clears
        // the overlay again.
        clearLoginPrompt();
      } else if (requiresLogin(window.location.pathname)) {
        promptLogin();
      }
    } catch {
      session.set(null);
    }
    // afterNavigate ran before the session was known; check the first page now.
    void enforceSetup(window.location.pathname);
  });

  onDestroy(() => {
    document.removeEventListener('pointerdown', closeOnOutside);
    document.removeEventListener('keydown', closeOnEscape);
    window.removeEventListener('focus', checkOnReturn);
    document.removeEventListener('visibilitychange', checkOnReturn);
    window.removeEventListener('pageshow', checkOnReturn);
    removePromptListener?.();
  });

  async function install(): Promise<void> {
    if (!installPrompt) return;
    await installPrompt.prompt();
    await installPrompt.userChoice;
    installPrompt = null;
  }

  function dismissInstall(): void {
    installDismissed = true;
    localStorage.setItem('fs-pwa-dismissed', '1');
  }

  async function signOut(): Promise<void> {
    menuOpen = false;
    try {
      await logout();
    } finally {
      session.set(null);
      goto('/login');
    }
  }

  function chooseLanguage(event: Event): void {
    const value = (event.currentTarget as HTMLSelectElement).value as Lang;
    setLang(value);
  }
</script>

<svelte:head>
  <title>Fact Spreader</title>
</svelte:head>

{#snippet userIcon()}
  <svg
    viewBox="0 0 24 24"
    width="18"
    height="18"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <circle cx="12" cy="8" r="3.4"></circle>
    <path d="M5.2 19.5c.8-3.6 3.2-5.5 6.8-5.5s6 1.9 6.8 5.5"></path>
  </svg>
{/snippet}

{#snippet closeIcon()}
  <svg
    viewBox="0 0 20 20"
    width="20"
    height="20"
    fill="none"
    stroke="currentColor"
    stroke-width="1.7"
    stroke-linecap="round"
    aria-hidden="true"
    focusable="false"
  >
    <path d="M4 4l12 12M16 4L4 16"></path>
  </svg>
{/snippet}

{#snippet menuIcon()}
  <svg
    viewBox="0 0 20 20"
    width="20"
    height="20"
    fill="none"
    stroke="currentColor"
    stroke-width="1.7"
    stroke-linecap="round"
    aria-hidden="true"
    focusable="false"
  >
    <path d="M3 5h14M3 10h14M3 15h14"></path>
  </svg>
{/snippet}

<a class="skip-link" href="#main">{tr('skip.main')}</a>

<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="/">
      <img
        class="brand-mark"
        src="/brand/Fact-Spreader_Logo_RGB-Haken.svg"
        alt=""
        width="32"
        height="32"
        decoding="async"
      />
      <span class="brand-name">Fact Spreader</span>
    </a>

    <button
      type="button"
      class="nav-toggle"
      aria-expanded={navOpen}
      aria-controls="main-nav"
      aria-label={navOpen ? tr('nav.close_menu') : tr('nav.open_menu')}
      onclick={() => (navOpen = !navOpen)}
    >
      {#if navOpen}{@render closeIcon()}{:else}{@render menuIcon()}{/if}
    </button>

    <nav id="main-nav" class="site-nav" class:open={navOpen} aria-label={tr('nav.main')}>
      <a href="/" aria-current={isCurrent('/') ? 'page' : undefined}>{tr('nav.check')}</a>
      <a href="/archive" aria-current={isCurrent('/archive') ? 'page' : undefined}
        >{tr('nav.archive')}</a
      >
      <a href="/chat" aria-current={isCurrent('/chat') ? 'page' : undefined}>{tr('nav.chat')}</a>
      {#if $session?.user.permissions.includes('search:use')}
        <a href="/retrieval" aria-current={isCurrent('/retrieval') ? 'page' : undefined}
          >{tr('nav.retrieval')}</a
        >
      {/if}
      <!-- Every signed-in user manages their own device tokens (PROTOCOL §11.2). -->
      {#if $session}
        <a href="/connect" aria-current={isCurrent('/connect') ? 'page' : undefined}
          >{tr('nav.connect')}</a
        >
      {/if}
      {#if $session?.user.permissions.includes('documents:submit')}
        <a href="/submit" aria-current={isCurrent('/submit') ? 'page' : undefined}
          >{tr('nav.submit')}</a
        >
      {/if}
      {#if $session?.user.permissions.includes('documents:review')}
        <a href="/editorial" aria-current={isCurrent('/editorial') ? 'page' : undefined}
          >{tr('nav.editorial')}</a
        >
      {/if}
      {#if $session?.user.permissions.some((permission) => ['config:manage', 'users:manage'].includes(permission))}
        <a href="/admin" aria-current={isCurrent('/admin') ? 'page' : undefined}>{tr('nav.admin')}</a>
      {/if}
      <a href="/handbook/" target="_blank" rel="noreferrer">{tr('nav.help')}</a>
    </nav>

    <div class="account" bind:this={accountEl}>
      {#if $session}
        <button
          type="button"
          class="account-trigger"
          bind:this={accountButton}
          aria-label={$session.user.display_name}
          aria-expanded={menuOpen}
          aria-controls="account-menu"
          onclick={() => (menuOpen = !menuOpen)}
        >
          <span class="avatar">{@render userIcon()}</span>
          <span class="account-name">{$session.user.display_name}</span>
        </button>
        {#if menuOpen}
          <div class="account-menu" id="account-menu" role="group" aria-label={tr('nav.settings')}>
            <div class="identity">
              <span class="avatar avatar-large">{@render userIcon()}</span>
              <span class="identity-text">
                <strong>{$session.user.display_name}</strong>
                <span>{$session.user.email}</span>
              </span>
            </div>
            <label class="menu-field">
              <span class="menu-label">{tr('nav.language')}</span>
              <select class="control" value={$lang} onchange={chooseLanguage}>
                {#each LANGS as code}
                  <option value={code}>{LANG_LABELS[code]}</option>
                {/each}
              </select>
            </label>
            <a class="menu-action" href="/settings/api-keys">{tr('nav.api_keys')}</a>
            <button type="button" class="menu-action" onclick={signOut}>{tr('nav.logout')}</button>
          </div>
        {/if}
      {:else}
        <a class="account-trigger" href="/login" aria-label={tr('nav.login')}>
          <span class="avatar">{@render userIcon()}</span>
          <span class="account-name">{tr('nav.login')}</span>
        </a>
      {/if}
    </div>
  </div>
</header>

{#if !installDismissed && (installPrompt || iosHint)}
  <div class="install-banner" role="status">
    <span>{installPrompt ? tr('pwa.install_hint') : tr('pwa.ios_hint')}</span>
    {#if installPrompt}
      <button type="button" class="btn btn-primary" onclick={install}>{tr('pwa.install')}</button>
    {/if}
    <button type="button" class="btn btn-link" onclick={dismissInstall}>{tr('pwa.dismiss')}</button>
  </div>
{/if}

{#if $session?.totp_setup_required}
  <div class="setup-banner" role="status">
    <span>{tr('totp.banner')}</span>
    <a href="/totp">{tr('totp.enable')}</a>
  </div>
{/if}

<div class="workspace">
  <main id="main" class="shell-main" tabindex="-1">
    {#if isFullWidthPage}
      {@render children()}
    {:else}
      <div class="content-column">{@render children()}</div>
    {/if}
  </main>
</div>

{#if $loginRequired && $page.url.pathname !== '/login'}
  <LoginOverlay />
{/if}

<ToastRegion />
<ConfirmDialog />

<style>
  .install-banner {
    display: flex;
    gap: 0.7rem;
    align-items: center;
    flex-wrap: wrap;
    padding: 0.6rem var(--page-gutter);
    background: var(--surface-selected);
    color: var(--text);
    font-size: 0.88rem;
  }
  .install-banner .btn {
    min-height: 36px;
    padding: 0.3rem 0.8rem;
    font-size: 0.84rem;
  }
  .site-header {
    position: sticky;
    top: 0;
    z-index: var(--z-header);
    border-bottom: 1px solid var(--border);
    background: var(--header-surface);
    backdrop-filter: blur(12px);
  }
  .header-inner {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: center;
    column-gap: 8px;
    width: 100%;
    max-width: var(--page-max);
    min-height: 68px;
    margin-inline: auto;
    padding: 10px var(--page-gutter);
  }
  .brand {
    grid-column: 1;
    grid-row: 1;
    display: inline-flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    color: var(--text);
    text-decoration: none;
  }
  .brand-mark {
    flex: none;
    width: 34px;
    height: 34px;
  }
  .brand-name {
    overflow: hidden;
    font-family: var(--font-brand);
    font-size: 1.375rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.2;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .nav-toggle {
    grid-column: 2;
    grid-row: 1;
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    padding: 0;
    border: 0;
    border-radius: var(--radius-small);
    background: none;
    color: var(--text);
    cursor: pointer;
    transition: background-color var(--motion-quick);
  }
  .nav-toggle:hover {
    background: var(--surface-selected);
  }
  .site-nav {
    display: none;
    grid-column: 1 / -1;
    grid-row: 2;
    flex-direction: column;
    padding: 2px 0 8px;
  }
  .site-nav.open {
    display: flex;
  }
  .site-nav a {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    padding: 0 2px;
    color: var(--text);
    font-size: 0.95rem;
    font-weight: 500;
    text-decoration: none;
  }
  .site-nav a:hover {
    color: var(--accent);
  }
  .site-nav a[aria-current='page'] {
    color: var(--accent);
    font-weight: 700;
  }
  .account {
    grid-column: 3;
    grid-row: 1;
    position: relative;
    min-width: 0;
  }
  .account-trigger {
    display: inline-flex;
    gap: 8px;
    align-items: center;
    max-width: 14rem;
    min-height: 44px;
    padding: 4px 6px;
    border: 0;
    border-radius: var(--radius-small);
    background: none;
    color: var(--text);
    font: inherit;
    font-size: 0.88rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    transition: background-color var(--motion-quick);
  }
  .account-trigger:hover {
    background: var(--surface-selected);
  }
  .avatar {
    display: grid;
    place-items: center;
    flex: none;
    width: 1.9rem;
    height: 1.9rem;
    border-radius: 50%;
    background: var(--surface-selected);
    color: var(--accent);
  }
  .avatar-large {
    width: 2.15rem;
    height: 2.15rem;
  }
  .account-name {
    display: none;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .account-menu {
    position: absolute;
    top: calc(100% + 8px);
    right: 0;
    z-index: var(--z-menu);
    display: grid;
    gap: 0.85rem;
    width: min(19rem, calc(100vw - 2rem));
    max-height: calc(100dvh - 6rem);
    overflow-y: auto;
    padding: 0.9rem;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface-raised);
    color: var(--text);
    box-shadow: 0 18px 48px oklch(0.2 0.02 250 / 0.18);
    text-align: left;
  }
  .identity {
    display: flex;
    gap: 0.65rem;
    align-items: center;
    min-width: 0;
  }
  .identity-text {
    display: grid;
    min-width: 0;
    line-height: 1.35;
  }
  .identity-text strong,
  .identity-text span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .identity-text span {
    color: var(--text-secondary);
    font-size: 0.78rem;
    font-weight: 400;
  }
  .menu-field {
    display: grid;
    gap: 0.3rem;
  }
  .menu-label {
    color: var(--text-secondary);
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  .account-menu select {
    min-height: 40px;
    font-size: 0.86rem;
  }
  .menu-action {
    margin-top: 0.1rem;
    padding: 0.75rem 0 0;
    border: 0;
    border-top: 1px solid var(--border);
    background: none;
    color: var(--accent);
    font: inherit;
    font-weight: 600;
    text-align: left;
    text-decoration: none;
    cursor: pointer;
  }
  .menu-action:hover {
    text-decoration: underline;
  }
  button.menu-action {
    display: block;
    width: 100%;
  }
  .setup-banner {
    display: flex;
    gap: 0.75rem;
    flex-wrap: wrap;
    justify-content: center;
    align-items: center;
    padding: 0.6rem var(--page-gutter);
    background: var(--danger-soft);
    color: var(--text);
    font-size: 0.9rem;
  }
  .setup-banner a {
    color: var(--danger);
    font-weight: 600;
  }
  .workspace {
    width: 100%;
    max-width: var(--page-max);
    min-height: calc(100dvh - 68px);
    margin-inline: auto;
    background: var(--surface);
  }
  .shell-main {
    padding: var(--page-pad-top) var(--page-gutter) var(--page-pad-bottom);
  }
  .shell-main:focus {
    outline: none;
  }
  /* Ordinary pages keep a readable, always centered column; the editorial queue opts out
     and uses the full twelve-column page grid inside the same bounded workspace. */
  .content-column {
    width: 100%;
    max-width: var(--content-max);
    margin-inline: auto;
  }
  @media (min-width: 48rem) {
    .brand-mark {
      width: 42px;
      height: 42px;
    }
  }
  @media (min-width: 64rem) {
    .header-inner {
      display: flex;
      gap: 20px;
      min-height: 72px;
      padding-block: 0;
    }
    .workspace {
      min-height: calc(100dvh - 72px);
    }
    .nav-toggle {
      display: none;
    }
    .site-nav {
      display: flex;
      flex: 1;
      flex-direction: row;
      flex-wrap: wrap;
      justify-content: flex-end;
      align-items: center;
      gap: 0 2px;
      padding: 0;
    }
    .site-nav a {
      min-height: 46px;
      padding: 0 10px;
      font-size: 0.9rem;
    }
    .site-nav a[aria-current='page'] {
      text-decoration: underline;
      text-decoration-thickness: 2px;
      text-underline-offset: 10px;
    }
    .brand-name {
      font-size: 1.5rem;
    }
    .account-name {
      display: block;
    }
  }
</style>
