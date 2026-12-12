<script lang="ts">
  import { confirmRequest, settleConfirm } from '$lib/ui';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  let dialogEl = $state<HTMLDialogElement | null>(null);

  // The dialog element only exists while a request is pending; open it once it is bound.
  $effect(() => {
    if ($confirmRequest && dialogEl && !dialogEl.open) dialogEl.showModal();
  });

  // Escape and the close button both cancel; a confirmed action is the only path that
  // resolves true. The native dialog handles focus containment and the top layer.
  function onCancel(event: Event): void {
    event.preventDefault();
    settleConfirm(false);
  }
</script>

{#if $confirmRequest}
  <dialog
    bind:this={dialogEl}
    class="confirm-dialog"
    aria-labelledby="confirm-title"
    aria-describedby={$confirmRequest.message ? 'confirm-message' : undefined}
    oncancel={onCancel}
    onclose={() => settleConfirm(false)}
  >
    <div class="dialog-head">
      <h2 id="confirm-title">{$confirmRequest.title}</h2>
      <button
        type="button"
        class="dialog-close"
        aria-label={tr('common.close')}
        onclick={() => settleConfirm(false)}
      >
        <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
          <path
            d="M3 3l10 10M13 3L3 13"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          ></path>
        </svg>
      </button>
    </div>
    {#if $confirmRequest.message}
      <p id="confirm-message" class="dialog-message">{$confirmRequest.message}</p>
    {/if}
    <div class="dialog-actions">
      <button type="button" class="btn btn-secondary" onclick={() => settleConfirm(false)}>
        {$confirmRequest.cancelLabel ?? tr('common.cancel')}
      </button>
      <button
        type="button"
        class="btn"
        class:btn-danger={$confirmRequest.danger}
        class:btn-primary={!$confirmRequest.danger}
        onclick={() => settleConfirm(true)}
      >
        {$confirmRequest.confirmLabel ?? tr('common.confirm')}
      </button>
    </div>
  </dialog>
{/if}

<style>
  .confirm-dialog {
    width: min(620px, calc(100% - 32px));
    margin: auto;
    max-height: min(80dvh, 760px);
    padding: 24px;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface-raised);
    color: var(--text);
    box-shadow: 0 24px 70px oklch(0.2 0.02 250 / 0.28);
    overflow: auto;
  }
  .confirm-dialog::backdrop {
    background: var(--dialog-backdrop);
    backdrop-filter: blur(3px);
  }
  .dialog-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }
  h2 {
    margin: 0;
    font-size: 1.875rem;
    line-height: 1.2;
  }
  .dialog-close {
    display: grid;
    place-items: center;
    flex: none;
    width: 44px;
    height: 44px;
    margin: -8px -8px 0 0;
    padding: 0;
    border: 0;
    border-radius: var(--radius-small);
    background: none;
    color: var(--text-secondary);
    cursor: pointer;
  }
  .dialog-close:hover {
    background: var(--surface-selected);
    color: var(--text);
  }
  .dialog-message {
    margin: 18px 0 0;
    font-size: 0.95rem;
    line-height: 1.6;
    overflow-wrap: anywhere;
  }
  .dialog-actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 12px;
    margin-top: 24px;
  }
  @media (max-width: 30rem) {
    .confirm-dialog {
      padding: 18px;
    }
    .dialog-actions {
      display: grid;
      grid-template-columns: 1fr;
      gap: 10px;
    }
    .dialog-actions .btn {
      width: 100%;
    }
  }
</style>
