<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    createUser,
    listPermissions,
    listUsers,
    updateUser,
    type PermissionInfo,
    type UserInfo,
  } from '$lib/api';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';

  type PermissionState = 'inherited' | 'allow' | 'deny';

  const tr = $derived($t);
  const STATES: PermissionState[] = ['inherited', 'allow', 'deny'];
  const operatorPermissions = $derived(new Set($session?.user.permissions ?? []));
  const canGrantDirectIndex = $derived(operatorPermissions.has('config:manage'));

  let users = $state<UserInfo[]>([]);
  let catalog = $state<PermissionInfo[]>([]);
  let loading = $state(true);
  let error = $state('');
  let notice = $state('');
  let saveError = $state('');
  let busy = $state(false);
  let form = $state({
    email: '',
    display_name: '',
    password: '',
    roles: ['user'],
    llm_budget_usd: '',
  });
  let selected = $state('');
  let selectedRoles = $state<string[]>(['user']);
  let directIndexAllowed = $state(false);
  let permissionStates = $state<Record<string, PermissionState>>({});
  let limits = $state({
    requests_per_day: '',
    text_chars: '',
    max_file_bytes: '',
    max_batch_files: '',
    llm_budget_usd: '',
  });

  // The catalog carries the templates, so the role order and the effective preview are
  // derived from the server response instead of a second list in TypeScript.
  const roleNames = $derived.by(() => {
    const names: string[] = [];
    for (const permission of catalog) {
      for (const role of permission.roles ?? []) {
        if (!names.includes(role)) names.push(role);
      }
    }
    return names.length > 0 ? names : ['user'];
  });
  const selectedUser = $derived(users.find((user) => user.id === selected));
  const editingSelf = $derived(Boolean(selectedUser && selectedUser.id === $session?.user.id));
  const manageable = $derived.by(() => {
    const target = selectedUser;
    if (!target) return false;
    return (target.effective_permissions ?? []).every((permission) =>
      operatorPermissions.has(permission),
    );
  });
  const effectivePreview = $derived.by(() => {
    const granted = new Set<string>();
    for (const permission of catalog) {
      if ((permission.roles ?? []).some((role) => selectedRoles.includes(role))) {
        granted.add(permission.name);
      }
      const state = permissionStates[permission.name] ?? 'inherited';
      if (state === 'allow') granted.add(permission.name);
      if (state === 'deny') granted.delete(permission.name);
    }
    return catalog
      .filter((permission) => granted.has(permission.name))
      .map((permission) => permission.name);
  });

  onMount(loadAll);

  async function loadAll(): Promise<void> {
    loading = true;
    error = '';
    try {
      const [userResponse, catalogResponse] = await Promise.all([
        listUsers(),
        listPermissions(),
      ]);
      users = userResponse.data;
      catalog = catalogResponse.data;
      const current = users.find((user) => user.id === selected) ?? users[0];
      if (current) select(current);
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      loading = false;
    }
  }

  async function refreshUsers(): Promise<void> {
    users = (await listUsers()).data;
    const current = users.find((user) => user.id === selected) ?? users[0];
    if (current) select(current);
  }

  function select(user: UserInfo): void {
    selected = user.id;
    selectedRoles = [...(user.roles ?? [])];
    directIndexAllowed = Boolean(user.direct_index_allowed);
    limits = {
      requests_per_day: user.requests_per_day?.toString() ?? '',
      text_chars: user.text_chars?.toString() ?? '',
      max_file_bytes: user.max_file_bytes?.toString() ?? '',
      max_batch_files: user.max_batch_files?.toString() ?? '',
      llm_budget_usd: user.llm_budget_usd?.toString() ?? '',
    };
    const explicit = new Set(user.permissions ?? []);
    const denied = new Set(user.denied_permissions ?? []);
    permissionStates = Object.fromEntries(
      catalog.map((permission) => [
        permission.name,
        denied.has(permission.name)
          ? 'deny'
          : explicit.has(permission.name)
            ? 'allow'
            : 'inherited',
      ]),
    ) as Record<string, PermissionState>;
  }

  function toggleRole(name: string, checked: boolean): void {
    selectedRoles = checked
      ? [...selectedRoles, name]
      : selectedRoles.filter((role) => role !== name);
  }

  function setPermissionState(name: string, state: PermissionState): void {
    permissionStates = { ...permissionStates, [name]: state };
  }

  /** True when the role template contains a right the operator does not hold. */
  function roleNeedsUnheld(name: string): boolean {
    return catalog.some(
      (permission) =>
        (permission.roles ?? []).includes(name) && !operatorPermissions.has(permission.name),
    );
  }

  /** A role may only be added when every right it grants is one the operator holds. */
  function roleLocked(name: string): boolean {
    if (!manageable || busy) return true;
    if (selectedRoles.includes(name)) return false;
    return roleNeedsUnheld(name);
  }

  function canEditPermission(name: string): boolean {
    return manageable && !busy && operatorPermissions.has(name);
  }

  /** True when the preview currently includes a TOTP-protected right on a plain account. */
  function totpHint(name: string): boolean {
    if (!selectedUser || selectedUser.totp_enabled) return false;
    const permission = catalog.find((entry) => entry.name === name);
    return Boolean(permission?.totp_required && effectivePreview.includes(name));
  }

  async function create(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = true;
    error = '';
    notice = '';
    try {
      await createUser({
        ...form,
        roles: roleNames.filter((role) => form.roles.includes(role)),
        llm_budget_usd: form.llm_budget_usd ? Number(form.llm_budget_usd) : undefined,
      });
      notice = tr('admin.user_created');
      form = {
        email: '',
        display_name: '',
        password: '',
        roles: ['user'],
        llm_budget_usd: '',
      };
      await refreshUsers();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }

  async function save(): Promise<void> {
    if (!selected || !manageable) return;
    busy = true;
    error = '';
    notice = '';
    saveError = '';
    const body: Record<string, unknown> = {
      roles: roleNames.filter((role) => selectedRoles.includes(role)),
      permissions: catalog
        .filter((permission) => permissionStates[permission.name] === 'allow')
        .map((permission) => permission.name),
      denied_permissions: catalog
        .filter((permission) => permissionStates[permission.name] === 'deny')
        .map((permission) => permission.name),
      // Always sent: an unchanged value is accepted from a users:manage-only manager.
      direct_index_allowed: directIndexAllowed,
    };
    for (const [field, value] of Object.entries(limits)) {
      if (value !== '') body[field] = Number(value);
    }
    try {
      const updated = await updateUser(selected, body);
      notice = tr('admin.user_saved');
      users = users.map((user) => (user.id === updated.id ? updated : user));
      select(updated);
    } catch (cause) {
      if (cause instanceof ApiError) {
        if (cause.code === 'last_admin') saveError = tr('admin.last_admin_error');
        else if (cause.code === 'conflicting_permission') saveError = tr('admin.conflict_error');
        else if (cause.status === 403) saveError = tr('admin.not_manageable');
        else saveError = cause.message;
      } else {
        saveError = tr('common.error');
      }
    } finally {
      busy = false;
    }
  }

  async function toggleActive(user: UserInfo): Promise<void> {
    busy = true;
    try {
      await updateUser(user.id, { is_active: !user.is_active });
      await refreshUsers();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }
</script>

<h1>{tr('admin.users')}</h1>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

{#if loading}
  <p class="hint">{tr('common.loading')}</p>
{:else}
  <section class="panel">
    <table>
      <thead>
        <tr>
          <th>{tr('admin.email')}</th><th>{tr('admin.name')}</th><th>{tr('admin.roles')}</th
          ><th>{tr('admin.llm_budget')}</th><th>TOTP</th><th>{tr('admin.active')}</th><th></th>
        </tr>
      </thead>
      <tbody>
        {#each users as user}
          <tr>
            <td>{user.email}</td>
            <td>{user.display_name}</td>
            <td>
              {(user.roles ?? []).join(', ')}
              {#if (user.permissions ?? []).length > 0 || (user.denied_permissions ?? []).length > 0}
                <span class="explicit" title={tr('admin.explicit_hint')}>
                  +{(user.permissions ?? []).length} / −{(user.denied_permissions ?? []).length}
                </span>
              {/if}
              {#if user.direct_index_allowed}
                <span class="direct-badge" title={tr('admin.direct_index_badge_hint')}>
                  {tr('admin.direct_index_badge')}
                </span>
              {/if}
            </td>
            <td>${(user.llm_budget_usd ?? 0).toFixed(2)}</td>
            <td>{user.totp_enabled ? tr('common.yes') : tr('common.no')}</td>
            <td>{user.is_active ? tr('common.yes') : tr('common.no')}</td>
            <td class="right">
              <button type="button" class="ghost" onclick={() => select(user)}>{tr('admin.edit')}</button>
              <button type="button" class="ghost" onclick={() => toggleActive(user)} disabled={busy}>
                {user.is_active ? tr('admin.deactivate') : tr('admin.activate')}
              </button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </section>

  <div class="columns">
    <section class="panel">
      <h2>{tr('admin.create_user')}</h2>
      <form onsubmit={create}>
        <label><span>{tr('admin.email')}</span><input type="email" bind:value={form.email} required /></label>
        <label><span>{tr('admin.name')}</span><input type="text" bind:value={form.display_name} required /></label>
        <label>
          <span>{tr('login.password')}</span>
          <input type="password" bind:value={form.password} required autocomplete="new-password" />
        </label>
        <label>
          <span>{tr('admin.roles')}</span>
          <select bind:value={form.roles[0]}>
            {#each roleNames as name}<option value={name}>{name}</option>{/each}
          </select>
        </label>
        <label>
          <span>{tr('admin.llm_budget')}</span>
          <input type="number" min="0.01" step="0.01" bind:value={form.llm_budget_usd} placeholder="15" />
        </label>
        <button type="submit" disabled={busy}>{tr('admin.create')}</button>
        <p class="hint">{tr('admin.password_hint')}</p>
      </form>
    </section>

    <section class="panel">
      <h2>{tr('admin.edit_user')}</h2>
      {#if users.length === 0}
        <p>—</p>
      {:else}
        <label class="block">
          <span>{tr('admin.email')}</span>
          <select
            value={selected}
            onchange={(event) => {
              const user = users.find((entry) => entry.id === (event.currentTarget as HTMLSelectElement).value);
              if (user) select(user);
            }}
          >
            {#each users as user}<option value={user.id}>{user.email}</option>{/each}
          </select>
        </label>

        {#if !manageable}
          <p class="notice" role="status">{tr('admin.not_manageable')}</p>
        {/if}

        <fieldset class="roles" disabled={!manageable || busy}>
          <legend>{tr('admin.roles')}</legend>
          <div class="role-row">
            {#each roleNames as name}
              <label class="check">
                <input
                  type="checkbox"
                  checked={selectedRoles.includes(name)}
                  disabled={roleLocked(name)}
                  title={!selectedRoles.includes(name) && roleNeedsUnheld(name) ? tr('admin.cannot_grant') : undefined}
                  onchange={(event) => toggleRole(name, (event.currentTarget as HTMLInputElement).checked)}
                />
                <span>{name}</span>
              </label>
            {/each}
          </div>
        </fieldset>

        <fieldset class="direct">
          <legend>{tr('admin.direct_index')}</legend>
          <label class="check">
            <input
              type="checkbox"
              bind:checked={directIndexAllowed}
              disabled={!manageable || busy || !canGrantDirectIndex}
            />
            <span>{tr('admin.direct_index_allowed')}</span>
          </label>
          <p class="hint">{tr('admin.direct_index_hint')}</p>
          {#if !canGrantDirectIndex}
            <p class="hint">{tr('admin.direct_index_needs_config')}</p>
          {/if}
          {#if selectedUser?.direct_index_allowed_by}
            <p class="hint">
              {tr('admin.direct_index_granted', {
                user: selectedUser.direct_index_allowed_by,
                date: selectedUser.direct_index_allowed_at
                  ? new Date(selectedUser.direct_index_allowed_at).toLocaleString()
                  : '—',
              })}
            </p>
          {/if}
          {#if !selectedUser?.totp_enabled}
            <p class="hint">{tr('admin.direct_index_needs_totp')}</p>
          {/if}
          {#if !effectivePreview.includes('documents:submit')}
            <p class="hint">{tr('admin.direct_index_needs_submit')}</p>
          {/if}
        </fieldset>

        <fieldset class="permissions">
          <legend>{tr('admin.permissions')}</legend>
          <p class="hint">{tr('admin.permissions_hint')}</p>
          {#if manageable && catalog.some((permission) => !operatorPermissions.has(permission.name))}
            <p class="hint">{tr('admin.cannot_grant')}</p>
          {/if}
          {#each catalog as permission (permission.name)}
            <div class="permission-row" class:locked={!operatorPermissions.has(permission.name)}>
              <div class="permission-text">
                <div class="permission-title">
                  <code>{permission.name}</code>
                  <strong>{tr(`permission.${permission.name}.label`)}</strong>
                </div>
                <p class="description">{tr(`permission.${permission.name}.description`)}</p>
                <p class="badges">
                  {#each permission.roles ?? [] as role}
                    <span class="badge">{tr('admin.via_role', { role })}</span>
                  {/each}
                  {#if permission.totp_required}
                    <span class="badge">{tr('admin.totp_protected')}</span>
                  {/if}
                </p>
                {#if totpHint(permission.name)}
                  <p class="hint totp">{tr('admin.needs_totp')}</p>
                {/if}
              </div>
              <div
                class="tri"
                role="radiogroup"
                aria-label={`${permission.name} ${tr(`permission.${permission.name}.label`)}`}
              >
                {#each STATES as state}
                  <label class:active={permissionStates[permission.name] === state}>
                    <input
                      type="radio"
                      name={`permission-${permission.name}`}
                      value={state}
                      checked={permissionStates[permission.name] === state}
                      disabled={!canEditPermission(permission.name)}
                      onchange={() => setPermissionState(permission.name, state)}
                    />
                    <span>{tr(`admin.permission_${state}`)}</span>
                  </label>
                {/each}
              </div>
            </div>
          {/each}
        </fieldset>

        <section class="effective" aria-live="polite">
          <h3>{tr('admin.effective_permissions')}</h3>
          <p class="hint">{tr('admin.effective_hint')}</p>
          {#if effectivePreview.length === 0}
            <p class="hint">{tr('admin.no_permissions')}</p>
          {:else}
            <ul class="chips">
              {#each effectivePreview as name}
                <li class="chip">
                  <span>{tr(`permission.${name}.label`)}</span>
                  <code>{name}</code>
                </li>
              {/each}
            </ul>
          {/if}
        </section>

        <div class="grid">
          <label><span>{tr('admin.requests_per_day')}</span><input type="number" min="1" bind:value={limits.requests_per_day} disabled={!manageable || busy} /></label>
          <label><span>{tr('admin.text_chars')}</span><input type="number" min="1" bind:value={limits.text_chars} disabled={!manageable || busy} /></label>
          <label><span>{tr('admin.max_file_bytes')}</span><input type="number" min="1" bind:value={limits.max_file_bytes} disabled={!manageable || busy} /></label>
          <label><span>{tr('admin.max_batch_files')}</span><input type="number" min="1" bind:value={limits.max_batch_files} disabled={!manageable || busy} /></label>
          <label><span>{tr('admin.llm_budget')}</span><input type="number" min="0.01" step="0.01" bind:value={limits.llm_budget_usd} disabled={!manageable || busy} /></label>
        </div>

        <div class="actions">
          <button type="button" onclick={save} disabled={busy || !manageable}>{tr('admin.save')}</button>
          {#if editingSelf && manageable}
            <p class="hint">{tr('admin.self_edit_warning')}</p>
          {/if}
          {#if saveError}<p class="error" role="alert">{saveError}</p>{/if}
        </div>
      {/if}
    </section>
  </div>
{/if}

<style>
  .columns {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(22rem, 1fr));
    gap: 1rem;
  }
  .panel {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1.2rem 1.35rem;
    margin-bottom: 1rem;
    overflow-x: auto;
  }
  h2 {
    margin: 0 0 0.75rem;
    font-size: 1rem;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
  }
  th {
    text-align: left;
    color: var(--fs-muted);
    padding: 0.3rem 0.5rem;
    white-space: nowrap;
  }
  td {
    padding: 0.45rem 0.5rem;
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 45%, transparent);
  }
  .right {
    text-align: right;
    white-space: nowrap;
  }
  .explicit {
    display: inline-block;
    margin-left: 0.35rem;
    padding: 0 0.35rem;
    border-radius: 999px;
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-size: 0.75rem;
    font-weight: 700;
    white-space: nowrap;
  }
  .direct-badge {
    display: inline-block;
    margin-left: 0.35rem;
    padding: 0 0.35rem;
    border-radius: 999px;
    background: color-mix(in srgb, var(--fs-true) 18%, transparent);
    color: var(--fs-true);
    font-size: 0.75rem;
    font-weight: 700;
    white-space: nowrap;
  }
  form {
    display: grid;
    gap: 0.75rem;
    max-width: 26rem;
  }
  label {
    display: grid;
    gap: 0.25rem;
    font-size: 0.85rem;
  }
  .block {
    margin-bottom: 0.75rem;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
    margin: 0.75rem 0;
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
  input[type='checkbox'],
  input[type='radio'] {
    padding: 0;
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
    margin-left: 0.25rem;
  }
  button:disabled {
    opacity: 0.6;
    cursor: wait;
  }
  .hint {
    color: var(--fs-muted);
    font-size: 0.8rem;
    margin: 0;
  }
  .notice {
    background: var(--fs-bg);
    border-radius: var(--fs-radius);
    padding: 0.6rem 0.75rem;
    color: var(--fs-text);
    font-size: 0.85rem;
  }
  fieldset {
    border: none;
    margin: 0 0 0.9rem;
    padding: 0;
  }
  legend {
    padding: 0;
    font-size: 0.9rem;
    font-weight: 600;
    margin-bottom: 0.35rem;
  }
  .role-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 1rem;
  }
  .check {
    display: flex;
    align-items: center;
    gap: 0.35rem;
  }
  .direct {
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 45%, transparent);
    padding-top: 0.75rem;
  }
  .permissions {
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 45%, transparent);
    padding-top: 0.75rem;
  }
  .permission-row {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.5rem 1rem;
    padding: 0.55rem 0;
    border-top: 1px solid color-mix(in srgb, var(--fs-border) 25%, transparent);
  }
  .permission-row:first-of-type {
    border-top: none;
  }
  .permission-row.locked {
    opacity: 0.65;
  }
  .permission-text {
    min-width: 14rem;
    flex: 1 1 16rem;
  }
  .permission-title {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.45rem;
  }
  .permission-title code {
    font-size: 0.8rem;
    color: var(--fs-muted);
  }
  .description {
    margin: 0.15rem 0;
    font-size: 0.82rem;
  }
  .badges {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
    margin: 0.15rem 0 0;
  }
  .badge {
    padding: 0 0.4rem;
    border-radius: 999px;
    background: var(--fs-bg);
    color: var(--fs-muted);
    font-size: 0.72rem;
  }
  .tri {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
    border-radius: 0.5rem;
    background: var(--fs-bg);
    padding: 0.15rem;
  }
  .tri label {
    display: flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.3rem 0.5rem;
    border-radius: 0.4rem;
    font-size: 0.78rem;
    cursor: pointer;
  }
  .tri label.active {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-weight: 700;
  }
  .tri input:disabled + span {
    cursor: not-allowed;
  }
  .effective {
    margin: 0.75rem 0 0.25rem;
  }
  .effective h3 {
    margin: 0 0 0.15rem;
    font-size: 0.9rem;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    list-style: none;
    margin: 0.4rem 0 0;
    padding: 0;
  }
  .chip {
    display: inline-flex;
    align-items: baseline;
    gap: 0.3rem;
    padding: 0.15rem 0.45rem;
    border-radius: 999px;
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-size: 0.78rem;
  }
  .chip code {
    font-size: 0.7rem;
    color: var(--fs-text);
    font-weight: 600;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 0.75rem;
  }
  .totp {
    color: var(--fs-false);
  }
  .error {
    color: var(--fs-false);
  }
  .ok {
    color: var(--fs-true);
  }
  @media (max-width: 480px) {
    .grid {
      grid-template-columns: 1fr;
    }
  }
</style>
