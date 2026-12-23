<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { ApiError, getClaim, type CheckResponse } from '$lib/api';
  import Report from '$lib/Report.svelte';
  import { t } from '$lib/i18n';
  const tr = $derived($t);

  let response = $state<CheckResponse | null>(null);
  let error = $state('');
  const resultId = $derived($page.params.resultId ?? '');

  onMount(async () => {
    try {
      response = (await getClaim(resultId)).result;
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  });
</script>

<svelte:head><title>{tr('report.title')} · Fact Spreader</title></svelte:head>

<h1>{tr('report.title')}</h1>

{#if error}
  <p class="error" role="alert">{error}</p>
{:else if !response}
  <p>{tr('common.loading')}</p>
{:else}
  <Report {response} />
{/if}

<style>
  .error {
    color: var(--fs-false);
  }
</style>
