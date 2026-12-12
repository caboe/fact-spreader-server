<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import {
    ApiError,
    getSession,
    setupAdmin,
    setupComplete,
    setupConfirmTotp,
    setupEmbeddingTest,
    setupModerationTest,
    setupModels,
    setupOrganization,
    setupProvider,
    setupStatus,
    type SetupAdminCreated,
    type SetupStatus,
    type SourceGrade,
  } from '$lib/api';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';

  const tr = $derived($t);

  let status = $state<SetupStatus | null>(null);
  const chatModels = $derived(status?.chat_provider?.models ?? []);
  const embeddingModels = $derived(status?.embedding_provider?.models ?? []);
  const STEP_ORDER = ['admin', 'totp', 'organization', 'provider', 'models', 'moderation'];
  // Reopening a finished step is only offered for the configuration steps; the admin and
  // TOTP steps are one-shot. Any provider or model change reopens what depends on it on
  // the server, so a revisited step can never leave a stale assignment behind.
  const REVISITABLE = new Set(['organization', 'provider', 'models', 'moderation']);
  let viewStep = $state<string | null>(null);
  const defaultStep = $derived(
    STEP_ORDER.find((step) => status?.steps?.[step] !== true) ?? null,
  );
  const activeStep = $derived(viewStep ?? defaultStep);
  let admin = $state<SetupAdminCreated | null>(null);
  let recoveryCodes = $state<string[]>([]);
  let providerModels = $state<string[]>([]);
  let moderation = $state<{ backend: string; flagged: boolean; categories: string[] } | null>(null);
  let error = $state('');
  let notice = $state('');
  let busy = $state('');

  // Before the first admin confirms TOTP there is no account to sign in with, so the
  // token-gated first-run steps stay reachable without a session. Once the admin can sign
  // in, /setup is an administrator surface: everyone else gets no content at all (D136).
  const canConfigure = $derived(
    Boolean($session?.user.permissions.includes('config:manage')),
  );
  const needsAdmin = $derived(
    Boolean(status && status.started && (status.steps?.totp || status.complete)),
  );
  const allowed = $derived(
    Boolean(status && (!needsAdmin || canConfigure)) || recoveryCodes.length > 0,
  );

  let token = $state('');
  let email = $state('');
  let password = $state('');
  let displayName = $state('');
  let code = $state('');
  let name = $state('Fact Spreader');
  let organization = $state('');
  let contact = $state('');
  let overviewPublic = $state(false);
  let budget = $state<number | undefined>(undefined);
  // The wizard offers B (the default) and D; A and C are chosen in the console only.
  let gateMinQuality = $state<SourceGrade>('B');
  // Off by default: enabling it is a deliberate trust decision (D155).
  let directIndexEnabled = $state(false);
  let providerName = $state('deepseek');
  let baseUrl = $state('https://api.deepseek.com/v1');
  let apiKey = $state('');
  let isLocal = $state(false);
  let providerUse = $state<'chat' | 'embedding'>('chat');
  let chatModel = $state('');
  let embeddingModel = $state('');
  let multilingual = $state(true);
  // Saving is allowed only for the model the last embedding test accepted (D139).
  const embeddingTestPassed = $derived(
    Boolean(
      status?.embedding_test?.passed &&
        status.embedding_test.model === embeddingModel.trim() &&
        status.embedding_test.multilingual === multilingual,
    ),
  );

  onMount(load);

  async function load(): Promise<void> {
    error = '';
    const current = await getSession().catch(() => null);
    session.set(current);
    let loaded: SetupStatus;
    try {
      loaded = await setupStatus();
    } catch (cause) {
      if (cause instanceof ApiError && (cause.status === 401 || cause.status === 403)) {
        // The server hides the status once the wizard has an owner.
        status = null;
        if (cause.status === 401) await goto('/login');
        return;
      }
      error = cause instanceof ApiError ? cause.message : tr('common.error');
      return;
    }
    status = loaded;
    if (loaded.organization_setup) {
      name = loaded.organization_setup.name;
      organization = loaded.organization_setup.organization ?? '';
      contact = loaded.organization_setup.contact ?? '';
      overviewPublic = loaded.organization_setup.overview_public;
      budget = loaded.organization_setup.monthly_budget_usd ?? undefined;
      gateMinQuality = loaded.organization_setup.gate_min_quality ?? 'B';
      directIndexEnabled = loaded.organization_setup.direct_index_enabled ?? false;
    }
    // Both uses must answer before the step closes. After the chat endpoint has passed,
    // point the form at the embedding use so the next test is the one that is missing;
    // the same provider may serve both and is simply tested once per use.
    if (loaded.chat_provider && !loaded.embedding_provider) providerUse = 'embedding';
    else if (!loaded.chat_provider && loaded.embedding_provider) providerUse = 'chat';
    prefillProvider();
    // A saved assignment prefills the form. Without one the typed values stay: a test or a
    // provider change must not erase what the operator is entering.
    if (loaded.assigned_models) {
      chatModel = loaded.assigned_models.chat_model;
      embeddingModel = loaded.assigned_models.embedding_model;
      multilingual = loaded.assigned_models.multilingual ?? true;
    }
    // Mirror the server rule on the client: a signed-out visitor on a claimed instance
    // signs in first; a signed-in non-admin sees no content.
    if (loaded.started && (loaded.steps?.totp || loaded.complete) && !current) await goto('/login');
  }

  function stepDone(step: string): boolean {
    return status?.steps?.[step] === true;
  }

  // A configuration step is reachable once every step before it is done, so the progress
  // pills can move back to any finished step and forward to the next open one.
  function canRevisit(step: string): boolean {
    if (!REVISITABLE.has(step)) return false;
    if (stepDone(step)) return true;
    const frontier = defaultStep ? STEP_ORDER.indexOf(defaultStep) : STEP_ORDER.length;
    return STEP_ORDER.indexOf(step) <= frontier;
  }

  function openStep(step: string): void {
    if (!canRevisit(step)) return;
    viewStep = step;
    moderation = null;
    if (step === 'provider') prefillProvider();
  }

  // The saved provider of the selected use fills the form, so going back does not ask for
  // the name, the URL or the key again. The stored key itself is never shown.
  function prefillProvider(): void {
    const saved = providerUse === 'chat' ? status?.chat_provider : status?.embedding_provider;
    if (!saved) return;
    providerName = saved.name;
    baseUrl = saved.base_url;
    isLocal = saved.is_local;
  }

  const savedKeyStored = $derived(
    Boolean(
      providerUse === 'chat' ? status?.chat_provider?.has_key : status?.embedding_provider?.has_key,
    ),
  );

  async function createAdmin(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'admin';
    error = '';
    try {
      admin = await setupAdmin({
        token,
        email,
        password,
        display_name: displayName,
      });
      notice = tr('setup.admin_created');
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function confirmTotp(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'totp';
    error = '';
    try {
      const result = await setupConfirmTotp(token, code);
      recoveryCodes = result.recovery_codes;
      notice = tr('setup.totp_confirmed');
      code = '';
      // The status is administrator-only from this point. Keep the confirmed step in
      // memory so the one-time recovery codes stay visible until the operator signs in.
      status = status
        ? { ...status, steps: { ...status.steps, totp: true }, next_step: 'organization' }
        : status;
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function saveOrganization(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'organization';
    error = '';
    try {
      status = await setupOrganization({
        name,
        organization: organization || undefined,
        contact: contact || undefined,
        overview_public: overviewPublic,
        monthly_budget_usd: budget,
        gate_min_quality: gateMinQuality,
        direct_index_enabled: directIndexEnabled,
      });
      notice = tr('setup.organization_saved');
      viewStep = null;
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function testProvider(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'provider';
    error = '';
    try {
      const result = await setupProvider({
        name: providerName,
        base_url: baseUrl,
        api_key: apiKey || undefined,
        is_local: isLocal,
        use: providerUse,
      });
      providerModels = result.models;
      notice =
        providerUse === 'embedding' && result.models.length === 0
          ? tr('setup.provider_ok_no_list')
          : tr('setup.provider_ok', { count: result.models.length });
      apiKey = '';
      viewStep = null;
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function assignModels(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = 'models';
    error = '';
    try {
      await setupModels({
        chat_model: chatModel,
        embedding_model: embeddingModel,
        embedding_dim: status?.embedding_dim ?? undefined,
        multilingual,
      });
      notice = tr('setup.models_saved');
      viewStep = null;
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function testEmbedding(): Promise<void> {
    const model = embeddingModel.trim();
    if (!model) return;
    busy = 'embedding';
    error = '';
    try {
      const result = await setupEmbeddingTest({ model, multilingual });
      await load();
      // load() clears the messages, so the verdict is set after the status is refreshed.
      if (result.passed) notice = tr('setup.embedding_test_ok', { dim: result.dimension ?? '' });
      else error = tr('setup.embedding_test_failed', { detail: result.detail });
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function runModeration(): Promise<void> {
    busy = 'moderation';
    error = '';
    try {
      moderation = await setupModerationTest();
      notice = moderation.flagged ? tr('setup.moderation_failed') : tr('setup.moderation_ok');
      viewStep = null;
      await load();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function finish(): Promise<void> {
    busy = 'complete';
    error = '';
    try {
      await setupComplete();
      notice = tr('setup.complete');
      await load();
      await goto('/');
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }
</script>

<svelte:head><title>{tr('setup.title')} · Fact Spreader</title></svelte:head>

{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if notice}<p class="ok" role="status">{notice}</p>{/if}

{#if allowed}
<h1>{tr('setup.title')}</h1>
<p class="intro">{tr('setup.intro')}</p>

{#if status?.complete}
  <section class="panel">
    <p>{tr('setup.already_complete')}</p>
    <a href="/">{tr('setup.open_app')}</a>
  </section>
{:else if status}
  <ol class="steps" aria-label={tr('setup.progress')}>
    {#each STEP_ORDER as step}
      <li>
        {#if canRevisit(step)}
          <button
            type="button"
            class="step"
            class:done={stepDone(step)}
            class:active={activeStep === step}
            aria-current={activeStep === step ? 'step' : undefined}
            onclick={() => openStep(step)}
          >
            <span>{tr(`setup.step_${step}`)}</span>
            <span class="mark">{stepDone(step) ? '✓' : '·'}</span>
          </button>
        {:else}
          <span
            class="step"
            class:done={stepDone(step)}
            class:active={activeStep === step}
            aria-current={activeStep === step ? 'step' : undefined}
          >
            <span>{tr(`setup.step_${step}`)}</span>
            <span class="mark">{stepDone(step) ? '✓' : '·'}</span>
          </span>
        {/if}
      </li>
    {/each}
  </ol>
  <p class="meta">{tr('setup.revisit_hint')}</p>

  {#if !stepDone('admin')}
    <section class="panel">
      <h2>{tr('setup.step_admin')}</h2>
      <form onsubmit={createAdmin}>
        <label class="field"><span>{tr('setup.token')}</span><input type="password" bind:value={token} required /></label>
        <label class="field"><span>{tr('login.email')}</span><input type="email" bind:value={email} required /></label>
        <label class="field"><span>{tr('login.password')}</span><input type="password" bind:value={password} required /></label>
        <label class="field"><span>{tr('setup.display_name')}</span><input type="text" bind:value={displayName} required /></label>
        <button type="submit" disabled={busy === 'admin'}>{tr('setup.create_admin')}</button>
      </form>
    </section>
  {:else if !stepDone('totp')}
    <section class="panel">
      <h2>{tr('setup.step_totp')}</h2>
      {#if admin}
        <p class="meta">{tr('setup.totp_hint')}</p>
        <p class="mono secret">{admin.totp_secret}</p>
        <p class="meta mono">{admin.provisioning_uri}</p>
      {:else}
        <p class="meta">{tr('setup.totp_after_reload')}</p>
      {/if}
      <form onsubmit={confirmTotp}>
        <label class="field"><span>{tr('setup.totp_code')}</span><input type="text" inputmode="numeric" bind:value={code} required /></label>
        <button type="submit" disabled={busy === 'totp' || !token || !code}>{tr('setup.confirm_totp')}</button>
      </form>
    </section>
  {:else if recoveryCodes.length > 0}
    <section class="panel">
      <h2>{tr('setup.recovery')}</h2>
      <p class="warn">{tr('setup.recovery_warning')}</p>
      <ul class="codes">{#each recoveryCodes as recoveryCode}<li class="mono">{recoveryCode}</li>{/each}</ul>
      <a href="/login">{tr('setup.sign_in')}</a>
    </section>
  {:else if activeStep === 'organization'}
    <section class="panel">
      <h2>{tr('setup.step_organization')}</h2>
      <form onsubmit={saveOrganization}>
        <label class="field"><span>{tr('setup.instance_name')}</span><input type="text" bind:value={name} required /></label>
        <label class="field"><span>{tr('setup.organization')}</span><input type="text" bind:value={organization} /></label>
        <label class="field"><span>{tr('setup.contact')}</span><input type="text" bind:value={contact} /></label>
        <label class="check"><input type="checkbox" bind:checked={overviewPublic} /><span>{tr('setup.overview_public')}</span></label>
        <label class="field"><span>{tr('setup.monthly_budget')}</span><input type="number" min="1" step="0.01" bind:value={budget} /></label>
        <fieldset class="gate-choice">
          <legend>{tr('setup.gate_title')}</legend>
          <label class="radio">
            <input type="radio" name="gate-min-quality" value="B" bind:group={gateMinQuality} />
            <span>{tr('setup.gate_b')}</span>
          </label>
          <p class="meta gate-hint">{tr('setup.gate_b_hint')}</p>
          <label class="radio">
            <input type="radio" name="gate-min-quality" value="D" bind:group={gateMinQuality} />
            <span>{tr('setup.gate_d')}</span>
          </label>
          <p class="meta gate-hint">{tr('setup.gate_d_hint')}</p>
          <p class="meta">{tr('setup.gate_common')}</p>
        </fieldset>
        <fieldset class="direct-choice">
          <legend>{tr('setup.direct_index_title')}</legend>
          <label class="check">
            <input type="checkbox" bind:checked={directIndexEnabled} />
            <span>{tr('setup.direct_index_label')}</span>
          </label>
          <p class="meta">{tr('setup.direct_index_hint')}</p>
          {#if directIndexEnabled}
            <p class="warn" role="status">{tr('setup.direct_index_warning')}</p>
          {/if}
        </fieldset>
        <button type="submit" disabled={busy === 'organization'}>{tr('common.save')}</button>
      </form>
    </section>
  {:else if activeStep === 'provider'}
    <section class="panel">
      <h2>{tr('setup.step_provider')}</h2>
      <dl class="provider-states">
        <div>
          <dt>{tr('setup.provider_chat')}</dt>
          <dd>
            {#if status.chat_provider}
              <strong>{status.chat_provider.name}</strong>
              <span class="mono">{status.chat_provider.base_url}</span>
              <span class="badge">{tr('setup.provider_models', { count: status.chat_provider.models?.length ?? 0 })}</span>
            {:else}
              <span class="warn">{tr('setup.provider_missing')}</span>
            {/if}
          </dd>
        </div>
        <div>
          <dt>{tr('setup.provider_embedding')}</dt>
          <dd>
            {#if status.embedding_provider}
              <strong>{status.embedding_provider.name}</strong>
              <span class="mono">{status.embedding_provider.base_url}</span>
              <span class="badge">{tr('setup.provider_models', { count: status.embedding_provider.models?.length ?? 0 })}</span>
            {:else}
              <span class="warn">{tr('setup.provider_missing')}</span>
            {/if}
          </dd>
        </div>
      </dl>
      <p class="meta">{tr('setup.provider_hint')}</p>
      <form onsubmit={testProvider}>
        <label class="field"><span>{tr('setup.provider_name')}</span><input type="text" bind:value={providerName} required /></label>
        <label class="field"><span>{tr('setup.base_url')}</span><input type="url" bind:value={baseUrl} required /></label>
        <label class="field"><span>{tr('setup.api_key')}</span>
          <input type="password" bind:value={apiKey} placeholder={savedKeyStored ? tr('setup.key_saved') : ''} autocomplete="off" />
        </label>
        <label class="check"><input type="checkbox" bind:checked={isLocal} /><span>{tr('setup.local_provider')}</span></label>
        <label class="field"><span>{tr('setup.provider_use')}</span>
          <select bind:value={providerUse} onchange={prefillProvider}><option value="chat">chat</option><option value="embedding">embedding</option></select>
        </label>
        <div class="row">
          <button type="button" class="ghost" onclick={() => openStep('organization')}>{tr('setup.back', { step: tr('setup.step_organization') })}</button>
          <button type="submit" disabled={busy === 'provider'}>{tr('setup.test_provider')}</button>
        </div>
      </form>
      {#if providerModels.length > 0}
        <p class="meta">{tr('setup.models_found')}: {providerModels.slice(0, 8).join(', ')}{#if providerModels.length > 8}…{/if}</p>
      {/if}
    </section>
  {:else if activeStep === 'models'}
    <section class="panel">
      <h2>{tr('setup.step_models')}</h2>
      <form onsubmit={assignModels}>
        <label class="field"><span>{tr('setup.chat_model')}</span>
          <input type="text" list="setup-chat-models" bind:value={chatModel} required />
        </label>
        <label class="field"><span>{tr('setup.embedding_model')}</span>
          <input type="text" list="setup-embedding-models" bind:value={embeddingModel} required />
        </label>
        <p class="meta">{tr('setup.model_choice_hint')}</p>
        {#if embeddingModels.length > 0}
          <p class="meta">{tr('setup.embedding_list_hint')}</p>
        {:else}
          <p class="meta">{tr('setup.embedding_no_list')}</p>
        {/if}
        <label class="field"><span>{tr('setup.embedding_dim')}</span><input type="number" value={status.embedding_dim ?? ''} readonly /></label>
        <p class="meta">{tr('setup.embedding_dim_hint', { dim: status.embedding_dim ?? '' })}</p>
        <label class="check"><input type="checkbox" bind:checked={multilingual} /><span>{tr('setup.multilingual')}</span></label>
        <div class="row">
          <button type="button" class="ghost" onclick={testEmbedding} disabled={busy === 'embedding' || !embeddingModel.trim()}>{tr('setup.embedding_test')}</button>
          {#if embeddingTestPassed}
            <span class="badge pass">{tr('setup.embedding_test_ok', { dim: status.embedding_test?.dimension ?? '' })}</span>
          {:else}
            <span class="meta">{tr('setup.embedding_test_required')}</span>
          {/if}
        </div>
        <div class="row">
          <button type="button" class="ghost" onclick={() => openStep('provider')}>{tr('setup.back', { step: tr('setup.step_provider') })}</button>
          <button type="submit" disabled={busy === 'models' || !embeddingTestPassed}>{tr('common.save')}</button>
        </div>
      </form>
      <datalist id="setup-chat-models">
        {#each chatModels as model}<option value={model}></option>{/each}
      </datalist>
      <datalist id="setup-embedding-models">
        {#each embeddingModels as model}<option value={model}></option>{/each}
      </datalist>
    </section>
  {:else if activeStep === 'moderation'}
    <section class="panel">
      <h2>{tr('setup.step_moderation')}</h2>
      <p class="meta">{tr('setup.moderation_hint')}</p>
      <div class="row">
        <button type="button" class="ghost" onclick={() => openStep('models')}>{tr('setup.back', { step: tr('setup.step_models') })}</button>
        <button type="button" onclick={runModeration} disabled={busy === 'moderation'}>{tr('setup.run_moderation')}</button>
        {#if moderation}
          <span class="badge" class:pass={!moderation.flagged} class:fail={moderation.flagged}>
            {moderation.flagged ? tr('setup.moderation_failed') : tr('setup.moderation_ok')}
          </span>
        {/if}
      </div>
    </section>
  {:else}
    <section class="panel">
      <h2>{tr('setup.finish')}</h2>
      <p class="meta">{tr('setup.all_steps_done')}</p>
      <button type="button" onclick={finish} disabled={busy === 'complete'}>{tr('setup.finish')}</button>
    </section>
  {/if}
{/if}
{/if}

<style>
  .intro {
    color: var(--fs-muted);
  }
  .steps {
    list-style: none;
    padding: 0;
    margin: 1rem 0;
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }
  .steps li {
    display: flex;
  }
  .step {
    display: flex;
    gap: 0.4rem;
    align-items: center;
    padding: 0.35rem 0.7rem;
    border: 0;
    border-radius: 999px;
    background: var(--fs-surface);
    box-shadow: var(--fs-shadow-soft);
    color: inherit;
    font: inherit;
    font-size: 0.85rem;
  }
  button.step {
    cursor: pointer;
  }
  .step.active {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-weight: 700;
  }
  .step.done .mark {
    color: var(--fs-true);
  }
  .step:focus-visible {
    outline: 2px solid var(--fs-accent);
    outline-offset: 2px;
  }
  .panel {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1.2rem;
    display: grid;
    gap: 0.8rem;
  }
  .panel h2 {
    margin: 0;
  }
  form {
    display: grid;
    gap: 0.7rem;
  }
  .field {
    display: grid;
    gap: 0.25rem;
    font-size: 0.9rem;
  }
  .field span {
    color: var(--fs-muted);
  }
  .field input,
  .field select {
    padding: 0.5rem;
    font: inherit;
    border-radius: 0.4rem;
    border: 1px solid var(--fs-border);
    background: var(--fs-bg);
    color: var(--fs-text);
  }
  .check {
    display: flex;
    gap: 0.4rem;
    align-items: center;
    font-size: 0.88rem;
  }
  .gate-choice {
    display: grid;
    gap: 0.35rem;
    margin: 0;
    padding: 0.75rem 0.9rem 0.65rem;
    border: 1px solid var(--fs-border);
    border-radius: 0.5rem;
  }
  .gate-choice legend {
    font-weight: 600;
    padding: 0 0.3rem;
  }
  .direct-choice {
    display: grid;
    gap: 0.45rem;
    margin: 0;
    padding: 0.75rem 0.9rem 0.65rem;
    border: 1px solid var(--fs-border);
    border-radius: 0.5rem;
  }
  .direct-choice legend {
    font-weight: 600;
    padding: 0 0.3rem;
  }
  .radio {
    display: flex;
    gap: 0.45rem;
    align-items: center;
    font-size: 0.9rem;
  }
  .gate-hint {
    margin: 0 0 0.35rem 1.6rem;
  }
  button {
    justify-self: start;
    font: inherit;
    padding: 0.45rem 0.95rem;
    border-radius: 0.5rem;
    border: none;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font-weight: 600;
    cursor: pointer;
  }
  button.ghost {
    background: var(--fs-bg);
    color: var(--fs-text);
    box-shadow: var(--fs-shadow-soft);
  }
  button:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  .row {
    display: flex;
    gap: 0.6rem;
    align-items: center;
    flex-wrap: wrap;
  }
  .meta {
    color: var(--fs-muted);
    font-size: 0.82rem;
    margin: 0;
  }
  .provider-states {
    display: grid;
    gap: 0.45rem;
    margin: 0;
  }
  .provider-states div {
    display: grid;
    grid-template-columns: 9rem 1fr;
    gap: 0.4rem;
    align-items: baseline;
  }
  .provider-states dt {
    color: var(--fs-muted);
    font-size: 0.85rem;
  }
  .provider-states dd {
    margin: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    align-items: baseline;
  }
  .mono {
    font-family: var(--fs-mono, ui-monospace, monospace);
  }
  .secret {
    background: var(--fs-bg);
    padding: 0.5rem 0.7rem;
    border-radius: 0.4rem;
    word-break: break-all;
  }
  .codes {
    list-style: none;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
    gap: 0.3rem;
  }
  .codes li {
    background: var(--fs-bg);
    padding: 0.3rem 0.5rem;
    border-radius: 0.35rem;
  }
  .warn {
    color: var(--fs-warn, #b45309);
    font-weight: 600;
    margin: 0;
  }
  .badge {
    padding: 0.2rem 0.6rem;
    border-radius: 999px;
    background: var(--fs-bg);
    font-size: 0.82rem;
  }
  .badge.pass {
    color: var(--fs-true);
  }
  .badge.fail {
    color: var(--fs-false);
  }
  .error {
    color: var(--fs-false);
  }
  .ok {
    color: var(--fs-true);
  }
</style>
