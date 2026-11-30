<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    createApiKey,
    listApiKeys,
    revokeApiKey,
    type ApiKeyCreate,
    type ApiKeyInfo,
  } from '$lib/api';
  import { t, lang } from '$lib/i18n';
  import { session } from '$lib/session';

  const tr = $derived($t);
  const permissions = $derived($session?.user.permissions ?? []);
  const dateFormat = $derived(new Intl.DateTimeFormat($lang, { dateStyle: 'medium' }));

  let keys = $state<ApiKeyInfo[]>([]);
  let selected = $state<string[]>(['claims:submit']);
  let name = $state('');
  let expiresDays = $state(0);
  let requestsPerDay = $state<number | null>(null);
  let textChars = $state<number | null>(null);
  let maxFileBytes = $state<number | null>(null);
  let maxBatchFiles = $state<number | null>(null);
  let llmBudget = $state<number | null>(null);
  let token = $state('');
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);
  let busy = $state(false);

  onMount(load);

  async function load(): Promise<void> {
    loading = true;
    error = '';
    try {
      keys = await listApiKeys();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      loading = false;
    }
  }

  function numeric(value: number | null): number | undefined {
    return value !== null && Number.isFinite(value) && value > 0 ? value : undefined;
  }

  async function create(): Promise<void> {
    if (!name.trim() || selected.length === 0) return;
    busy = true;
    error = '';
    notice = '';
    token = '';
    const body: ApiKeyCreate = {
      name: name.trim(),
      permissions: [...selected],
    };
    if (expiresDays > 0) {
      body.expires_at = new Date(Date.now() + expiresDays * 86_400_000).toISOString();
    }
    const limits: Array<[keyof ApiKeyCreate, number | null]> = [
      ['requests_per_day', requestsPerDay],
      ['text_chars', textChars],
      ['max_file_bytes', maxFileBytes],
      ['max_batch_files', maxBatchFiles],
      ['llm_budget_usd', llmBudget],
    ];
    for (const [field, value] of limits) {
      const parsed = numeric(value);
      if (parsed !== undefined) {
        Object.assign(body, { [field]: parsed });
      }
    }
    try {
      const created = await createApiKey(body);
      token = created.token;
      keys = [created.key, ...keys];
      name = '';
      llmBudget = null;
      notice = tr('apiKeys.created');
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }

  async function copyToken(): Promise<void> {
    try {
      await navigator.clipboard.writeText(token);
      notice = tr('apiKeys.copied');
    } catch {
      notice = tr('apiKeys.copy_failed');
    }
  }

  async function revoke(key: ApiKeyInfo): Promise<void> {
    if (!window.confirm(tr('apiKeys.revoke_confirm', { name: key.name }))) return;
    busy = true;
    error = '';
    try {
      await revokeApiKey(key.id);
      await load();
      notice = tr('apiKeys.revoked');
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }

  function formatDate(value: string | null | undefined): string {
    return value ? dateFormat.format(new Date(value)) : '—';
  }

  function stateLabel(key: ApiKeyInfo): string {
    if (key.revoked_at) return tr('apiKeys.state_revoked');
    if (key.expires_at && new Date(key.expires_at) <= new Date())
      return tr('apiKeys.state_expired');
    return tr('apiKeys.state_active');
  }
</script>

<svelte:head><title>{tr('apiKeys.title')} · Fact Spreader</title></svelte:head>

<h1>{tr('apiKeys.title')}</h1>
<p class="hint">{tr('apiKeys.intro')}</p>

{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

{#if token}
  <section class="panel token-panel" aria-live="polite">
    <h2>{tr('apiKeys.token_title')}</h2>
    <p>{tr('apiKeys.token_warning')}</p>
    <div class="token-row">
      <code>{token}</code>
      <button type="button" onclick={copyToken}>{tr('apiKeys.copy')}</button>
    </div>
  </section>
{/if}

<section class="panel">
  <h2>{tr('apiKeys.create_title')}</h2>
  <form onsubmit={(event) => { event.preventDefault(); void create(); }}>
    <label>
      <span>{tr('apiKeys.name')}</span>
      <input bind:value={name} maxlength="200" required placeholder={tr('apiKeys.name_placeholder')} />
    </label>

    <fieldset>
      <legend>{tr('apiKeys.permissions')}</legend>
      <div class="permission-grid">
        {#each permissions as permission}
          <label class="check">
            <input type="checkbox" bind:group={selected} value={permission} />
            <span><code>{permission}</code></span>
          </label>
        {/each}
      </div>
    </fieldset>

    <label>
      <span>{tr('apiKeys.expiry')}</span>
      <select bind:value={expiresDays}>
        <option value={0}>{tr('apiKeys.expiry_never')}</option>
        <option value={30}>{tr('apiKeys.expiry_days', { count: 30 })}</option>
        <option value={90}>{tr('apiKeys.expiry_days', { count: 90 })}</option>
        <option value={365}>{tr('apiKeys.expiry_days', { count: 365 })}</option>
      </select>
    </label>

    <details>
      <summary>{tr('apiKeys.limits')}</summary>
      <p class="hint">{tr('apiKeys.limits_hint')}</p>
      <div class="limit-grid">
        <label>
          <span>{tr('apiKeys.requests_per_day')}</span>
          <input type="number" min="1" bind:value={requestsPerDay} />
        </label>
        <label>
          <span>{tr('apiKeys.text_chars')}</span>
          <input type="number" min="1" bind:value={textChars} />
        </label>
        <label>
          <span>{tr('apiKeys.max_file_bytes')}</span>
          <input type="number" min="1" bind:value={maxFileBytes} />
        </label>
        <label>
          <span>{tr('apiKeys.llm_budget')}</span>
          <input type="number" min="0.01" step="0.01" bind:value={llmBudget} placeholder="∞" />
        </label>
        <label>
          <span>{tr('apiKeys.max_batch_files')}</span>
          <input type="number" min="1" bind:value={maxBatchFiles} />
        </label>
      </div>
    </details>

    <button type="submit" disabled={busy || !name.trim() || selected.length === 0}>
      {busy ? tr('apiKeys.creating') : tr('apiKeys.create')}
    </button>
  </form>
</section>

<section class="panel">
  <h2>{tr('apiKeys.list_title')}</h2>
  {#if loading}
    <p class="hint">{tr('common.loading')}</p>
  {:else if keys.length === 0}
    <p class="hint">{tr('apiKeys.empty')}</p>
  {:else}
    <ul class="key-list">
      {#each keys as key (key.id)}
        <li>
          <div class="key-head">
            <strong>{key.name}</strong>
            <span class="state" class:revoked={Boolean(key.revoked_at)}>{stateLabel(key)}</span>
          </div>
          <p class="key-meta">
            <code>{key.key_prefix}…</code>
            <span>{tr('apiKeys.created_at', { date: formatDate(key.created_at) })}</span>
            {#if key.llm_budget_usd != null}
              <span class:exhausted={key.remaining_usd != null && key.remaining_usd <= 0}>
                {tr('apiKeys.budget_usage', {
                  spent: key.spent_usd.toFixed(2),
                  budget: key.llm_budget_usd.toFixed(2),
                  remaining: Math.max(0, key.remaining_usd ?? 0).toFixed(2),
                })}
              </span>
            {:else}
              <span>{tr('apiKeys.spent_value', { amount: key.spent_usd.toFixed(2) })}</span>
            {/if}
            <span>{tr('apiKeys.last_used', { date: formatDate(key.last_used_at) })}</span>
            <span>{tr('apiKeys.expires', { date: formatDate(key.expires_at) })}</span>
          </p>
          <p class="permissions">{(key.permissions ?? []).join(' · ') || tr('apiKeys.no_permissions')}</p>
          {#if !key.revoked_at}
            <button type="button" class="danger" disabled={busy} onclick={() => revoke(key)}>
              {tr('apiKeys.revoke')}
            </button>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  h1 {
    margin-bottom: 0.35rem;
  }
  .hint {
    color: var(--fs-muted);
  }
  .panel {
    max-width: 52rem;
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1.2rem 1.35rem;
    margin-bottom: 1rem;
  }
  .panel h2 {
    margin-top: 0;
    font-size: 1.1rem;
  }
  form {
    display: grid;
    gap: 1rem;
  }
  label {
    display: grid;
    gap: 0.3rem;
  }
  label.check {
    display: flex;
    align-items: center;
    gap: 0.45rem;
  }
  input:not([type='checkbox']),
  select {
    padding: 0.5rem 0.6rem;
    border: 1px solid var(--fs-border);
    border-radius: 0.45rem;
    background: var(--fs-bg);
    color: var(--fs-text);
    font: inherit;
  }
  fieldset {
    border: 1px solid var(--fs-border);
    border-radius: 0.55rem;
    padding: 0.7rem 0.9rem;
  }
  legend {
    padding: 0 0.3rem;
  }
  .permission-grid,
  .limit-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
    gap: 0.45rem 1rem;
  }
  button {
    justify-self: start;
    padding: 0.55rem 1.1rem;
    border: none;
    border-radius: 0.5rem;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  button.danger {
    background: var(--fs-false, #a33);
    color: #fff;
  }
  .token-panel {
    box-shadow: inset 4px 0 0 var(--fs-misleading), var(--fs-shadow-soft);
  }
  .token-row {
    display: flex;
    gap: 0.6rem;
    align-items: center;
    flex-wrap: wrap;
  }
  .token-row code {
    flex: 1;
    min-width: 16rem;
    padding: 0.5rem 0.6rem;
    background: var(--fs-bg);
    border-radius: 0.4rem;
    overflow-wrap: anywhere;
  }
  .key-list {
    list-style: none;
    padding: 0;
    margin: 0;
    display: grid;
    gap: 1rem;
  }
  .key-list li {
    border-top: 1px solid var(--fs-border);
    padding-top: 0.9rem;
  }
  .key-head {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
  }
  .state {
    color: var(--fs-true, #176b3a);
    font-size: 0.85rem;
  }
  .state.revoked {
    color: var(--fs-muted);
  }
  .key-meta {
    display: flex;
    gap: 0.8rem;
    flex-wrap: wrap;
    font-size: 0.85rem;
    color: var(--fs-muted);
  }
  .exhausted {
    color: var(--fs-false);
    font-weight: 700;
  }
  .permissions {
    font-size: 0.85rem;
    overflow-wrap: anywhere;
  }
  .ok {
    color: var(--fs-true, #176b3a);
  }
  .error {
    color: var(--fs-false, #a33);
  }
</style>
