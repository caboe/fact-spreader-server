<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { getSession } from '$lib/api';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  let { children } = $props();
  const canAdmin = $derived(
    Boolean(
      $session?.user.permissions.some((permission) =>
        ['config:manage', 'users:manage', 'usage:read'].includes(permission),
      ),
    ),
  );
  // PROTOCOL §17.9: editors reach only the federation page from the admin layout.
  const canFederation = $derived(
    Boolean(
      $session?.user.permissions.some((permission) =>
        ['federation:manage', 'documents:review'].includes(permission),
      ),
    ),
  );
  const onFederationPage = $derived($page.url.pathname.startsWith('/admin/federation'));
  const allowed = $derived(canAdmin || (canFederation && onFederationPage));

  // The root layout owns the session and the sign-in overlay. A signed-out visitor is
  // covered by that overlay; an authenticated one without an admin permission sees the
  // notice below.
  onMount(async () => {
    if (!$session) {
      try {
        session.set(await getSession());
      } catch {
        session.set(null);
      }
    }
  });
</script>

<svelte:head><title>Admin · Fact Spreader</title></svelte:head>

<div class="admin">
  <nav class="tabs" aria-label="Admin">
    {#if canAdmin}
      <a href="/admin" aria-current={$page.url.pathname === '/admin' ? 'page' : undefined}
        >{tr('admin.overview')}</a
      >
      <a href="/admin/providers" aria-current={$page.url.pathname === '/admin/providers' ? 'page' : undefined}
        >{tr('admin.providers')}</a
      >
      <a href="/admin/roles" aria-current={$page.url.pathname === '/admin/roles' ? 'page' : undefined}
        >{tr('admin.roles')}</a
      >
      <a href="/admin/users" aria-current={$page.url.pathname === '/admin/users' ? 'page' : undefined}
        >{tr('admin.users')}</a
      >
      <a href="/admin/usage" aria-current={$page.url.pathname === '/admin/usage' ? 'page' : undefined}
        >{tr('admin.usage')}</a
      >
      <a href="/admin/settings" aria-current={$page.url.pathname === '/admin/settings' ? 'page' : undefined}
        >{tr('admin.settings')}</a
      >
      <a href="/admin/audit" aria-current={$page.url.pathname === '/admin/audit' ? 'page' : undefined}
        >{tr('admin.audit')}</a
      >
      <a href="/admin/curation" aria-current={$page.url.pathname === '/admin/curation' ? 'page' : undefined}
        >{tr('admin.curation')}</a
      >
      <a href="/admin/reindex" aria-current={$page.url.pathname === '/admin/reindex' ? 'page' : undefined}
        >{tr('admin.reindex')}</a
      >
    {/if}
    {#if canFederation}
      <a
        href="/admin/federation"
        aria-current={$page.url.pathname === '/admin/federation' ? 'page' : undefined}
        >{tr('admin.federation')}</a
      >
    {/if}
  </nav>

  {#if $session && !allowed}
    <p class="notice">{tr('admin.forbidden')}</p>
  {:else}
    <div class="content">{@render children()}</div>
  {/if}
</div>

<style>
  :global(.admin h1) {
    font-size: 1.6rem;
    line-height: 1.2;
    margin: 0 0 var(--page-title-gap);
  }
  .tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    margin-bottom: 1.5rem;
  }
  .tabs a {
    padding: 0.4rem 0.85rem;
    border-radius: 999px;
    text-decoration: none;
    color: var(--fs-text);
    background: var(--fs-surface);
    box-shadow: var(--fs-shadow-soft);
    font-size: 0.9rem;
  }
  .tabs a[aria-current='page'] {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-weight: 700;
  }
  .notice {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1rem;
  }
</style>
