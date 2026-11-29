<script lang="ts">
  import { onMount } from 'svelte';
  import { ApiError, listAudit, type AuditEntry, type AuditPage } from '$lib/api';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  let data = $state<AuditPage>({ items: [], total: 0, limit: 50, offset: 0 });
  let action = $state('');
  let actorId = $state('');
  let objectType = $state('');
  let loading = $state(false);
  let error = $state('');

  const pages = $derived(Math.max(1, Math.ceil(data.total / data.limit)));
  const pageNumber = $derived(Math.floor(data.offset / data.limit) + 1);

  onMount(() => load(0));

  async function load(offset: number): Promise<void> {
    loading = true;
    error = '';
    try {
      data = await listAudit({
        action: action.trim() || undefined,
        actor_id: actorId.trim() || undefined,
        object_type: objectType.trim() || undefined,
        limit: data.limit,
        offset,
      });
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      loading = false;
    }
  }

  function applyFilters(event: SubmitEvent): void {
    event.preventDefault();
    void load(0);
  }

  function detailText(entry: AuditEntry): string {
    return Object.keys(entry.detail ?? {}).length === 0 ? '—' : JSON.stringify(entry.detail);
  }
</script>

<h1>{tr('admin.audit')}</h1>
<p class="intro">{tr('admin.audit_hint')}</p>
{#if error}<p class="error" role="alert">{error}</p>{/if}

<form class="filters" onsubmit={applyFilters}>
  <label class="field">
    <span>{tr('admin.audit_action')}</span>
    <input type="text" bind:value={action} placeholder="retention" />
  </label>
  <label class="field">
    <span>{tr('admin.audit_actor')}</span>
    <input type="text" bind:value={actorId} placeholder="usr_" />
  </label>
  <label class="field">
    <span>{tr('admin.audit_object_type')}</span>
    <input type="text" bind:value={objectType} placeholder="document" />
  </label>
  <button type="submit" disabled={loading}>{tr('admin.audit_filter')}</button>
</form>

<section class="panel">
  <p class="meta">{tr('admin.audit_total', { count: data.total })}</p>
  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th>{tr('admin.audit_when')}</th>
          <th>{tr('admin.audit_action')}</th>
          <th>{tr('admin.audit_actor')}</th>
          <th>{tr('admin.audit_object')}</th>
          <th>{tr('admin.audit_detail')}</th>
        </tr>
      </thead>
      <tbody>
        {#each data.items as entry}
          <tr>
            <td class="time">{new Date(entry.created_at).toLocaleString()}</td>
            <td><span class="action">{entry.action}</span></td>
            <td>
              {entry.actor_id ?? entry.actor_type}
              <div class="meta">{entry.actor_type}</div>
            </td>
            <td>
              {entry.object_type ?? '—'}
              {#if entry.object_id}<div class="meta mono">{entry.object_id}</div>{/if}
            </td>
            <td>
              {#if Object.keys(entry.detail ?? {}).length > 0}
                <details>
                  <summary>{tr('admin.audit_detail')}</summary>
                  <code>{detailText(entry)}</code>
                </details>
              {:else}
                —
              {/if}
            </td>
          </tr>
        {:else}
          <tr><td colspan="5">{tr('admin.audit_empty')}</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
  <div class="pager">
    <button
      type="button"
      onclick={() => load(Math.max(0, data.offset - data.limit))}
      disabled={loading || data.offset === 0}
    >
      {tr('admin.audit_prev')}
    </button>
    <span class="meta">{tr('admin.audit_page', { page: pageNumber, pages })}</span>
    <button
      type="button"
      onclick={() => load(data.offset + data.limit)}
      disabled={loading || data.offset + data.limit >= data.total}
    >
      {tr('admin.audit_next')}
    </button>
  </div>
</section>

<style>
  .intro {
    max-width: 60rem;
    color: var(--fs-muted);
    margin-top: 0;
  }
  .filters {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 0.7rem;
    margin-bottom: 1rem;
  }
  .field {
    display: grid;
    gap: 0.25rem;
    min-width: 11rem;
  }
  .field span {
    color: var(--fs-muted);
    font-size: 0.82rem;
  }
  input {
    padding: 0.5rem 0.6rem;
    border-radius: 0.5rem;
    border: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
    background: var(--fs-bg);
    color: var(--fs-text);
    font: inherit;
  }
  button {
    padding: 0.5rem 0.9rem;
    border-radius: 0.5rem;
    border: none;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.55;
    cursor: default;
  }
  .panel {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1rem;
  }
  .table-wrap {
    overflow-x: auto;
  }
  table {
    border-collapse: collapse;
    width: 100%;
    font-size: 0.88rem;
  }
  th {
    text-align: left;
    color: var(--fs-muted);
    font-weight: 600;
    padding: 0.4rem 0.35rem;
  }
  td {
    padding: 0.45rem 0.35rem;
    border-top: 1px solid var(--fs-border);
    vertical-align: top;
  }
  .time {
    white-space: nowrap;
  }
  .action {
    font-family: var(--fs-font-mono, monospace);
    font-size: 0.82rem;
  }
  .meta {
    color: var(--fs-muted);
    font-size: 0.8rem;
  }
  .mono {
    font-family: var(--fs-font-mono, monospace);
  }
  code {
    display: block;
    max-width: 30rem;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: 0.78rem;
    margin-top: 0.35rem;
  }
  .pager {
    display: flex;
    align-items: center;
    gap: 0.8rem;
    margin-top: 0.9rem;
  }
  .error {
    color: var(--fs-false);
  }
</style>
