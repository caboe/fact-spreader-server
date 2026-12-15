<script lang="ts">
  import { onDestroy, untrack } from 'svelte';
  import {
    ApiError,
    previewBulkAction,
    startBulkAction,
    type BulkActionKind,
    type BulkActionSelector,
    type BulkActionSetting,
    type BulkActionView,
    type Redistribution,
    type SourceGrade,
  } from '$lib/api';
  import { redistributionLabel, t } from '$lib/i18n';

  interface Props {
    mode: BulkActionKind;
    selector: BulkActionSelector;
    scopeKind: 'visible' | 'matching';
    selectedCount: number;
    loadedCount: number;
    totalCount: number;
    filterSummary?: string;
    singleTitle?: string;
    initialRedistribution?: Redistribution | '';
    onClose: () => void;
    onStarted: (action: BulkActionView) => void | Promise<void>;
  }

  let {
    mode,
    selector,
    scopeKind,
    selectedCount,
    loadedCount,
    totalCount,
    filterSummary = '',
    singleTitle = '',
    initialRedistribution = '',
    onClose,
    onStarted,
  }: Props = $props();

  const tr = $derived($t);
  const GRADES: SourceGrade[] = ['A', 'B', 'C', 'D'];
  const REDISTRIBUTIONS: Redistribution[] = ['metadata_only', 'excerpts_only', 'full_text'];

  let dialogEl = $state<HTMLDialogElement | null>(null);
  let quality = $state<SourceGrade | ''>('');
  let note = $state('');
  let redistribution = $state<Redistribution | ''>(untrack(() => initialRedistribution));
  let reason = $state('');
  let preview = $state<BulkActionView | null>(null);
  let previewKey = $state('');
  let previewing = $state(false);
  let starting = $state(false);
  let errorMessage = $state('');
  let closing = false;
  let alive = true;

  onDestroy(() => {
    alive = false;
  });

  // The dialog owns focus containment and the top layer once mounted; closing always
  // goes through close() so the parent can drop the dialog state exactly once.
  $effect(() => {
    if (dialogEl && !dialogEl.open) dialogEl.showModal();
  });

  function close(): void {
    if (closing) return;
    closing = true;
    if (dialogEl?.open) dialogEl.close();
    onClose();
  }

  function onDialogClose(): void {
    if (closing) return;
    closing = true;
    onClose();
  }

  function onCancel(event: Event): void {
    // Escape routes through the same close path; while a start is in flight keep the
    // dialog open so the outcome is shown in one place.
    event.preventDefault();
    if (starting) return;
    close();
  }

  const actionSetting = $derived<BulkActionSetting | null>((() => {
    if (mode === 'delete') return { kind: 'delete' };
    if (mode === 'quality') {
      return quality
        ? { kind: 'quality', source_quality: quality, note: note.trim() || null }
        : null;
    }
    if (redistribution && reason.trim()) {
      return { kind: 'redistribution', redistribution, reason: reason.trim() };
    }
    return null;
  })());
  const configKey = $derived(JSON.stringify(actionSetting));
  const previewCurrent = $derived(preview !== null && previewKey === configKey);
  const canPreview = $derived(actionSetting !== null && !previewing && !starting);
  const canStart = $derived(
    Boolean(preview && previewCurrent && preview.eligible > 0 && !starting && !previewing),
  );
  const skipReasons = $derived(
    Object.entries(preview?.skipped_reasons ?? {})
      .filter(([, count]) => count > 0)
      .sort(([left], [right]) => left.localeCompare(right)),
  );

  const title = $derived(
    mode === 'delete'
      ? tr('editorial.bulk_title_delete')
      : mode === 'quality'
        ? tr('editorial.bulk_title_quality')
        : tr('editorial.bulk_title_redistribution'),
  );
  const scopeText = $derived(
    singleTitle
      ? tr('editorial.bulk_scope_single', { title: singleTitle })
      : scopeKind === 'matching'
        ? tr('editorial.bulk_scope_matching', { total: totalCount, loaded: loadedCount })
        : tr('editorial.bulk_scope_visible', {
            selected: selectedCount,
            loaded: loadedCount,
            total: totalCount,
          }),
  );
  const startLabel = $derived(
    starting
      ? tr('editorial.bulk_starting')
      : mode === 'delete'
        ? tr('editorial.bulk_start_delete', { count: preview?.eligible ?? 0 })
        : mode === 'quality'
          ? tr('editorial.bulk_start_quality')
          : tr('editorial.bulk_start_redistribution'),
  );

  function skipReasonLabel(code: string): string {
    const key = `editorial.skip_${code}`;
    const label = tr(key);
    return label === key ? code : label;
  }

  function formatTime(value: string): string {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString();
  }

  async function runPreview(): Promise<void> {
    const setting = actionSetting;
    if (!setting || previewing || starting) return;
    previewing = true;
    errorMessage = '';
    try {
      const result = await previewBulkAction({ selector, action: setting });
      if (!alive) return;
      preview = result;
      previewKey = JSON.stringify(setting);
    } catch (cause) {
      if (!alive) return;
      preview = null;
      previewKey = '';
      errorMessage =
        cause instanceof ApiError ? cause.message : tr('editorial.bulk_preview_failed');
    } finally {
      if (alive) previewing = false;
    }
  }

  async function start(): Promise<void> {
    if (!preview || !previewCurrent || starting || previewing) return;
    starting = true;
    errorMessage = '';
    try {
      const result = await startBulkAction(preview.id);
      if (!alive) return;
      starting = false;
      close();
      await onStarted(result);
    } catch (cause) {
      if (!alive) return;
      starting = false;
      if (cause instanceof ApiError && cause.code === 'preview_expired') {
        errorMessage = tr('editorial.bulk_preview_expired');
        preview = null;
        previewKey = '';
      } else if (cause instanceof ApiError && cause.code === 'already_started') {
        errorMessage = tr('editorial.bulk_already_started');
        preview = null;
        previewKey = '';
      } else if (cause instanceof ApiError && cause.code === 'no_eligible_documents') {
        errorMessage = tr('editorial.bulk_no_eligible');
      } else {
        errorMessage =
          cause instanceof ApiError ? cause.message : tr('editorial.bulk_start_failed');
      }
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="bulk-dialog"
  aria-labelledby="bulk-dialog-title"
  aria-describedby={scopeKind === 'matching' && filterSummary
    ? 'bulk-dialog-scope bulk-dialog-filters'
    : 'bulk-dialog-scope'}
  oncancel={onCancel}
  onclose={onDialogClose}
>
  <div class="dialog-head">
    <h2 id="bulk-dialog-title">{title}</h2>
    <button
      type="button"
      class="dialog-close"
      aria-label={tr('common.close')}
      onclick={close}
      disabled={starting}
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

  <section class="scope-block" aria-labelledby="bulk-dialog-scope-label">
    <h3 id="bulk-dialog-scope-label" class="section-label">{tr('editorial.bulk_scope_label')}</h3>
    <p id="bulk-dialog-scope" class="scope-text">{scopeText}</p>
    {#if scopeKind === 'matching' && filterSummary}
      <p id="bulk-dialog-filters" class="scope-filters">
        {tr('editorial.bulk_scope_filters', { filters: filterSummary })}
      </p>
    {/if}
  </section>

  <section class="configure-block" aria-labelledby="bulk-dialog-configure-label">
    <h3 id="bulk-dialog-configure-label" class="section-label">{tr('editorial.bulk_configure')}</h3>
    {#if mode === 'delete'}
      <p class="dialog-warning" role="note">{tr('editorial.bulk_delete_warning')}</p>
    {:else if mode === 'quality'}
      <div class="form-grid">
        <label class="field">
          <span class="field-label">{tr('editorial.source_quality')}</span>
          <select class="control" bind:value={quality} required>
            <option value="">{tr('editorial.quality_choose')}</option>
            {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
          </select>
        </label>
        <label class="field">
          <span class="field-label">{tr('editorial.note')}</span>
          <input class="control" type="text" maxlength="1000" bind:value={note} />
        </label>
      </div>
      <p class="helper">{tr('editorial.bulk_quality_hint')}</p>
    {:else}
      <div class="form-grid">
        <label class="field">
          <span class="field-label">{tr('editorial.redistribution')}</span>
          <select class="control" bind:value={redistribution} required>
            <option value="">{tr('editorial.redistribution_choose')}</option>
            {#each REDISTRIBUTIONS as value}
              <option value={value}>{redistributionLabel(tr, value)}</option>
            {/each}
          </select>
        </label>
        <label class="field">
          <span class="field-label">{tr('editorial.reason')}</span>
          <input
            class="control"
            type="text"
            maxlength="1000"
            required
            aria-describedby="bulk-reason-help"
            bind:value={reason}
          />
        </label>
        <p id="bulk-reason-help" class="helper">{tr('editorial.bulk_reason_required')}</p>
      </div>
      <p class="dialog-warning" role="note">{tr('editorial.bulk_redistribution_warning')}</p>
    {/if}
  </section>

  <section class="preview-block" aria-labelledby="bulk-dialog-preview-label">
    <div class="preview-head">
      <h3 id="bulk-dialog-preview-label" class="section-label">
        {tr('editorial.bulk_preview_title')}
      </h3>
      <button type="button" class="btn btn-secondary" onclick={runPreview} disabled={!canPreview}>
        {previewing
          ? tr('editorial.bulk_previewing')
          : preview
            ? tr('editorial.bulk_preview_again')
            : tr('editorial.bulk_preview')}
      </button>
    </div>
    <div class="preview-result" aria-live="polite">
      {#if preview}
        <dl class="preview-counts">
          <div class="preview-count">
            <dt>{tr('editorial.bulk_matched')}</dt>
            <dd>{preview.matched}</dd>
          </div>
          <div class="preview-count">
            <dt>{tr('editorial.bulk_eligible')}</dt>
            <dd>{preview.eligible}</dd>
          </div>
          <div class="preview-count">
            <dt>{tr('editorial.bulk_skipped')}</dt>
            <dd>{preview.skipped}</dd>
          </div>
        </dl>
        {#if skipReasons.length > 0}
          <ul class="skip-reasons" aria-label={tr('editorial.bulk_skipped_reasons')}>
            {#each skipReasons as [code, count]}
              <li>
                <span>{skipReasonLabel(code)}</span>
                <strong>{count}</strong>
              </li>
            {/each}
          </ul>
        {/if}
        {#if preview.eligible === 0}
          <p class="helper warn">{tr('editorial.bulk_no_eligible')}</p>
        {/if}
        {#if preview.mode === 'background'}
          <p class="background-notice">{tr('editorial.bulk_background_notice')}</p>
        {/if}
        {#if preview.expires_at}
          <p class="helper">
            {tr('editorial.bulk_preview_expires', { time: formatTime(preview.expires_at) })}
          </p>
        {/if}
      {:else}
        <p class="helper">{tr('editorial.bulk_confirm_hint')}</p>
      {/if}
      {#if preview && !previewCurrent}
        <p class="helper warn">{tr('editorial.bulk_preview_stale')}</p>
      {/if}
    </div>
  </section>

  {#if errorMessage}
    <p class="dialog-error" role="alert">{errorMessage}</p>
  {/if}

  <div class="dialog-actions">
    <button type="button" class="btn btn-secondary" onclick={close} disabled={starting}>
      {tr('common.cancel')}
    </button>
    <button
      type="button"
      class="btn"
      class:btn-danger={mode === 'delete'}
      class:btn-primary={mode !== 'delete'}
      onclick={start}
      disabled={!canStart}
    >
      {startLabel}
    </button>
  </div>
</dialog>

<style>
  .bulk-dialog {
    width: min(620px, calc(100% - 32px));
    margin: auto;
    max-height: min(80dvh, 760px);
    padding: 24px;
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface-raised);
    color: var(--text);
    box-shadow: 0 24px 70px oklch(0.2 0.02 250 / 0.28);
  }
  .bulk-dialog::backdrop {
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
    font-family: var(--font-display);
    font-size: 1.875rem;
    line-height: 1.2;
    overflow-wrap: anywhere;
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
  .dialog-close:hover:not(:disabled) {
    background: var(--surface-selected);
    color: var(--text);
  }
  .dialog-close:disabled {
    opacity: 0.48;
    cursor: not-allowed;
  }
  .scope-block,
  .configure-block,
  .preview-block {
    display: grid;
    gap: 10px;
    min-width: 0;
    margin-top: 18px;
  }
  .scope-block {
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .scope-text {
    margin: 0;
    font-size: 0.9rem;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }
  .scope-filters {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.84rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .background-notice {
    margin: 0;
    padding: 12px 14px;
    border: 1px solid var(--accent);
    border-radius: var(--radius-small);
    background: var(--surface-selected);
    color: var(--text);
    font-size: 0.86rem;
    font-weight: 600;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }
  .form-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
  .dialog-warning {
    margin: 0;
    padding: 12px 14px;
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-small);
    background: var(--danger-soft);
    font-size: 0.86rem;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }
  .preview-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .preview-result {
    display: grid;
    gap: 10px;
    min-width: 0;
  }
  .preview-counts {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0;
    margin: 0;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .preview-count {
    display: grid;
    gap: 2px;
    justify-items: center;
    min-width: 0;
    padding: 12px 8px;
    border-left: 1px solid var(--border);
    text-align: center;
  }
  .preview-count:first-child {
    border-left: 0;
  }
  .preview-count dt {
    color: var(--text-secondary);
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.095em;
    text-transform: uppercase;
  }
  .preview-count dd {
    margin: 0;
    font-family: var(--font-display);
    font-size: 2rem;
    font-variant-numeric: lining-nums;
    line-height: 1.1;
  }
  .skip-reasons {
    display: grid;
    gap: 6px;
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: 0.86rem;
  }
  .skip-reasons li {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    padding: 6px 10px;
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .skip-reasons strong {
    font-variant-numeric: tabular-nums;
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
  .dialog-error {
    margin: 18px 0 0;
    padding: 12px 14px;
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-small);
    background: var(--danger-soft);
    color: var(--danger);
    font-size: 0.86rem;
    font-weight: 600;
    line-height: 1.5;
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
    .bulk-dialog {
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
    .preview-head .btn {
      width: 100%;
    }
  }
</style>
