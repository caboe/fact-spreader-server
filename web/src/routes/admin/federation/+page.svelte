<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    createFederationPeer,
    deleteFederationPeer,
    listFederationPeers,
    listInstanceKeys,
    rotateInstanceKey,
    syncFederationPeer,
    updateFederationPeer,
    verifyFederationPeer,
    type FederationPeerInfo,
    type FederationPeerKeyInfo,
    type SourceGrade,
  } from '$lib/api';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';

  const tr = $derived($t);
  const canManage = $derived(
    Boolean($session?.user.permissions.includes('federation:manage')),
  );
  const GRADES: SourceGrade[] = ['A', 'B', 'C', 'D'];
  const MODES = ['review', 'auto'] as const;

  let peers = $state<FederationPeerInfo[]>([]);
  let error = $state('');
  let notice = $state('');
  let busy = $state('');
  let editing = $state<string | null>(null);
  let form = $state({
    base_url: '',
    trust_cap: 'B' as SourceGrade,
    approval_mode: 'review' as (typeof MODES)[number],
    pull: true,
    serve: false,
    expected_fingerprint: '',
  });
  let edit = $state({
    trust_cap: 'B' as SourceGrade,
    approval_mode: 'review' as (typeof MODES)[number],
    pull: false,
    serve: false,
    note: '',
    confirm: '',
  });
  let deleteReason = $state<Record<string, string>>({});
  let keys = $state<FederationPeerKeyInfo[]>([]);
  let rotateConfirmed = $state(false);

  onMount(load);

  async function load(): Promise<void> {
    error = '';
    try {
      peers = (await listFederationPeers()).data ?? [];
      if (canManage) keys = await listInstanceKeys();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  function fail(cause: unknown): void {
    error = cause instanceof ApiError ? cause.message : tr('common.error');
  }

  async function register(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'register';
    error = '';
    notice = '';
    try {
      await createFederationPeer({
        base_url: form.base_url,
        trust_cap: form.trust_cap,
        approval_mode: form.approval_mode,
        pull: form.pull,
        serve: form.serve,
        expected_fingerprint: form.expected_fingerprint || null,
      });
      form.base_url = '';
      form.expected_fingerprint = '';
      notice = tr('federation.registered');
      await load();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  function beginEdit(peer: FederationPeerInfo): void {
    editing = peer.id;
    edit = {
      trust_cap: peer.trust_cap,
      approval_mode: peer.approval_mode,
      pull: peer.pull,
      serve: peer.serve,
      note: '',
      confirm: '',
    };
  }

  function cancelEdit(): void {
    editing = null;
    edit.confirm = '';
  }

  async function saveEdit(peer: FederationPeerInfo): Promise<void> {
    const policyChanged =
      edit.trust_cap !== peer.trust_cap || edit.approval_mode !== peer.approval_mode;
    if (policyChanged && !edit.note.trim()) {
      error = tr('federation.policy_note_required');
      return;
    }
    if (edit.approval_mode === 'auto' && peer.approval_mode !== 'auto' && edit.confirm !== 'auto') {
      error = tr('federation.confirm_auto_hint');
      return;
    }
    busy = peer.id;
    error = '';
    notice = '';
    try {
      const patch: Record<string, unknown> = {};
      if (edit.trust_cap !== peer.trust_cap) patch.trust_cap = edit.trust_cap;
      if (edit.approval_mode !== peer.approval_mode) patch.approval_mode = edit.approval_mode;
      if (edit.pull !== peer.pull) patch.pull = edit.pull;
      if (edit.serve !== peer.serve) patch.serve = edit.serve;
      if (edit.note.trim()) patch.note = edit.note.trim();
      if (Object.keys(patch).length === 0) {
        notice = tr('federation.no_change');
      } else {
        await updateFederationPeer(peer.id, patch);
        notice = tr('federation.saved');
      }
      editing = null;
      await load();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function verify(peer: FederationPeerInfo): Promise<void> {
    busy = `verify:${peer.id}`;
    error = '';
    notice = '';
    try {
      const updated = await verifyFederationPeer(peer.id);
      notice =
        updated.status === 'blocked' ? tr('federation.blocked_after_verify') : tr('federation.verified');
      await load();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function sync(peer: FederationPeerInfo): Promise<void> {
    busy = `sync:${peer.id}`;
    error = '';
    notice = '';
    try {
      await syncFederationPeer(peer.id);
      notice = tr('federation.synced');
      await load();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function rotate(): Promise<void> {
    if (!rotateConfirmed) return;
    busy = 'rotate';
    error = '';
    notice = '';
    try {
      const rotation = await rotateInstanceKey();
      rotateConfirmed = false;
      notice = tr('federation.rotated');
      keys = await listInstanceKeys();
      void rotation;
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function remove(peer: FederationPeerInfo): Promise<void> {
    const reason = (deleteReason[peer.id] ?? '').trim();
    if (!reason) {
      error = tr('federation.delete_reason_required');
      return;
    }
    busy = `delete:${peer.id}`;
    error = '';
    notice = '';
    try {
      await deleteFederationPeer(peer.id, reason);
      notice = tr('federation.deleted');
      await load();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  function time(value: string | null | undefined): string {
    if (!value) return tr('federation.never');
    return new Date(value).toLocaleString();
  }
</script>

<svelte:head><title>{tr('federation.title')} · Fact Spreader</title></svelte:head>

<h1>{tr('federation.title')}</h1>
<p class="intro">{tr('federation.intro')}</p>
<p class="hint">{tr('federation.mutual_hint')}</p>
<p class="hint">{tr('federation.ntp_hint')}</p>

{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

{#if canManage}
  <section class="panel">
    <h2>{tr('federation.register_title')}</h2>
    <form onsubmit={register}>
      <div class="grid">
        <label class="wide">
          <span>{tr('federation.base_url')}</span>
          <input
            type="url"
            bind:value={form.base_url}
            placeholder="https://peer.example.org"
            required
          />
        </label>
        <label>
          <span>{tr('federation.expected_fingerprint')}</span>
          <input type="text" bind:value={form.expected_fingerprint} autocomplete="off" />
        </label>
        <label>
          <span>{tr('federation.trust_cap')}</span>
          <select bind:value={form.trust_cap}>
            {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
          </select>
        </label>
        <label>
          <span>{tr('federation.approval_mode')}</span>
          <select bind:value={form.approval_mode}>
            {#each MODES as mode}<option value={mode}>{tr(`federation.mode_${mode}`)}</option>{/each}
          </select>
        </label>
        <label class="check">
          <input type="checkbox" bind:checked={form.pull} />
          <span>{tr('federation.pull')}</span>
        </label>
        <label class="check">
          <input type="checkbox" bind:checked={form.serve} />
          <span>{tr('federation.serve')}</span>
        </label>
      </div>
      <p class="hint">{tr('federation.trust_cap_hint')}</p>
      <p class="hint">{tr('federation.mode_hint')}</p>
      <button type="submit" disabled={busy === 'register'}>
        {tr('federation.register')}
      </button>
    </form>
  </section>
{:else}
  <p class="hint">{tr('federation.review_only_hint')}</p>
{/if}

{#if canManage}
  <section class="panel">
    <h2>{tr('federation.keys_title')}</h2>
    <p class="hint">{tr('federation.keys_hint')}</p>
    <ul class="keys">
      {#each keys as key}
        <li>
          <code>{key.kid}</code> · <code class="fingerprint">{key.fingerprint}</code>
          · {tr('federation.key_created')} {new Date(key.created_at).toLocaleDateString()}
          {#if key.retired_at}
            · {tr('federation.key_retired')} {new Date(key.retired_at).toLocaleString()}
          {:else}
            · <strong>{tr('federation.key_active')}</strong>
          {/if}
        </li>
      {/each}
    </ul>
    <label class="check">
      <input type="checkbox" bind:checked={rotateConfirmed} />
      <span>{tr('federation.rotate_confirm')}</span>
    </label>
    <div class="actions-row">
      <button type="button" onclick={rotate} disabled={!rotateConfirmed || busy === 'rotate'}>
        {tr('federation.rotate')}
      </button>
    </div>
  </section>
{/if}

<section class="panel">
  <h2>{tr('federation.peers')}</h2>
  {#if peers.length === 0}
    <p class="muted">{tr('federation.empty')}</p>
  {/if}
  <div class="peers">
    {#each peers as peer (peer.id)}
      <article class="peer">
        <header>
          <div>
            <h3>{peer.name || peer.base_url}</h3>
            <p class="meta mono">{peer.base_url} · {peer.instance_id}</p>
          </div>
          <div class="badges">
            <span class:blocked={peer.status === 'blocked'} class="badge">{peer.status}</span>
            <span class="badge">{tr('federation.mode_badge', { mode: peer.approval_mode })}</span>
            {#if peer.auto_suspended}
              <span class="badge warn">{tr('federation.auto_suspended')}</span>
            {/if}
          </div>
        </header>

        {#if peer.status === 'blocked'}
          <p class="error" role="status">
            {tr('federation.blocked_reason')}: {peer.blocked_reason ?? '—'}
          </p>
        {/if}
        {#if peer.last_error}
          <p class="error" role="status">
            {tr('federation.last_error')}: {peer.last_error.code} · {peer.last_error.message}
          </p>
        {/if}
        {#if peer.auto_suspended}
          <p class="hint">{tr('federation.auto_suspended_hint')}</p>
        {/if}

        <dl>
          <dt>{tr('federation.fingerprint')}</dt>
          <dd><code class="fingerprint">{peer.fingerprint ?? '—'}</code></dd>
          <dt>{tr('federation.trust_cap')}</dt>
          <dd>{peer.trust_cap}</dd>
          <dt>{tr('federation.flags')}</dt>
          <dd>
            {tr('federation.pull')}: {peer.pull ? tr('common.yes') : tr('common.no')} · {tr(
              'federation.serve',
            )}: {peer.serve ? tr('common.yes') : tr('common.no')}
          </dd>
          <dt>{tr('federation.last_sync')}</dt>
          <dd>{time(peer.last_sync_at)}</dd>
          <dt>{tr('federation.cursor')}</dt>
          <dd>{peer.cursor_position ?? '—'}</dd>
          <dt>{tr('federation.failures')}</dt>
          <dd>{peer.consecutive_failures}</dd>
          {#if peer.approval_mode_by}
            <dt>{tr('federation.mode_by')}</dt>
            <dd>
              {peer.approval_mode_by}
              {#if peer.approval_mode_at} · {time(peer.approval_mode_at)}{/if}
            </dd>
          {/if}
        </dl>
        <p class="hint">{tr('federation.fingerprint_hint')}</p>

        {#if editing === peer.id}
          <form class="edit" onsubmit={(event) => { event.preventDefault(); saveEdit(peer); }}>
            <div class="grid">
              <label>
                <span>{tr('federation.trust_cap')}</span>
                <select bind:value={edit.trust_cap}>
                  {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                </select>
              </label>
              <label>
                <span>{tr('federation.approval_mode')}</span>
                <select bind:value={edit.approval_mode}>
                  {#each MODES as mode}<option value={mode}>{tr(`federation.mode_${mode}`)}</option>{/each}
                </select>
              </label>
              <label class="check">
                <input type="checkbox" bind:checked={edit.pull} disabled={!canManage} />
                <span>{tr('federation.pull')}</span>
              </label>
              <label class="check">
                <input type="checkbox" bind:checked={edit.serve} disabled={!canManage} />
                <span>{tr('federation.serve')}</span>
              </label>
              <label class="wide">
                <span>{tr('federation.policy_note')}</span>
                <input type="text" bind:value={edit.note} />
              </label>
              {#if edit.approval_mode === 'auto' && peer.approval_mode !== 'auto'}
                <label class="wide">
                  <span>{tr('federation.confirm_auto')}</span>
                  <input type="text" bind:value={edit.confirm} placeholder="auto" />
                </label>
              {/if}
            </div>
            <div class="actions-row">
              <button type="submit" disabled={busy === peer.id}>{tr('federation.save')}</button>
              <button type="button" class="ghost" onclick={cancelEdit}>{tr('federation.cancel')}</button>
            </div>
          </form>
        {:else}
          <div class="actions-row">
            {#if canManage}
              <button type="button" class="ghost" onclick={() => verify(peer)} disabled={busy === `verify:${peer.id}`}>
                {tr('federation.verify')}
              </button>
              <button type="button" class="ghost" onclick={() => sync(peer)} disabled={busy === `sync:${peer.id}` || !peer.pull}>
                {tr('federation.sync_now')}
              </button>
            {/if}
            <button type="button" class="ghost" onclick={() => beginEdit(peer)}>{tr('federation.edit')}</button>
          </div>
        {/if}

        {#if canManage}
          <details class="danger-zone">
            <summary>{tr('federation.remove')}</summary>
            <p class="hint">{tr('federation.remove_hint')}</p>
            <label>
              <span>{tr('federation.delete_reason')}</span>
              <input
                type="text"
                value={deleteReason[peer.id] ?? ''}
                oninput={(event) => (deleteReason[peer.id] = event.currentTarget.value)}
              />
            </label>
            <button
              type="button"
              class="danger"
              onclick={() => remove(peer)}
              disabled={busy === `delete:${peer.id}`}
            >
              {tr('federation.remove_confirm')}
            </button>
          </details>
        {/if}

        {#if (peer.keys?.length ?? 0) > 0}
          <details>
            <summary>{tr('federation.keys')} ({peer.keys?.length ?? 0})</summary>
            <ul class="keys">
              {#each peer.keys ?? [] as key}
                <li>
                  <code>{key.kid}</code> · <code class="fingerprint">{key.fingerprint}</code>
                  {#if key.retired_at} · {tr('federation.retired')}{/if}
                </li>
              {/each}
            </ul>
          </details>
        {/if}
      </article>
    {/each}
  </div>
</section>

<style>
  .intro {
    max-width: 60ch;
    margin: 0;
  }
  .panel {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1.2rem 1.35rem;
    margin-bottom: 1.25rem;
  }
  .panel h2 {
    margin: 0 0 0.9rem;
    font-size: 1rem;
  }
  .hint {
    color: var(--fs-muted);
    font-size: 0.85rem;
    margin: 0.5rem 0 0;
  }
  .error {
    color: var(--fs-false);
    margin: 0.6rem 0 0;
  }
  .ok {
    color: var(--fs-true);
    margin: 0.6rem 0 0;
  }
  .muted {
    color: var(--fs-muted);
  }
  label {
    display: grid;
    gap: 0.3rem;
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
    accent-color: var(--fs-accent);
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
  button.ghost {
    background: var(--fs-bg);
    color: var(--fs-text);
    box-shadow: var(--fs-shadow-soft);
  }
  button.danger {
    background: var(--fs-false);
    color: #fff;
  }
  button:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
  form > button,
  details > button {
    margin-top: 0.9rem;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 0.8rem;
  }
  .grid .wide {
    grid-column: span 2;
  }
  .check {
    display: flex;
    align-items: center;
    gap: 0.45rem;
  }
  .peers {
    display: grid;
    gap: 1rem;
  }
  .peer {
    border: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
    border-radius: 0.7rem;
    padding: 1rem;
    background: var(--fs-bg);
  }
  .peer header {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
    margin-bottom: 0.6rem;
  }
  .peer .meta {
    margin: 0;
  }
  .peer h3 {
    margin: 0;
    font-size: 1.1rem;
  }
  .badges {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    align-items: flex-start;
  }
  .badge {
    border-radius: 999px;
    padding: 0.15rem 0.6rem;
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-size: 0.8rem;
    font-weight: 600;
  }
  .badge.blocked,
  .badge.warn {
    background: #fde2e1;
    color: #8a1c17;
  }
  .fingerprint {
    word-break: break-all;
    font-size: 0.85rem;
  }
  dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: 0.3rem 1rem;
    margin: 0.7rem 0 0;
    font-size: 0.9rem;
  }
  dt {
    color: var(--fs-muted);
  }
  dd {
    margin: 0;
  }
  details {
    margin-top: 0.7rem;
  }
  summary {
    font-size: 0.9rem;
    font-weight: 600;
    cursor: pointer;
  }
  .edit {
    margin-top: 0.9rem;
    padding-top: 0.9rem;
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
  }
  .actions-row {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin-top: 0.6rem;
  }
  .danger-zone {
    margin-top: 0.6rem;
    padding-top: 0.6rem;
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
  }
  .keys {
    display: grid;
    gap: 0.35rem;
    margin: 0.4rem 0 0;
    padding-left: 1rem;
    font-size: 0.85rem;
    overflow-wrap: anywhere;
  }
  .mono {
    font-family: var(--fs-mono, monospace);
    font-size: 0.85rem;
  }
  @media (max-width: 720px) {
    .grid {
      grid-template-columns: 1fr;
    }
    .grid .wide {
      grid-column: auto;
    }
  }
</style>
