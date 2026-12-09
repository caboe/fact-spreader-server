<script lang="ts">
  import { goto } from '$app/navigation';
  import { type SessionInfo, setupStatus } from '$lib/api';
  import { clearLoginPrompt } from '$lib/auth';
  import LoginForm from '$lib/LoginForm.svelte';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';
  const tr = $derived($t);

  // Until the first-run setup is complete, the administrator continues in the wizard. A
  // non-administrator gets no status (403) and lands in the app as before.
  async function landingAfterLogin(): Promise<string> {
    try {
      return (await setupStatus()).complete ? '/' : '/setup';
    } catch {
      return '/';
    }
  }

  async function complete(result: SessionInfo): Promise<void> {
    session.set(result);
    // A sign-in from the page itself has no overlay to close; this also covers a stale
    // overlay opened before the page was reached.
    clearLoginPrompt();
    await goto(result.totp_setup_required ? '/totp' : await landingAfterLogin());
  }
</script>

<svelte:head><title>{tr('login.title')} · Fact Spreader</title></svelte:head>

<section class="card">
  <h1>{tr('login.title')}</h1>
  <LoginForm onSuccess={complete} />
  <p class="meta"><a href="/setup">{tr('setup.title')}</a></p>
</section>

<style>
  .card {
    max-width: 26rem;
    margin: 2rem auto;
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow);
    padding: 1.75rem;
  }
  .meta {
    margin: 1rem 0 0;
    font-size: 0.85rem;
    color: var(--fs-muted);
  }
</style>
