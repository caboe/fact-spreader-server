<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    createProvider,
    deleteProvider,
    listModels,
    listProviders,
    probeModel,
    testProvider,
    updateProvider,
    type ModelInfo,
    type ProviderInfo,
  } from '$lib/api';
  import { t } from '$lib/i18n';
  import { confirmAction, notify } from '$lib/ui';

  const tr = $derived($t);
  let providers = $state<ProviderInfo[]>([]);
  let models = $state<ModelInfo[]>([]);
  let busy = $state('');
  let selected = $state('');
  let newKey = $state('');
  let probe = $state<Record<string, string>>({});
  let form = $state({
    name: '',
    base_url: '',
    api_key: '',
    is_local: false,
    test_connection: true,
  });

  onMount(load);

  function failure(cause: unknown): string {
    return cause instanceof ApiError ? cause.message : tr('common.error');
  }

  async function load(): Promise<void> {
    try {
      [providers, models] = await Promise.all([listProviders(), listModels()]);
      if (!providers.some((provider) => provider.id === selected)) {
        selected = providers[0]?.id ?? '';
      }
    } catch (cause) {
      notify(failure(cause), 'danger');
    }
  }

  async function test(id: string): Promise<void> {
    busy = `test:${id}`;
    try {
      const result = await testProvider(id);
      notify(
        `${tr('admin.provider_ok')}: ${result.models.length} ${tr('admin.models')} · ${result.latency_ms} ms`,
        'success',
      );
    } catch (cause) {
      notify(failure(cause), 'danger');
    } finally {
      busy = '';
    }
  }

  async function probeCaps(modelId: string): Promise<void> {
    busy = `probe:${modelId}`;
    try {
      const report = await probeModel(modelId);
      probe[modelId] = report.results
        .map(
          (result) =>
            `${result.capability}: ${result.status}${result.detail ? ` (${result.detail})` : ''}`,
        )
        .join(' · ');
    } catch (cause) {
      notify(failure(cause), 'danger');
    } finally {
      busy = '';
    }
  }

  async function addProvider(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'add';
    try {
      const created = await createProvider({
        name: form.name.trim(),
        base_url: form.base_url.trim(),
        api_key: form.api_key || undefined,
        is_local: form.is_local,
        test_connection: form.test_connection,
      });
      form = { name: '', base_url: '', api_key: '', is_local: false, test_connection: true };
      selected = created.provider.id;
      notify(
        `${tr('admin.provider_added')} · ${(created.models ?? []).length} ${tr('admin.models')}`,
        'success',
      );
      await load();
    } catch (cause) {
      notify(failure(cause), 'danger');
    } finally {
      busy = '';
    }
  }

  async function removeProvider(provider: ProviderInfo): Promise<void> {
    const confirmed = await confirmAction({
      title: tr('admin.delete_provider_title'),
      message: tr('admin.delete_provider_message', { name: provider.name }),
      confirmLabel: tr('admin.delete_provider'),
      danger: true,
    });
    if (!confirmed) return;
    busy = `delete:${provider.id}`;
    try {
      await deleteProvider(provider.id);
      if (selected === provider.id) selected = '';
      notify(tr('admin.provider_deleted'), 'success');
      await load();
    } catch (cause) {
      notify(failure(cause), 'danger');
    } finally {
      busy = '';
    }
  }

  async function replaceKey(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!selected || !newKey) return;
    busy = 'key';
    try {
      await updateProvider(selected, { api_key: newKey });
      newKey = '';
      notify(tr('admin.key_updated'), 'success');
      await load();
    } catch (cause) {
      notify(failure(cause), 'danger');
    } finally {
      busy = '';
    }
  }
</script>

<h1>{tr('admin.providers')}</h1>

<section class="panel">
  <h2>{tr('admin.providers')}</h2>
  <table>
    <thead>
      <tr>
        <th>{tr('admin.name')}</th><th>URL</th><th>{tr('admin.local')}</th
        ><th>{tr('admin.has_key')}</th><th></th>
      </tr>
    </thead>
    <tbody>
      {#each providers as provider}
        <tr>
          <td>{provider.name}</td>
          <td class="mono">{provider.base_url}</td>
          <td>{provider.is_local ? tr('common.yes') : tr('common.no')}</td>
          <td>{provider.has_key ? tr('common.yes') : tr('common.no')}</td>
          <td class="actions">
            <button
              type="button"
              class="btn btn-secondary"
              aria-label={`${tr('admin.test_connection')} ${provider.name}`}
              onclick={() => test(provider.id)}
              disabled={busy === `test:${provider.id}`}
            >
              {tr('admin.test_connection')}
            </button>
            <button
              type="button"
              class="btn btn-danger-outline"
              aria-label={`${tr('admin.delete_provider')} ${provider.name}`}
              onclick={() => removeProvider(provider)}
              disabled={busy === `delete:${provider.id}`}
            >
              {tr('admin.delete_provider')}
            </button>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</section>

<section class="panel">
  <h2>{tr('admin.add_provider')}</h2>
  <form class="add-form" onsubmit={addProvider}>
    <div class="fields">
      <label class="field">
        <span class="field-label">{tr('setup.provider_name')}</span>
        <input
          class="control"
          type="text"
          bind:value={form.name}
          maxlength="200"
          autocomplete="off"
          required
        />
      </label>
      <label class="field">
        <span class="field-label">{tr('setup.base_url')}</span>
        <input
          class="control"
          type="url"
          bind:value={form.base_url}
          maxlength="500"
          placeholder="https://api.example.com/v1"
          autocomplete="off"
          required
        />
      </label>
      <label class="field">
        <span class="field-label">{tr('setup.api_key')}</span>
        <input
          class="control"
          type="password"
          bind:value={form.api_key}
          maxlength="500"
          autocomplete="off"
        />
      </label>
    </div>
    <div class="checks">
      <label class="check">
        <input type="checkbox" bind:checked={form.is_local} />
        <span>{tr('setup.local_provider')}</span>
      </label>
      <label class="check">
        <input type="checkbox" bind:checked={form.test_connection} />
        <span>{tr('admin.test_before_save')}</span>
      </label>
    </div>
    <div>
      <button type="submit" class="btn btn-primary" disabled={busy === 'add'}>
        {tr('admin.add_provider')}
      </button>
    </div>
  </form>
  <p class="hint">{tr('admin.add_provider_hint')}</p>
</section>

<section class="panel">
  <h2>{tr('admin.replace_key')}</h2>
  <form class="row" onsubmit={replaceKey}>
    <label class="field">
      <span class="field-label">{tr('admin.provider')}</span>
      <select class="control" bind:value={selected}>
        {#each providers as provider}
          <option value={provider.id}>{provider.name}</option>
        {/each}
      </select>
    </label>
    <label class="field">
      <span class="field-label">{tr('admin.api_key')}</span>
      <input class="control" type="password" bind:value={newKey} autocomplete="off" required />
    </label>
    <button type="submit" class="btn btn-primary" disabled={busy === 'key'}>
      {tr('admin.save')}
    </button>
  </form>
  <p class="hint">{tr('admin.key_hint')}</p>
  <p class="hint">{tr('admin.provider_hint')}</p>
</section>

<section class="panel">
  <h2>{tr('admin.models')}</h2>
  <table>
    <thead>
      <tr>
        <th>{tr('admin.model')}</th><th>{tr('admin.role')}</th><th>{tr('admin.capabilities')}</th
        ><th>{tr('admin.tested')}</th><th>{tr('admin.local')}</th><th></th>
      </tr>
    </thead>
    <tbody>
      {#each models as model}
        <tr>
          <td>{model.model_name}</td>
          <td class="mono">{model.gateway_alias ?? '—'}</td>
          <td>{(model.capabilities ?? []).join(', ')}</td>
          <td>{(model.tested_capabilities ?? []).join(', ') || '—'}</td>
          <td>{model.is_local ? tr('common.yes') : tr('common.no')}</td>
          <td class="actions">
            {#if model.gateway_alias === null}
              <button
                type="button"
                class="btn btn-secondary"
                onclick={() => probeCaps(model.id)}
                disabled={busy === `probe:${model.id}`}
              >
                {tr('admin.probe')}
              </button>
            {/if}
            {#if probe[model.id]}<p class="probe">{probe[model.id]}</p>{/if}
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</section>

<style>
  .panel {
    background: var(--surface-raised);
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    box-shadow: var(--panel-shadow);
    padding: 1.2rem 1.35rem;
    margin-bottom: 1.25rem;
    overflow-x: auto;
  }
  h2 {
    font-size: 1rem;
    margin: 0 0 0.75rem;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
  }
  th {
    text-align: left;
    color: var(--text-secondary);
    font-weight: 600;
    padding: 0.3rem 0.5rem;
    white-space: nowrap;
  }
  td {
    padding: 0.45rem 0.5rem;
    border-top: 1px solid color-mix(in srgb, var(--border) 45%, transparent);
    vertical-align: middle;
  }
  .actions {
    text-align: right;
    white-space: nowrap;
  }
  .actions :global(.btn) {
    margin: 0.15rem 0 0.15rem 0.35rem;
  }
  .mono {
    font-family: var(--fs-mono);
    font-size: 0.82rem;
    white-space: nowrap;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
    align-items: end;
  }
  .row :global(.field) {
    flex: 1 1 12rem;
    max-width: 22rem;
  }
  .add-form {
    display: grid;
    gap: 0.85rem;
  }
  .fields {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
    gap: 0.85rem 1rem;
  }
  .checks {
    display: flex;
    flex-wrap: wrap;
    gap: 0 1.25rem;
  }
  .probe {
    margin: 0.35rem 0 0;
    font-size: 0.78rem;
    color: var(--text-secondary);
    max-width: 24rem;
    white-space: normal;
  }
  .hint {
    color: var(--text-secondary);
    font-size: 0.85rem;
    margin: 0.75rem 0 0;
  }
</style>
