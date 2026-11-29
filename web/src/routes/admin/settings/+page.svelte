<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    getBackupStatus,
    getBudgets,
    getDataFlow,
    getFourEyes,
    getRetention,
    listRoles,
    runRetention,
    setBudgets,
    setDataFlow,
    setFourEyes,
    type BackupStatus,
    type DataFlowPolicy,
    type FourEyesStatus,
    type RetentionStatus,
  } from '$lib/api';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  let policy = $state<DataFlowPolicy>({ allow_external: true, fallback_alias: null });
  let aliases = $state<string[]>([]);
  let budgets = $state<Record<string, string>>({});
  let error = $state('');
  let notice = $state('');
  let busy = $state(false);
  let fourEyes = $state<FourEyesStatus>({ enabled: false, source: 'environment' });
  let backup = $state<BackupStatus | null>(null);
  let retention = $state<RetentionStatus | null>(null);
  let retentionBusy = $state(false);
  let retentionError = $state('');
  let retentionNotice = $state('');

  onMount(load);

  async function load(): Promise<void> {
    try {
      const [flow, roles, roleBudgets, retentionStatus, fourEyesStatus, backupStatus] =
        await Promise.all([
          getDataFlow(),
          listRoles(),
          getBudgets(),
          getRetention(),
          getFourEyes(),
          getBackupStatus(),
        ]);
      policy = { allow_external: flow.allow_external, fallback_alias: flow.fallback_alias ?? null };
      aliases = roles.map((role) => role.alias);
      budgets = Object.fromEntries(
        aliases.map((alias) => [alias, (roleBudgets.roles ?? {})[alias]?.toString() ?? '']),
      );
      retention = retentionStatus;
      fourEyes = fourEyesStatus;
      backup = backupStatus;
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  async function runRetentionNow(dryRun: boolean): Promise<void> {
    if (!dryRun && !window.confirm(tr('admin.retention_confirm'))) return;
    retentionBusy = true;
    retentionError = '';
    retentionNotice = '';
    try {
      const report = await runRetention(dryRun);
      retentionNotice = tr(dryRun ? 'admin.retention_dry_done' : 'admin.retention_done', {
        contexts: report.contexts_redacted,
        events: report.job_events_deleted,
        jobs: report.jobs_deleted,
        usage: report.usage_events_rolled_up,
      });
      retention = await getRetention();
    } catch (cause) {
      retentionError = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      retentionBusy = false;
    }
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = true;
    error = '';
    notice = '';
    try {
      await setDataFlow(policy);
      fourEyes = await setFourEyes(fourEyes.enabled);
      const values: Record<string, number> = {};
      for (const [alias, value] of Object.entries(budgets)) {
        if (value !== '') values[alias] = Number(value);
      }
      await setBudgets(values);
      notice = tr('admin.saved');
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }
</script>

<h1>{tr('admin.settings')}</h1>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

<form onsubmit={save}>
  <section class="panel">
    <h2>{tr('admin.data_flow')}</h2>
    <label class="check">
      <input type="checkbox" bind:checked={policy.allow_external} />
      <span>{tr('admin.allow_external')}</span>
    </label>
    <label class="block">
      <span>{tr('admin.fallback')}</span>
      <select bind:value={policy.fallback_alias}>
        <option value={null}>{tr('admin.none')}</option>
        {#each aliases as alias}<option value={alias}>{alias}</option>{/each}
      </select>
    </label>
    <p class="hint">{tr('admin.data_flow_hint')}</p>
  </section>



  <section class="panel">
    <h2>{tr('admin.four_eyes')}</h2>
    <label class="check">
      <input type="checkbox" bind:checked={fourEyes.enabled} />
      <span>{tr('admin.four_eyes_enable')}</span>
    </label>
    <p class="hint">{tr('admin.four_eyes_hint')}</p>
    <p class="hint">
      {fourEyes.source === 'instance'
        ? tr('admin.four_eyes_source_instance')
        : tr('admin.four_eyes_source_environment')}
    </p>
  </section>

  <section class="panel">
    <h2>{tr('admin.budgets')}</h2>
    <div class="budgets">
      {#each aliases as alias}
        <label>
          <span>{alias}</span>
          <input type="number" min="0" step="0.01" bind:value={budgets[alias]} placeholder="∞" />
        </label>
      {/each}
    </div>
    <p class="hint">{tr('admin.budgets_hint')}</p>
  </section>

  <button type="submit" disabled={busy}>{tr('admin.save')}</button>
</form>

<section class="panel">
  <h2>{tr('admin.retention')}</h2>
  <p class="hint">{tr('admin.retention_hint')}</p>
  {#if retention}
    <p>
      {tr('admin.retention_periods', {
        contexts: retention.context_retention_days,
        jobs: retention.job_retention_days,
        events: retention.job_event_retention_days,
        usage: retention.usage_event_retention_days,
      })}
    </p>
    <p>
      {tr('admin.retention_due', {
        contexts: retention.contexts_due,
        events: retention.job_events_due,
        jobs: retention.jobs_due,
        usage: retention.usage_events_due,
      })}
    </p>
    <p class="hint">
      {retention.last_run_at
        ? tr('admin.retention_last', { date: new Date(retention.last_run_at).toLocaleString() }) +
          (retention.last_run?.dry_run ? ` · ${tr('admin.retention_dry_run')}` : '')
        : tr('admin.retention_never')}
    </p>
  {/if}
  {#if retentionError}<p class="error" role="alert">{retentionError}</p>{/if}
  {#if retentionNotice}<p class="ok" role="status">{retentionNotice}</p>{/if}
  <div class="actions">
    <button type="button" onclick={() => runRetentionNow(true)} disabled={retentionBusy}>
      {retentionBusy ? tr('admin.retention_running') : tr('admin.retention_dry_run')}
    </button>
    <button
      type="button"
      class="danger"
      onclick={() => runRetentionNow(false)}
      disabled={retentionBusy}
    >
      {tr('admin.retention_run')}
    </button>
  </div>
</section>

<section class="panel">
  <h2>{tr('admin.backups')}</h2>
  {#if backup?.last_backup_at}
    <p>{tr('admin.backup_last', { date: new Date(backup.last_backup_at).toLocaleString() })}</p>
    <p class="hint">
      {tr('admin.backup_counts', {
        documents: backup.documents ?? 0,
        versions: backup.raw_versions ?? 0,
        bytes: backup.raw_bytes ?? 0,
      })}
    </p>
    {#if backup.git_commit}
      <p class="hint">{tr('admin.backup_git', { commit: backup.git_commit.slice(0, 12) })}</p>
    {/if}
  {:else}
    <p>{tr('admin.backup_never')}</p>
  {/if}
  <p class="hint">{tr('admin.backup_hint')}</p>
</section>

<style>
  .panel {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1.2rem 1.35rem;
    margin-bottom: 1rem;
  }
  h2 {
    margin: 0 0 0.9rem;
    font-size: 1rem;
  }
  .check {
    display: flex;
    gap: 0.5rem;
    align-items: center;
    margin-bottom: 0.9rem;
  }
  .block {
    display: grid;
    gap: 0.3rem;
    max-width: 18rem;
    font-size: 0.85rem;
    margin-bottom: 0.75rem;
  }
  .budgets {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
    gap: 0.75rem;
  }
  .budgets label {
    display: grid;
    gap: 0.25rem;
    font-size: 0.85rem;
  }
  input,
  select {
    padding: 0.5rem 0.65rem;
    border-radius: 0.5rem;
    border: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
    background: var(--fs-bg);
    color: var(--fs-text);
    font: inherit;
  }
  input[type='checkbox'] {
    width: auto;
  }
  button {
    padding: 0.55rem 1.1rem;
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
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.6rem;
    margin-top: 0.9rem;
  }
  .danger {
    background: var(--fs-false);
    color: white;
  }
  .hint {
    color: var(--fs-muted);
    font-size: 0.85rem;
    margin: 0.5rem 0 0;
  }
  .error {
    color: var(--fs-false);
  }
  .ok {
    color: var(--fs-true);
  }
</style>
