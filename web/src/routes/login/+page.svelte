<script lang="ts">
  import { goto } from '$app/navigation';
  import { ApiError, login, setupStatus } from '$lib/api';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';
  const tr = $derived($t);

  let email = $state('');
  let password = $state('');
  let totp = $state('');
  let error = $state('');
  let busy = $state(false);

  // Until the first-run setup is complete, the administrator continues in the wizard. A
  // non-administrator gets no status (403) and lands in the app as before.
  async function landingAfterLogin(): Promise<string> {
    try {
      return (await setupStatus()).complete ? '/' : '/setup';
    } catch {
      return '/';
    }
  }

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    error = '';
    busy = true;
    try {
      const result = await login(email, password, totp);
      session.set(result);
      goto(result.totp_setup_required ? '/totp' : await landingAfterLogin());
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('login.failed');
    } finally {
      busy = false;
    }
  }
</script>

<svelte:head><title>{tr('login.title')} · Fact Spreader</title></svelte:head>

<section class="card">
  <h1>{tr('login.title')}</h1>
  <form onsubmit={submit}>
    <label>
      <span>{tr('login.email')}</span>
      <input type="email" autocomplete="username" bind:value={email} required />
    </label>
    <label>
      <span>{tr('login.password')}</span>
      <input type="password" autocomplete="current-password" bind:value={password} required />
    </label>
    <label>
      <span>{tr('login.totp')}</span>
      <input
        id="totp"
        name="totp"
        type="text"
        inputmode="numeric"
        autocomplete="one-time-code"
        spellcheck="false"
        autocapitalize="off"
        bind:value={totp}
        maxlength="64"
      />
    </label>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <button type="submit" disabled={busy}>{busy ? tr('common.loading') : tr('login.submit')}</button>
  </form>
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
  form {
    display: grid;
    gap: 1rem;
  }
  label {
    display: grid;
    gap: 0.3rem;
    font-size: 0.9rem;
  }
  input {
    padding: 0.55rem 0.7rem;
    border-radius: 0.5rem;
    border: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
    background: var(--fs-bg);
    color: var(--fs-text);
    font: inherit;
  }
  button {
    padding: 0.6rem 1rem;
    border-radius: 0.5rem;
    border: none;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.6;
    cursor: wait;
  }
  .error {
    color: var(--fs-false);
    margin: 0;
  }
  .meta {
    margin: 1rem 0 0;
    font-size: 0.85rem;
    color: var(--fs-muted);
  }
</style>
