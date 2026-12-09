<script lang="ts">
  import { ApiError, login, type SessionInfo } from '$lib/api';
  import { t } from '$lib/i18n';

  // One form for the sign-in page and for the overlay that covers a page whose session is
  // gone. The labels stay the same so password managers and tests keep working.
  let { onSuccess }: { onSuccess: (session: SessionInfo) => void | Promise<void> } = $props();
  const tr = $derived($t);

  let email = $state('');
  let password = $state('');
  let totp = $state('');
  let error = $state('');
  let busy = $state(false);

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    error = '';
    busy = true;
    try {
      await onSuccess(await login(email, password, totp));
    } catch (cause) {
      // The server deliberately answers wrong passwords and wrong TOTP codes with the
      // same code (no password oracle); show the translated shared wording, which
      // names all three factors, instead of the raw English backend detail.
      error =
        cause instanceof ApiError
          ? cause.code === 'invalid_credentials'
            ? tr('login.invalid_credentials')
            : cause.message
          : tr('login.failed');
    } finally {
      busy = false;
    }
  }
</script>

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

<style>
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
</style>
