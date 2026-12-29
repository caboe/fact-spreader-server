<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    getBackupStatus,
    getBudgets,
    getDataFlow,
    getDirectIndex,
    getFourEyes,
    getGatePolicy,
    getInstanceBudget,
    getInterpretationPolicy,
    getRetention,
    listRoles,
    runRetention,
    setBudgets,
    setDataFlow,
    setDirectIndex,
    setFourEyes,
    setGatePolicy,
    setInstanceBudget,
    setInterpretationPolicy,
    type BackupStatus,
    type InterpretationPolicyState,
    type DataFlowPolicy,
    type DirectIndexPolicy,
    type FourEyesStatus,
    type GatePolicy,
    type InstanceBudgetStatus,
    type RetentionStatus,
    type SourceGrade,
  } from '$lib/api';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  let policy = $state<DataFlowPolicy>({ allow_external: true, fallback_alias: null });
  let aliases = $state<string[]>([]);
  let budgets = $state<Record<string, string>>({});
  let instanceBudget = $state<InstanceBudgetStatus | null>(null);
  let instanceBudgetValue = $state('');
  let error = $state('');
  let notice = $state('');
  let busy = $state(false);
  let fourEyes = $state<FourEyesStatus>({ enabled: false, source: 'environment' });
  let gate = $state<GatePolicy | null>(null);
  let gateMinQuality = $state<SourceGrade>('B');
  let gateNote = $state('');
  let interpPolicy = $state<InterpretationPolicyState | null>(null);
  let interpAsEvidence = $state(false);
  let interpBaseline = $state(false);
  let interpNote = $state('');
  // The note is never returned by GET, so the baseline after a load is always empty.
  let gateBaseline = $state<{ min_quality: SourceGrade; note: string }>({
    min_quality: 'B',
    note: '',
  });
  let directIndex = $state<DirectIndexPolicy | null>(null);
  let directIndexEnabled = $state(false);
  let directIndexNote = $state('');
  let directIndexBaseline = $state(false);
  let backup = $state<BackupStatus | null>(null);
  let retention = $state<RetentionStatus | null>(null);
  let retentionBusy = $state(false);
  let retentionError = $state('');
  let retentionNotice = $state('');

  onMount(load);

  async function load(): Promise<void> {
    try {
      const [
        flow,
        roles,
        roleBudgets,
        retentionStatus,
        fourEyesStatus,
        backupStatus,
        instanceBudgetStatus,
        gatePolicy,
        directIndexPolicy,
        interpPolicyState,
      ] = await Promise.all([
        getDataFlow(),
        listRoles(),
        getBudgets(),
        getRetention(),
        getFourEyes(),
        getBackupStatus(),
        getInstanceBudget(),
        getGatePolicy(),
        getDirectIndex(),
        getInterpretationPolicy(),
      ]);
      policy = { allow_external: flow.allow_external, fallback_alias: flow.fallback_alias ?? null };
      aliases = roles.map((role) => role.alias);
      budgets = Object.fromEntries(
        aliases.map((alias) => [alias, (roleBudgets.roles ?? {})[alias]?.toString() ?? '']),
      );
      instanceBudget = instanceBudgetStatus;
      instanceBudgetValue = instanceBudgetStatus.monthly_budget_usd.toString();
      retention = retentionStatus;
      fourEyes = fourEyesStatus;
      gate = gatePolicy;
      gateMinQuality = gatePolicy.min_quality;
      gateNote = '';
      gateBaseline = { min_quality: gatePolicy.min_quality, note: '' };
      directIndex = directIndexPolicy;
      directIndexEnabled = directIndexPolicy.enabled;
      interpPolicy = interpPolicyState;
      interpAsEvidence = interpPolicyState.policy === 'evidence';
      interpBaseline = interpAsEvidence;
      interpNote = '';
      directIndexNote = '';
      directIndexBaseline = directIndexPolicy.enabled;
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
    // A save that leaves the gate alone writes no audit row, so a budget edit stays a
    // budget edit. Saving C or D weakens every verdict on the instance, so it is
    // confirmed with the same warning the panel shows.
    const gateChanged =
      gateMinQuality !== gateBaseline.min_quality || gateNote !== gateBaseline.note;
    const lowersMinimum = gateMinQuality === 'C' || gateMinQuality === 'D';
    if (gateChanged && lowersMinimum && !window.confirm(tr('admin.gate_warning'))) return;
    const directIndexChanged =
      directIndex !== null &&
      (directIndexEnabled !== directIndexBaseline || directIndexNote.trim() !== '');
    const interpChanged = interpAsEvidence !== interpBaseline;
    busy = true;
    error = '';
    notice = '';
    try {
      await setDataFlow(policy);
      if (gateChanged) gate = await setGatePolicy(gateMinQuality, gateNote);
      if (interpChanged)
        interpPolicy = await setInterpretationPolicy(
          interpAsEvidence ? 'evidence' : 'context_only',
          interpNote.trim() || undefined,
        );
      if (directIndexChanged) {
        directIndex = await setDirectIndex(
          directIndexEnabled,
          directIndexNote.trim() || undefined,
        );
      }
      fourEyes = await setFourEyes(fourEyes.enabled);
      instanceBudget = await setInstanceBudget(Number(instanceBudgetValue));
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

<header class="page-head">
  <h1>{tr('admin.settings')}</h1>
  <p class="hint">{tr('admin.settings_intro')}</p>
</header>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

<h2 class="section-heading">{tr('admin.policies')}</h2>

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
    <h2>{tr('admin.gate')}</h2>
    <label class="block">
      <span>{tr('admin.gate_min_quality')}</span>
      <select bind:value={gateMinQuality}>
        <option value="A">{tr('admin.gate_grade_a')}</option>
        <option value="B">{tr('admin.gate_grade_b')}</option>
        <option value="C">{tr('admin.gate_grade_c')}</option>
        <option value="D">{tr('admin.gate_grade_d')}</option>
      </select>
    </label>
    <p class="hint">{tr('admin.gate_hint')}</p>
    {#if gateMinQuality === 'C' || gateMinQuality === 'D'}
      <p class="warn" role="status">{tr('admin.gate_warning')}</p>
    {/if}
    <label class="block">
      <span>{tr('admin.gate_note')}</span>
      <input type="text" bind:value={gateNote} />
    </label>
    <p class="hint">{tr('admin.gate_note_hint')}</p>
    {#if gate}
      <p class="hint">
        {#if gate.updated_at}
          {tr('admin.gate_source', {
            user: gate.updated_by ?? '—',
            date: new Date(gate.updated_at).toLocaleString(),
          })}
        {:else}
          {tr('admin.gate_default')}
        {/if}
      </p>
    {/if}
  </section>

  <section class="panel">
    <h2>{tr('admin.interpretations')}</h2>
    <label class="check">
      <input type="checkbox" bind:checked={interpAsEvidence} />
      <span>{tr('admin.interpretations_evidence')}</span>
    </label>
    <p class="hint">{tr('admin.interpretations_hint')}</p>
    {#if interpAsEvidence}
      <p class="warn" role="status">{tr('admin.interpretations_warning')}</p>
    {/if}
    <label class="block">
      <span>{tr('admin.gate_note')}</span>
      <input type="text" bind:value={interpNote} />
    </label>
    <p class="hint">{tr('admin.gate_note_hint')}</p>
    {#if interpPolicy?.updated_at}
      <p class="hint">
        {tr('admin.gate_source', {
          user: interpPolicy.updated_by ?? '—',
          date: new Date(interpPolicy.updated_at).toLocaleString(),
        })}
      </p>
    {/if}
  </section>

  <section class="panel">
    <h2>{tr('admin.direct_index')}</h2>
    <label class="check">
      <input type="checkbox" bind:checked={directIndexEnabled} />
      <span>{tr('admin.direct_index_enable')}</span>
    </label>
    <p class="hint">{tr('admin.direct_index_hint')}</p>
    {#if directIndexEnabled}
      <p class="warn" role="status">{tr('admin.direct_index_warning')}</p>
    {/if}
    {#if directIndex}
      {#if directIndex.enabled && !directIndex.effective && directIndex.suspended_reason === 'four_eyes'}
        <p class="warn" role="status">{tr('admin.direct_index_suspended')}</p>
      {/if}
      <p class="hint">
        {#if directIndex.updated_at}
          {tr('admin.direct_index_source', {
            user: directIndex.updated_by ?? '—',
            date: new Date(directIndex.updated_at).toLocaleString(),
          })}
        {:else}
          {tr('admin.direct_index_default')}
        {/if}
      </p>
    {/if}
    <label class="block">
      <span>{tr('admin.direct_index_note')}</span>
      <input type="text" bind:value={directIndexNote} />
    </label>
    <p class="hint">{tr('admin.direct_index_note_hint')}</p>
    <p class="hint"><a href="/admin/users">{tr('admin.direct_index_users_link')}</a></p>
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
    <label class="block instance-budget">
      <span>{tr('admin.instance_budget')}</span>
      <input
        type="number"
        min="1"
        step="0.01"
        required
        bind:value={instanceBudgetValue}
      />
    </label>
    {#if instanceBudget}
      <p class="hint">
        {tr('admin.budget_spent', {
          spent: instanceBudget.spent_usd.toFixed(2),
          remaining: instanceBudget.remaining_usd.toFixed(2),
        })}
      </p>
    {/if}
    <p class="hint">{tr('admin.instance_budget_hint')}</p>
    <h3>{tr('admin.role_budgets')}</h3>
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

  <div class="form-actions">
    <p class="hint" id="save-scope">{tr('admin.save_scope')}</p>
    <button type="submit" disabled={busy} aria-describedby="save-scope">
      {busy ? tr('admin.saving') : tr('admin.save_policies')}
    </button>
  </div>
</form>

<h2 class="section-heading">{tr('admin.operations')}</h2>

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
        audit: retention.audit_retention_days,
      })}
    </p>
    <p>
      {tr('admin.retention_due', {
        contexts: retention.contexts_due,
        events: retention.job_events_due,
        jobs: retention.jobs_due,
        usage: retention.usage_events_due,
        audit: retention.audit_entries_due,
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
  .page-head {
    margin: 0 0 1rem;
  }
  h1 {
    font-size: 1.6rem;
    line-height: 1.2;
    margin: 0 0 var(--page-title-gap);
  }
  .section-heading {
    font-size: 0.8rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--fs-muted);
    margin: 0.4rem 0 0.7rem;
  }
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
  h3 {
    margin: 0.6rem 0 0.6rem;
    font-size: 0.92rem;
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
  .instance-budget {
    max-width: 18rem;
    margin-bottom: 0.3rem;
  }
  .form-actions {
    display: flex;
    align-items: center;
    gap: 1rem;
    flex-wrap: wrap;
    margin: 0 0 1.6rem;
  }
  .form-actions .hint {
    margin: 0;
    max-width: 42rem;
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
  .warn {
    color: var(--fs-warn, #b45309);
    font-weight: 600;
  }
</style>
