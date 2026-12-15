<script lang="ts">
  import type { BulkActionView } from '$lib/api';
  import { redistributionLabel, t } from '$lib/i18n';

  interface Props {
    actions: BulkActionView[];
    onRetry: (action: BulkActionView) => void | Promise<void>;
    onDismiss: (action: BulkActionView) => void | Promise<void>;
  }

  let { actions, onRetry, onDismiss }: Props = $props();
  const tr = $derived($t);
  let pending = $state('');

  function actionLabel(action: BulkActionView): string {
    const setting = action.action;
    if (setting.kind === 'delete') return tr('editorial.bulk_action_delete');
    if (setting.kind === 'quality') {
      return tr('editorial.bulk_action_quality', { value: setting.source_quality });
    }
    if (setting.kind === 'redistribution') {
      return tr('editorial.bulk_action_redistribution', {
        value: redistributionLabel(tr, setting.redistribution),
      });
    }
    return tr('editorial.bulk_action_unknown');
  }

  function statusLabel(status: BulkActionView['status']): string {
    const keys: Partial<Record<BulkActionView['status'], string>> = {
      queued: 'editorial.bulk_status_queued',
      running: 'editorial.bulk_status_running',
      paused: 'editorial.bulk_status_paused',
      failed: 'editorial.bulk_status_failed',
    };
    const key = keys[status];
    return key ? tr(key) : status;
  }

  function statusTone(status: BulkActionView['status']): string {
    return status === 'failed' || status === 'paused' ? 'danger' : 'accent';
  }

  function errorText(action: BulkActionView): string {
    const code = action.error?.code;
    if (code === 'permission_revoked') return tr('editorial.bulk_error_permission_revoked');
    if (code === 'bulk_action_failed') return tr('editorial.bulk_error_failed');
    return action.error?.message || tr('editorial.bulk_error_unknown');
  }

  function processed(action: BulkActionView): number {
    return action.changed + action.skipped + action.failed;
  }

  function canResolve(action: BulkActionView): boolean {
    return action.status === 'failed' || action.status === 'paused';
  }

  async function retry(action: BulkActionView): Promise<void> {
    pending = `${action.id}:retry`;
    try {
      await onRetry(action);
    } finally {
      pending = '';
    }
  }

  async function dismiss(action: BulkActionView): Promise<void> {
    pending = `${action.id}:dismiss`;
    try {
      await onDismiss(action);
    } finally {
      pending = '';
    }
  }
</script>

{#if actions.length > 0}
  <section class="bulk-strip" aria-labelledby="bulk-strip-title">
    <h2 id="bulk-strip-title" class="section-label">{tr('editorial.bulk_progress_title')}</h2>
    <ul class="strip-list">
      {#each actions as action (action.id)}
        <li class="strip-item" data-status={action.status}>
          <div class="strip-item-head">
            <span class="strip-item-title">{actionLabel(action)}</span>
            <span class="status-badge" data-tone={statusTone(action.status)}>
              {statusLabel(action.status)}
            </span>
          </div>
          <p class="helper">
            {tr('editorial.bulk_progress_counts', {
              changed: action.changed,
              skipped: action.skipped,
              matched: action.matched,
            })}
          </p>
          {#if action.status === 'queued' || action.status === 'running'}
            <progress
              value={processed(action)}
              max={Math.max(action.matched, 1)}
              aria-label={`${tr('editorial.bulk_progress_aria')}: ${actionLabel(action)}`}
            ></progress>
          {/if}
          {#if canResolve(action)}
            <p class="warn helper" role="alert">{errorText(action)}</p>
            <div class="strip-actions">
              <button
                type="button"
                class="btn btn-secondary"
                aria-label={`${tr('editorial.bulk_retry')}: ${actionLabel(action)}`}
                onclick={() => retry(action)}
                disabled={pending.startsWith(`${action.id}:`)}
              >
                {pending === `${action.id}:retry`
                  ? tr('editorial.bulk_retrying')
                  : tr('editorial.bulk_retry')}
              </button>
              <button
                type="button"
                class="btn btn-secondary"
                aria-label={`${tr('editorial.dismiss')}: ${actionLabel(action)}`}
                onclick={() => dismiss(action)}
                disabled={pending.startsWith(`${action.id}:`)}
              >
                {tr('editorial.dismiss')}
              </button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  </section>
{/if}

<style>
  .bulk-strip {
    display: grid;
    gap: 10px;
    min-width: 0;
    margin-bottom: 18px;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface-raised);
    box-shadow: var(--panel-shadow);
  }
  .strip-list {
    display: grid;
    gap: 10px;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .strip-item {
    display: grid;
    gap: 8px;
    min-width: 0;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .strip-item-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .strip-item-title {
    font-size: 0.9rem;
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .strip-item progress {
    width: 100%;
    height: 5px;
    border: 0;
    border-radius: 4px;
    overflow: hidden;
    background: var(--progress-track);
  }
  .strip-item progress::-webkit-progress-bar {
    background: var(--progress-track);
  }
  .strip-item progress::-webkit-progress-value {
    background: var(--accent);
  }
  .strip-item progress::-moz-progress-bar {
    background: var(--accent);
  }
  .strip-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .helper {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.8rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .helper.warn {
    color: var(--danger);
  }
</style>
