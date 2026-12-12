<script lang="ts">
  import { toasts } from '$lib/ui';

  // One live region for the whole application: messages are announced without moving
  // focus or blocking the page (design requirements §7.7, §9).
</script>

<div class="toast-region" role="status" aria-live="polite">
  {#each $toasts as toast (toast.id)}
    <p class="toast" data-tone={toast.tone}>{toast.text}</p>
  {/each}
</div>

<style>
  .toast-region {
    position: fixed;
    left: 50%;
    bottom: max(20px, env(safe-area-inset-bottom));
    z-index: var(--z-toast);
    display: grid;
    gap: 0.5rem;
    width: max-content;
    max-width: calc(100% - 32px);
    transform: translateX(-50%);
    pointer-events: none;
  }
  .toast {
    margin: 0;
    padding: 0.65rem 1rem;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--text);
    color: var(--surface-raised);
    font-size: 0.86rem;
    font-weight: 500;
    line-height: 1.4;
    text-align: center;
    overflow-wrap: anywhere;
    box-shadow: var(--panel-shadow);
    animation: toast-in var(--motion-toast) ease-out;
  }
  .toast[data-tone='danger'] {
    background: var(--danger);
    border-color: var(--danger);
  }
  .toast[data-tone='success'] {
    background: var(--approved-text);
    border-color: var(--approved-text);
  }
  @keyframes toast-in {
    from {
      opacity: 0;
      transform: translateY(0.4rem);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .toast {
      animation: none;
    }
  }
</style>
