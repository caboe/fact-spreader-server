<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/stores';
  import type { SessionInfo } from '$lib/api';
  import {
    clearLoginPrompt,
    loginExpired,
    loginRequired,
    requiresLogin,
  } from '$lib/auth';
  import LoginForm from '$lib/LoginForm.svelte';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';
  const tr = $derived($t);

  let dialog = $state<HTMLDialogElement | null>(null);

  // A native modal dialog gives the focus trap, the inert page behind it and the
  // `::backdrop` for free; the state store decides whether it is open.
  $effect(() => {
    const element = dialog;
    if (!element) return;
    if ($loginRequired && !element.open) element.showModal();
    if (!$loginRequired && element.open) element.close();
  });

  async function complete(result: SessionInfo): Promise<void> {
    session.set(result);
    clearLoginPrompt();
    if (result.totp_setup_required) {
      await goto('/totp');
      return;
    }
    // The page behind the overlay rendered without a session. Reloading fetches it again
    // with the new one and keeps the address the visitor came for, including a deep link.
    if (requiresLogin($page.url.pathname)) window.location.reload();
  }

  // Closing without signing in is allowed, but a page that needs a session would stay
  // broken behind the overlay; send the visitor to the page that works signed out.
  function dismiss(): void {
    const protectedPage = requiresLogin($page.url.pathname);
    clearLoginPrompt();
    if (protectedPage) void goto('/');
  }

  function cancel(event: Event): void {
    // Escape would close the native dialog directly and leave the page in its broken
    // signed-out state; route it through the same action as the close button.
    event.preventDefault();
    dismiss();
  }
</script>

<dialog
  bind:this={dialog}
  class="login-dialog"
  aria-labelledby="login-dialog-title"
  aria-describedby="login-dialog-body"
  oncancel={cancel}
>
  <h2 id="login-dialog-title">
    {$loginExpired ? tr('login.expired_title') : tr('login.required_title')}
  </h2>
  <p id="login-dialog-body" class="body">
    {$loginExpired ? tr('login.expired_body') : tr('login.required_body')}
  </p>
  <LoginForm onSuccess={complete} />
  <button type="button" class="dismiss" onclick={dismiss}>
    {requiresLogin($page.url.pathname) ? tr('login.to_start') : tr('login.dismiss')}
  </button>
</dialog>

<style>
  .login-dialog {
    /* Tailwind's preflight zeroes the UA margins that centre a native dialog. */
    position: fixed;
    inset: 0;
    margin: auto;
    width: min(26rem, calc(100vw - 2rem));
    max-height: calc(100dvh - 2rem);
    overflow-y: auto;
    padding: 1.75rem;
    border: 1px solid var(--fs-border);
    border-radius: var(--fs-radius);
    background: var(--fs-surface);
    color: var(--fs-text);
    box-shadow: var(--fs-shadow);
  }
  .login-dialog::backdrop {
    background: rgba(15, 23, 42, 0.55);
  }
  h2 {
    margin: 0 0 0.4rem;
    font-size: 1.25rem;
    line-height: 1.25;
  }
  .body {
    margin: 0 0 1.1rem;
    color: var(--fs-muted);
    font-size: 0.92rem;
  }
  .dismiss {
    margin-top: 1rem;
    padding: 0;
    border: none;
    background: none;
    color: var(--fs-accent);
    font: inherit;
    font-size: 0.9rem;
    cursor: pointer;
  }
  .dismiss:hover {
    text-decoration: underline;
  }
  .dismiss:focus-visible {
    outline: 2px solid var(--fs-accent);
    outline-offset: 2px;
  }
</style>
