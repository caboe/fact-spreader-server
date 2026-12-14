<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import {
    ApiError,
    createCheck,
    getSession,
    listPersonas,
    type CheckInput,
    type Job,
  } from '$lib/api';
  import { promptLogin } from '$lib/auth';
  import { session } from '$lib/session';
  import { t } from '$lib/i18n';
  const tr = $derived($t);

  type Mode = 'text' | 'url' | 'file' | 'image';

  let mode = $state<Mode>('text');
  let text = $state('');
  let url = $state('');
  let file = $state<File | null>(null);
  let persona = $state('factcheck:analyst');
  let language = $state('');
  let includeNarratives = $state(false);
  let personas = $state<{ id: string; label: string }[]>([]);
  let busy = $state(false);
  let error = $state('');
  let job = $state<Job | null>(null);
  let progress = $state(0);
  let statements = $state<string[]>([]);
  let source: EventSource | null = null;

  onMount(async () => {
    if (!$session) {
      try {
        session.set(await getSession());
      } catch {
        session.set(null);
      }
    }
    personas = await listPersonas().catch(() => []);
    // Share target: Android shares text or a URL into "/?text=…" or "/?url=…".
    const params = new URLSearchParams(window.location.search);
    const sharedText = params.get('text')?.trim();
    const sharedUrl = params.get('url')?.trim();
    if (sharedText) {
      mode = 'text';
      text = sharedText;
    } else if (sharedUrl) {
      mode = 'url';
      url = sharedUrl;
    }
    if (sharedText || sharedUrl) {
      window.history.replaceState({}, '', window.location.pathname);
    }
  });
  onDestroy(() => source?.close());

  function chooseMode(next: Mode): void {
    mode = next;
    error = '';
  }

  function pickFile(event: Event): void {
    file = (event.currentTarget as HTMLInputElement).files?.[0] ?? null;
  }

  function listen(jobId: string): void {
    source?.close();
    source = new EventSource(`/v1/factcheck/${encodeURIComponent(jobId)}/events`);
    source.addEventListener('state', (event) => {
      const payload = JSON.parse((event as MessageEvent).data) as {
        state: string;
        progress: number;
      };
      progress = payload.progress ?? 0;
      if (payload.state === 'failed') {
        error = tr('check.failed');
        source?.close();
      }
    });
    source.addEventListener('statement', (event) => {
      const payload = JSON.parse((event as MessageEvent).data) as { text?: string };
      if (payload.text) statements = [...statements, payload.text];
    });
    source.addEventListener('done', () => {
      source?.close();
      goto(`/report/${encodeURIComponent(jobId)}`);
    });
    source.onerror = () => {
      /* EventSource reconnects; the report page also polls. */
    };
  }

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    error = '';
    statements = [];
    if (!$session) {
      promptLogin();
      return;
    }
    busy = true;
    try {
      const input: CheckInput =
        mode === 'text'
          ? { type: 'text', text }
          : mode === 'url'
            ? { type: 'url', url }
            : { type: mode };
      const personaId = persona === 'factcheck:none' ? null : persona.split(':')[1] ?? null;
      const result = await createCheck(
        {
          input,
          persona_id: personaId,
          response_language: language || null,
          mode: 'async',
          include_narratives: includeNarratives,
        },
        mode === 'file' || mode === 'image' ? file : null,
      );
      job = result.job;
      progress = 0;
      listen(result.job.id);
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = false;
    }
  }
</script>

<svelte:head><title>{tr('check.title')} · Fact Spreader</title></svelte:head>

<section class="intro">
  <h1>{tr('check.title')}</h1>
  <p>{tr('check.intro')}</p>
</section>

<form class="checker" onsubmit={submit}>
  <div class="modes" role="group" aria-label={tr('check.title')}>
    {#each ['text', 'url', 'file', 'image'] as candidate}
      <button
        type="button"
        class:active={mode === candidate}
        aria-pressed={mode === candidate}
        onclick={() => chooseMode(candidate as Mode)}
      >
        {tr(`check.${candidate}`)}
      </button>
    {/each}
  </div>

  {#if mode === 'text'}
    <label class="field">
      <span>{tr('check.text')}</span>
      <textarea rows="6" bind:value={text} placeholder={tr('check.placeholder')} required></textarea>
    </label>
  {:else if mode === 'url'}
    <label class="field">
      <span>{tr('check.url')}</span>
      <input type="url" bind:value={url} placeholder={tr('check.url_placeholder')} required />
    </label>
  {:else}
    <label class="field">
      <span>{tr(`check.${mode}`)}</span>
      <input
        type="file"
        accept={mode === 'image' ? 'image/*' : undefined}
        onchange={pickFile}
        required
      />
    </label>
  {/if}

  <div class="row">
    <label class="field compact">
      <span>{tr('check.persona')}</span>
      <select bind:value={persona}>
        {#each personas as option}
          <option value={option.id}>{option.label}</option>
        {/each}
        <option value="factcheck:none">{tr('report.substance')}</option>
      </select>
    </label>
    <label class="field compact">
      <span>{tr('check.language')}</span>
      <select bind:value={language}>
        <option value="">auto</option>
        <option value="en">en</option>
        <option value="de">de</option>
        <option value="fr">fr</option>
        <option value="es">es</option>
      </select>
    </label>
  </div>

  <label class="field check-field">
    <input type="checkbox" bind:checked={includeNarratives} />
    <span>
      {tr('check.narratives')}
      <small>{tr('check.narratives_help')}</small>
    </span>
  </label>

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <button class="submit" type="submit" disabled={busy}>
    {busy ? tr('check.running') : tr('check.submit')}
  </button>
</form>

{#if job}
  <section class="progress" aria-live="polite">
    <h2>{tr('check.running')}</h2>
    <p>
      {tr('state.' + job.state)} · {tr('check.progress')} {Math.round(progress * 100)}%
    </p>
    <progress value={progress} max="1"></progress>
    {#if statements.length > 0}
      <h3>{tr('check.statements')}</h3>
      <ul>
        {#each statements as statement}
          <li>{statement}</li>
        {/each}
      </ul>
    {/if}
  </section>
{/if}

<style>
  .intro {
    margin-bottom: 1.25rem;
  }
  .checker {
    display: grid;
    gap: 1rem;
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow);
    padding: 1.5rem;
  }
  .modes {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
  }
  .modes button {
    border: none;
    background: var(--fs-bg);
    box-shadow: var(--fs-shadow-soft);
    color: var(--fs-text);
    border-radius: 999px;
    padding: 0.35rem 0.8rem;
    font: inherit;
    cursor: pointer;
  }
  .modes button.active {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-weight: 700;
    box-shadow: inset 0 0 0 2px var(--fs-accent);
  }
  .field {
    display: grid;
    gap: 0.35rem;
  }
  .field > span {
    font-size: 0.85rem;
    color: var(--fs-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  textarea,
  input,
  select {
    padding: 0.65rem 0.8rem;
    border-radius: 0.6rem;
    border: 1px solid color-mix(in srgb, var(--fs-border) 60%, transparent);
    background: var(--fs-bg);
    color: var(--fs-text);
    font: inherit;
    width: 100%;
    box-sizing: border-box;
    box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.04);
  }
  textarea:focus,
  input:focus,
  select:focus {
    outline: 2px solid var(--fs-accent);
    outline-offset: 1px;
  }
  .row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1rem;
  }
  .check-field {
    flex-direction: row;
    gap: 0.75rem;
    align-items: flex-start;
    min-height: 44px;
  }
  .check-field input[type='checkbox'] {
    width: 1.25rem;
    height: 1.25rem;
    margin-top: 0.15rem;
    flex: none;
    accent-color: var(--fs-accent);
  }
  .check-field small {
    display: block;
    margin-top: 0.25rem;
    color: var(--fs-muted);
    font-size: 0.85rem;
    font-weight: 400;
  }
  .submit {
    justify-self: start;
    padding: 0.65rem 1.4rem;
    border-radius: 0.5rem;
    border: none;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font: inherit;
    font-weight: 700;
    cursor: pointer;
  }
  .submit:disabled {
    opacity: 0.6;
    cursor: wait;
  }
  .error {
    color: var(--fs-false);
    margin: 0;
  }
  .progress {
    margin-top: 1.5rem;
  }
  progress {
    width: 100%;
  }
  @media (max-width: 40rem) {
    .row {
      grid-template-columns: 1fr;
    }
  }
</style>
