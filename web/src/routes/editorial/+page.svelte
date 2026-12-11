<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';
  import {
    ApiError,
    type DocumentInfo,
    type EditorContradiction,
    type FederationPeerInfo,
    type EditorGap,
    approveDocument,
    bulkDeleteDocuments,
    bulkUpdateDocumentQuality,
    deleteDocument,
    getDocument,
    getDocumentContent,
    getIndexingStatus,
    listContradictions,
    listFederationPeers,
    listGaps,
    listReviewQueue,
    rejectDocument,
    recheckGap,
    reparseDocument,
    restartDocumentIndex,
    updateContradiction,
    updateDocumentQuality,
    updateFigure,
    updateGap,
    withdrawDocument,
    type IndexingStatusItem,
    type IndexingStatusResponse,
    type ReviewQueueFiltersPayload,
    type SourceGrade,
  } from '$lib/api';
  import { session } from '$lib/session';
  import { t, warningLabel } from '$lib/i18n';
  import { safeHttpUrl } from '$lib/urls';

  const tr = $derived($t);
  type Tab = 'queue' | 'contradictions' | 'gaps';

  let tab = $state<Tab>('queue');
  let queue = $state<DocumentInfo[]>([]);
  /** Filter-scoped match count from the queue response, independent of the page limit. */
  let queueTotal = $state(0);
  /** True when the selection covers every document matching the filters, not just this page. */
  let allMatching = $state(false);
  let queueScrollEl: HTMLDivElement | null = $state(null);
  /* Scroll affordance: the list scrolls inside its own box, so a fade at the
   * edge the user has not reached yet signals that more documents follow. */
  let queueAtTop = $state(true);
  let queueAtBottom = $state(true);
  let indexingStatus = $state<IndexingStatusResponse>({ active: [], aborted: [] });
  let counts = $state<Record<string, number>>({});
  let progressTimer: ReturnType<typeof setInterval> | null = null;
  let filters = $state({
    state: '',
    q: '',
    source_quality: '',
    publisher: '',
    language: '',
    origin: '' as '' | 'local' | 'imported',
  });
  let peers = $state<FederationPeerInfo[]>([]);
  let selectedIds = $state<string[]>([]);
  let detail = $state<DocumentInfo | null>(null);
  let content = $state('');
  let duplicateTarget = $state<DocumentInfo | null>(null);
  let duplicateTargetMissing = $state(false);
  let figureDraft = $state<Record<string, string>>({});
  let contradictions = $state<EditorContradiction[]>([]);
  let gaps = $state<EditorGap[]>([]);
  let error = $state('');
  let notice = $state('');
  let busy = $state('');

  let licenseConfirmed = $state(false);
  let redistribution = $state<'metadata_only' | 'excerpts_only' | 'full_text'>('metadata_only');
  let approvalQuality = $state<SourceGrade | ''>('');
  let batchQuality = $state<SourceGrade | ''>('');
  let headerQuality = $state<SourceGrade | 'mixed' | ''>('');
  let note = $state('');
  let rejectReason = $state('');
  let withdrawReason = $state('');

  const GRADES: SourceGrade[] = ['A', 'B', 'C', 'D'];
  // Mirrors the server rule: a submission that never entered the corpus may be deleted;
  // from approval on the document can be citable and must be withdrawn instead.
  const DELETABLE_STATES = [
    'received',
    'parsing',
    'parsed',
    'warning',
    'ready',
    'duplicate',
    'failed',
    'rejected',
  ];
  const COUNT_FILTERS: Record<string, string> = {
    ready: 'ready',
    warnings: 'warning',
    duplicates: 'duplicate',
    approved: 'approved',
    indexed: 'indexed',
  };
  const canReview = $derived(
    Boolean($session?.user.permissions.includes('documents:review')),
  );
  const canDelete = $derived(detail !== null && DELETABLE_STATES.includes(detail.state));
  const allVisibleSelected = $derived(
    queue.length > 0 && queue.every((document) => selectedIds.includes(document.id)),
  );
  /** More documents match the filters than this page returned. */
  const hasMore = $derived(queueTotal > queue.length);
  /** The badge counts the whole matched set in all-matching mode and the page rows otherwise. */
  const selectionCount = $derived(allMatching ? queueTotal : selectedIds.length);
  /** The page is fully selected and other matching documents are not loaded. */
  const pageSelectionBanner = $derived(allVisibleSelected && hasMore && !allMatching);
  const selectedDocuments = $derived(queue.filter((document) => selectedIds.includes(document.id)));
  const qualityEligible = $derived(
    selectedDocuments.length > 0 &&
      selectedDocuments.every((document) =>
        ['approved', 'indexing', 'indexed'].includes(document.state),
      ),
  );
  const canApplyQuality = $derived(
    allMatching
      ? queueTotal > 0 && ['A', 'B', 'C', 'D'].includes(headerQuality)
      : qualityEligible && ['A', 'B', 'C', 'D'].includes(headerQuality),
  );
  const approvableSelected = $derived(
    selectedDocuments.length > 0 &&
      selectedDocuments.every((document) =>
        ['ready', 'warning', 'parsed'].includes(document.state),
      ),
  );
  // Only submissions that never entered the corpus can be deleted. Approved,
  // indexing or indexed selections must be withdrawn instead, so they are
  // counted separately and stay selected.
  const deletableSelected = $derived(
    selectedDocuments.filter((document) => DELETABLE_STATES.includes(document.state)),
  );
  const canDeleteSelected = $derived(
    busy !== 'delete-bulk' && (allMatching ? queueTotal > 0 : deletableSelected.length > 0),
  );
  const activeIndexing = $derived(indexingStatus.active ?? []);
  const abortedIndexing = $derived(indexingStatus.aborted ?? []);
  const approvedCohort = $derived(
    (counts.approved ?? 0) + (counts.indexing ?? 0) + (counts.indexed ?? 0),
  );
  const indexingPending = $derived(
    (counts.approved ?? 0) + (counts.indexing ?? 0),
  );
  const progressPercent = $derived(
    approvedCohort > 0
      ? Math.round(((counts.indexed ?? 0) / approvedCohort) * 100)
      : 0,
  );
  const failedCount = $derived(counts.failed ?? 0);

  onMount(async () => {
    await Promise.all([loadQueue(), loadContradictions(), loadGaps(), loadPeers()]);
    await loadIndexing();
    const requested = new URLSearchParams(window.location.search).get('document');
    if (requested) await openDocumentById(requested);
    progressTimer = setInterval(() => {
      if ((counts.approved ?? 0) + (counts.indexing ?? 0) > 0) void loadProgress();
    }, 5000);
  });

  onDestroy(() => {
    if (progressTimer) clearInterval(progressTimer);
  });

  async function loadPeers(): Promise<void> {
    try {
      peers = (await listFederationPeers()).data ?? [];
    } catch {
      /* the origin labels are optional; the queue must still render */
    }
  }

  const peerByInstance = $derived(
    new Map(peers.map((peer) => [peer.instance_id, peer])),
  );
  const blockedPeers = $derived(peers.filter((peer) => peer.status === 'blocked'));

  function peerLabel(document: DocumentInfo): string {
    if (!document.via_instance_id) return '';
    return peerByInstance.get(document.via_instance_id)?.name || document.via_instance_id;
  }

  function peerMode(document: DocumentInfo): string {
    if (!document.via_instance_id) return '';
    return peerByInstance.get(document.via_instance_id)?.approval_mode ?? '';
  }

  function basisValue(document: DocumentInfo, key: string): string {
    const value = document.source_quality_basis?.[key];
    return value === undefined || value === null ? '—' : String(value);
  }

  async function loadIndexing(): Promise<void> {
    try {
      indexingStatus = await getIndexingStatus();
    } catch {
      /* keep the last visible progress */
    }
  }

  async function loadProgress(): Promise<void> {
    try {
      const snapshot = await listReviewQueue({ state: 'all', limit: 1 });
      counts = snapshot.counts;
    } catch {
      /* keep the last visible progress */
    }
    await loadIndexing();
  }

  async function openIndexDocument(item: IndexingStatusItem): Promise<void> {
    try {
      await selectDocument(await getDocument(item.document_id));
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  function indexJobReason(item: IndexingStatusItem): string {
    if (!item.job_id) return tr('editorial.aborted_no_job');
    if (item.stale) return tr('editorial.aborted_stale');
    if (item.job_state === 'failed') return tr('editorial.aborted_failed');
    return stateLabel(item.job_state ?? 'failed');
  }

  function indexJobError(item: IndexingStatusItem): string {
    const message = item.error?.message;
    return typeof message === 'string' ? message : '';
  }

  async function restartIndex(item: IndexingStatusItem): Promise<void> {
    busy = `restart:${item.document_id}`;
    error = '';
    notice = '';
    try {
      const updated = await restartDocumentIndex(item.document_id);
      if (detail?.id === updated.id) detail = updated;
      notice = tr('editorial.restart_ok');
      await loadQueue();
      await loadProgress();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function applyCountFilter(key: string): Promise<void> {
    const state = COUNT_FILTERS[key];
    if (!state) return;
    filters.state = state;
    await loadQueue();
  }

  async function loadQueue(): Promise<void> {
    error = '';
    try {
      const result = await listReviewQueue({ ...filters, limit: 200 });
      queue = result.data;
      counts = result.counts;
      queueTotal = result.total;
      // Any reload, including one triggered by a filter, leaves the all-matching mode.
      allMatching = false;
      selectedIds = [];
      syncHeaderQuality();
      await tick();
      updateQueueScrollHints();
      if (!detail && queue.length > 0) await selectDocument(queue[0]!);
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  async function loadContradictions(): Promise<void> {
    try {
      contradictions = (await listContradictions()).data;
    } catch {
      contradictions = [];
    }
  }

  async function loadGaps(): Promise<void> {
    try {
      gaps = (await listGaps({ sort: 'frequency' })).data;
    } catch {
      gaps = [];
    }
  }

  async function selectDocument(document: DocumentInfo): Promise<void> {
    detail = document;
    content = '';
    duplicateTarget = null;
    duplicateTargetMissing = false;
    figureDraft = Object.fromEntries(
      (document.figures ?? []).map((figure) => [figure.id, figure.description ?? '']),
    );
    licenseConfirmed = false;
    approvalQuality = '';
    note = '';
    rejectReason = '';
    withdrawReason = '';
    try {
      const [fresh, text] = await Promise.all([
        getDocument(document.id),
        getDocumentContent(document.id),
      ]);
      detail = fresh;
      content = text;
      if (fresh.duplicate_of) await loadDuplicateTarget(fresh.duplicate_of);
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  /** Open a document by id, e.g. the target of a batch's "open duplicate" link. */
  async function openDocumentById(id: string): Promise<void> {
    try {
      await selectDocument(await getDocument(id));
      scrollDetailIntoView();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    }
  }

  async function loadDuplicateTarget(id: string): Promise<void> {
    try {
      duplicateTarget = await getDocument(id);
    } catch {
      duplicateTarget = null;
      duplicateTargetMissing = true;
    }
  }

  async function openDuplicate(): Promise<void> {
    if (!duplicateTarget) return;
    error = '';
    notice = '';
    await selectDocument(duplicateTarget);
    scrollDetailIntoView();
  }

  function updateQueueScrollHints(): void {
    const el = queueScrollEl;
    if (!el) return;
    queueAtTop = el.scrollTop <= 4;
    queueAtBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 4;
  }

  function scrollDetailIntoView(): void {
    document
      .getElementById('editorial-detail')
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function removeDocument(): Promise<void> {
    if (!detail || !canDelete) return;
    if (!window.confirm(tr('editorial.delete_confirm', { title: detail.title }))) return;
    busy = 'delete';
    error = '';
    notice = '';
    try {
      await deleteDocument(detail.id);
      detail = null;
      content = '';
      duplicateTarget = null;
      duplicateTargetMissing = false;
      notice = tr('editorial.deleted_ok');
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function refreshSelected(): Promise<void> {
    if (!detail) return;
    const fresh = await getDocument(detail.id);
    detail = fresh;
    if (!queue.some((item) => item.id === fresh.id)) return;
    queue = queue.map((item) => (item.id === fresh.id ? fresh : item));
  }

  function syncHeaderQuality(): void {
    // Entering all-matching mode resets the selector explicitly; calls made while the
    // mode is active (for example a row-level quality change) leave the choice alone.
    if (allMatching) return;
    const values = new Set(selectedDocuments.map((document) => document.source_quality));
    headerQuality =
      selectedDocuments.length === 0
        ? ''
        : values.size === 1
          ? ([...values][0] as SourceGrade)
          : 'mixed';
  }

  /** Select every document matching the current filters on the server. */
  function selectAllMatching(): void {
    if (queueTotal === 0) return;
    allMatching = true;
    selectedIds = [];
    headerQuality = '';
  }

  function clearSelection(): void {
    allMatching = false;
    selectedIds = [];
    syncHeaderQuality();
  }

  function toggle(document: DocumentInfo): void {
    // Individual rows are checked and disabled in all-matching mode.
    if (allMatching) return;
    selectedIds = selectedIds.includes(document.id)
      ? selectedIds.filter((id) => id !== document.id)
      : [...selectedIds, document.id];
    syncHeaderQuality();
  }

  function toggleAll(event: Event): void {
    const checked = (event.currentTarget as HTMLInputElement).checked;
    if (allMatching) {
      if (!checked) clearSelection();
      return;
    }
    selectedIds = checked ? queue.map((document) => document.id) : [];
    syncHeaderQuality();
  }

  async function approveOne(id: string, quality: SourceGrade): Promise<void> {
    await approveDocument(id, {
      license_confirmed: true,
      redistribution,
      source_quality: quality,
      note: note || undefined,
    });
  }

  async function approve(): Promise<void> {
    if (!detail) return;
    if (!licenseConfirmed) {
      error = tr('editorial.license_required');
      return;
    }
    if (!approvalQuality) {
      error = tr('editorial.quality_required');
      return;
    }
    busy = 'approve';
    error = '';
    notice = '';
    try {
      detail = await approveDocument(detail.id, {
        license_confirmed: true,
        redistribution,
        source_quality: approvalQuality,
        note: note || undefined,
      });
      notice = tr('editorial.approved_ok');
      approvalQuality = '';
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function approveSelected(): Promise<void> {
    if (!licenseConfirmed) {
      error = tr('editorial.license_required');
      return;
    }
    if (!batchQuality) {
      error = tr('editorial.quality_required');
      return;
    }
    busy = 'batch';
    error = '';
    notice = '';
    try {
      let approved = 0;
      for (const id of selectedIds) {
        try {
          await approveOne(id, batchQuality);
          approved += 1;
        } catch (cause) {
          error = cause instanceof ApiError ? cause.message : tr('common.error');
        }
      }
      selectedIds = [];
      batchQuality = '';
      syncHeaderQuality();
      notice = tr('editorial.approved_count', { count: approved });
      await loadQueue();
    } finally {
      busy = '';
    }
  }

  async function deleteSelected(): Promise<void> {
    if (!canDeleteSelected) return;
    if (allMatching) {
      await deleteAllMatching();
      return;
    }
    if (
      !window.confirm(
        tr('editorial.delete_selected_confirm', { count: deletableSelected.length }),
      )
    ) {
      return;
    }
    busy = 'delete-bulk';
    error = '';
    notice = '';
    try {
      const targets = deletableSelected.map((document) => document.id);
      const skipped = selectedIds.length - targets.length;
      let deleted = 0;
      const failed: string[] = [];
      for (const id of targets) {
        try {
          await deleteDocument(id);
          deleted += 1;
        } catch (cause) {
          failed.push(id);
          error = cause instanceof ApiError ? cause.message : tr('common.error');
        }
      }
      if (detail !== null && targets.includes(detail.id) && !failed.includes(detail.id)) {
        detail = null;
        content = '';
        duplicateTarget = null;
        duplicateTargetMissing = false;
      }
      // Keep the failures and the documents that cannot be deleted
      // (approved/indexed ones) selected so they can be withdrawn or retried.
      selectedIds = selectedIds.filter((id) => !targets.includes(id) || failed.includes(id));
      syncHeaderQuality();
      if (deleted > 0) {
        notice = tr('editorial.deleted_count', { count: deleted, skipped });
      }
      await loadQueue();
    } finally {
      busy = '';
    }
  }

  async function applyHeaderQuality(): Promise<void> {
    if (!canApplyQuality || headerQuality === '' || headerQuality === 'mixed') return;
    const quality = headerQuality;
    if (allMatching) {
      await applyQualityToMatching(quality);
      return;
    }
    busy = 'quality-bulk';
    error = '';
    notice = '';
    try {
      const result = await bulkUpdateDocumentQuality({
        document_ids: selectedIds,
        source_quality: quality,
        note: 'Editorial quality change',
      });
      const updated = result.results.filter((item) => !item.error).length;
      const skipped = result.results.filter((item) => item.error).length;
      notice = tr('editorial.quality_updated', { count: updated, skipped });
      selectedIds = [];
      syncHeaderQuality();
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  /** The active filters as a bulk-action body; the server treats a missing state as pending. */
  function matchingFilters(): ReviewQueueFiltersPayload {
    const payload: ReviewQueueFiltersPayload = {};
    if (filters.state) payload.state = filters.state;
    if (filters.q) payload.q = filters.q;
    if (filters.source_quality) payload.source_quality = filters.source_quality;
    if (filters.publisher) payload.publisher = filters.publisher;
    if (filters.language) payload.language = filters.language;
    if (filters.origin) payload.origin = filters.origin;
    return payload;
  }

  /**
   * Preview the filtered selection first, then apply the grade only to the count the
   * editor confirmed; a changed count comes back as a 409 selection_changed.
   */
  async function applyQualityToMatching(quality: SourceGrade): Promise<void> {
    const selection = matchingFilters();
    busy = 'quality-bulk';
    error = '';
    notice = '';
    try {
      const preview = await bulkUpdateDocumentQuality({
        filters: selection,
        source_quality: quality,
        note: 'Editorial quality change',
        dry_run: true,
      });
      if (preview.eligible === 0) {
        notice = tr('editorial.quality_all_none', { matched: preview.matched });
        return;
      }
      if (
        !window.confirm(
          tr('editorial.quality_all_confirm', {
            quality,
            eligible: preview.eligible,
            matched: preview.matched,
            skipped: preview.skipped,
          }),
        )
      ) {
        return;
      }
      const result = await bulkUpdateDocumentQuality({
        filters: selection,
        source_quality: quality,
        note: 'Editorial quality change',
        expected_count: preview.eligible,
      });
      notice = tr('editorial.quality_updated', {
        count: result.changed,
        skipped: result.skipped,
      });
      allMatching = false;
      selectedIds = [];
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function deleteAllMatching(): Promise<void> {
    const selection = matchingFilters();
    busy = 'delete-bulk';
    error = '';
    notice = '';
    try {
      const preview = await bulkDeleteDocuments({ filters: selection, dry_run: true });
      if (preview.eligible === 0) {
        notice = tr('editorial.delete_all_none', {
          matched: preview.matched,
          skipped: preview.skipped,
        });
        return;
      }
      if (
        !window.confirm(
          tr('editorial.delete_all_confirm', {
            eligible: preview.eligible,
            matched: preview.matched,
            skipped: preview.skipped,
          }),
        )
      ) {
        return;
      }
      const result = await bulkDeleteDocuments({
        filters: selection,
        expected_count: preview.eligible,
      });
      notice = tr('editorial.deleted_count', {
        count: result.deleted,
        skipped: result.skipped,
      });
      allMatching = false;
      selectedIds = [];
      detail = null;
      content = '';
      duplicateTarget = null;
      duplicateTargetMissing = false;
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function saveRowQuality(document: DocumentInfo, grade: SourceGrade): Promise<void> {
    busy = document.id;
    error = '';
    notice = '';
    try {
      const updated = await updateDocumentQuality(document.id, {
        source_quality: grade,
        note: 'Editorial quality change',
      });
      queue = queue.map((item) => (item.id === updated.id ? updated : item));
      if (detail?.id === updated.id) detail = updated;
      syncHeaderQuality();
      notice = tr('editorial.quality_saved');
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
      await loadQueue();
    } finally {
      busy = '';
    }
  }

  async function reparse(): Promise<void> {
    if (!detail) return;
    busy = 'reparse';
    error = '';
    notice = '';
    try {
      detail = await reparseDocument(detail.id);
      content = await getDocumentContent(detail.id);
      notice = tr('editorial.reparsed_ok');
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function reject(): Promise<void> {
    if (!detail || !rejectReason.trim()) return;
    busy = 'reject';
    error = '';
    try {
      detail = await rejectDocument(detail.id, rejectReason.trim());
      notice = tr('editorial.rejected_ok');
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function withdraw(): Promise<void> {
    if (!detail || !withdrawReason.trim()) return;
    busy = 'withdraw';
    error = '';
    try {
      detail = await withdrawDocument(detail.id, withdrawReason.trim());
      notice = tr('editorial.withdrawn_ok');
      await loadQueue();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function saveFigure(figureId: string): Promise<void> {
    if (!detail) return;
    busy = figureId;
    error = '';
    try {
      detail = await updateFigure(detail.id, figureId, figureDraft[figureId] ?? '');
      notice = tr('editorial.figure_saved');
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function setContradictionState(
    entry: EditorContradiction,
    state: string,
  ): Promise<void> {
    busy = entry.id;
    try {
      await updateContradiction(entry.id, state);
      await loadContradictions();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function setGapState(entry: EditorGap, state: string): Promise<void> {
    busy = entry.id;
    try {
      await updateGap(entry.id, state);
      await loadGaps();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  async function recheck(entry: EditorGap): Promise<void> {
    busy = entry.id;
    try {
      const result = await recheckGap(entry.id, 5);
      notice = tr('editorial.recheck_sent', {
        count: result.jobs.length,
        skipped: result.skipped_budget,
      });
      await loadGaps();
    } catch (cause) {
      error = cause instanceof ApiError ? cause.message : tr('common.error');
    } finally {
      busy = '';
    }
  }

  function stateLabel(state: string): string {
    const key = `editorial.state_${state}`;
    const label = tr(key);
    return label === key ? state : label;
  }
</script>

<svelte:head><title>{tr('editorial.title')} · Fact Spreader</title></svelte:head>

<h1>{tr('editorial.title')}</h1>
<p class="intro">{tr('editorial.intro')}</p>

{#if canReview && blockedPeers.length > 0}
  <p class="notice" role="status">
    {tr('editorial.peer_blocked_alert', {
      peers: blockedPeers.map((peer) => peer.name || peer.instance_id).join(', '),
    })}
  </p>
{/if}

{#if !$session}
  <!-- The sign-in overlay covers this page; a signed-out visitor has no editorial role to
       report, so the queue area stays neutral instead of claiming a missing permission. -->
  <p class="notice">{tr('common.loading')}</p>
{:else if !canReview}
  <p class="notice" role="alert">{tr('editorial.forbidden')}</p>
{:else}
  <div class="tabs" role="tablist" aria-label={tr('editorial.title')}>
    <button type="button" role="tab" aria-selected={tab === 'queue'} onclick={() => (tab = 'queue')}
      >{tr('editorial.tab_queue')}</button
    >
    <button
      type="button"
      role="tab"
      aria-selected={tab === 'contradictions'}
      onclick={() => (tab = 'contradictions')}
      >{tr('editorial.tab_contradictions')} <span class="count">{contradictions.length}</span></button
    >
    <button
      type="button"
      role="tab"
      aria-selected={tab === 'gaps'}
      onclick={() => (tab = 'gaps')}
      >{tr('editorial.tab_gaps')} <span class="count">{gaps.length}</span></button
    >
  </div>

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if notice}<p class="ok" role="status">{notice}</p>{/if}

  {#if tab === 'queue'}
    <section class="counts" aria-label={tr('editorial.counts')}>
      {#each ['ready', 'warnings', 'duplicates', 'approved', 'indexed'] as key}
        <button
          type="button"
          class="count-card"
          aria-pressed={filters.state === COUNT_FILTERS[key]}
          onclick={() => applyCountFilter(key)}
        >
          <span class="count-value">{counts[key] ?? 0}</span>
          <span>{tr(`editorial.count_${key}`)}</span>
        </button>
      {/each}
    </section>

    {#if approvedCohort > 0 || abortedIndexing.length > 0 || failedCount > 0}
      <section class="index-progress" aria-label={tr('editorial.progress_title')}>
        {#if approvedCohort > 0}
          <div class="progress-head">
            <span>{tr('editorial.progress_title')}</span>
            <strong>{progressPercent}%</strong>
          </div>
          <progress
            value={counts.indexed ?? 0}
            max={approvedCohort}
            aria-label={tr('editorial.progress_title')}
          ></progress>
          {#if indexingPending > 0}
            <p class="progress-summary">
              {tr('editorial.progress_summary', {
                indexed: counts.indexed ?? 0,
                total: approvedCohort,
                running: activeIndexing.length,
                waiting: counts.approved ?? 0,
              })}
            </p>
          {:else}
            <p class="progress-summary">
              {tr('editorial.progress_complete', { total: approvedCohort })}
            </p>
          {/if}
        {/if}
        {#if activeIndexing.length > 0}
          <div class="indexing-now">
            <span class="muted small">{tr('editorial.indexing_now')}</span>
            <ul class="indexing-list">
              {#each activeIndexing as item}
                <li>
                  <button type="button" class="link-button" onclick={() => openIndexDocument(item)}
                    >{item.title}</button
                  >
                </li>
              {/each}
            </ul>
          </div>
        {/if}
        {#if abortedIndexing.length > 0}
          <div class="aborted">
            <span class="muted small"
              >{tr('editorial.aborted_title')} ({abortedIndexing.length})</span
            >
            <ul class="indexing-list">
              {#each abortedIndexing as item}
                <li class="aborted-item">
                  <div class="aborted-copy">
                    <button type="button" class="link-button" onclick={() => openIndexDocument(item)}
                      >{item.title}</button
                    >
                    <span class="muted small"
                      >{indexJobReason(item)}{#if item.job_id}
                        · {tr('editorial.index_attempts', { count: item.attempts })}{/if}</span
                    >
                    {#if indexJobError(item)}
                      <span class="warn small">{indexJobError(item)}</span>
                    {/if}
                  </div>
                  <button
                    type="button"
                    class="ghost restart-button"
                    disabled={busy === `restart:${item.document_id}`}
                    onclick={() => restartIndex(item)}
                    >{busy === `restart:${item.document_id}`
                      ? tr('editorial.restarting')
                      : tr('editorial.restart_index')}</button
                  >
                </li>
              {/each}
            </ul>
          </div>
        {/if}
        {#if failedCount > 0}
          <p class="warn small">
            {tr('editorial.progress_failed', { count: failedCount })}
            <button
              type="button"
              class="link-button"
              onclick={() => {
                filters.state = 'failed';
                loadQueue();
              }}>{tr('editorial.progress_show_failed')}</button
            >
          </p>
        {/if}
      </section>
    {/if}

    <form
      class="filters"
      onsubmit={(event) => {
        event.preventDefault();
        loadQueue();
      }}
    >
      <label class="search">
        <span>{tr('editorial.search')}</span>
        <input type="search" bind:value={filters.q} placeholder={tr('editorial.search_placeholder')} />
      </label>
      <label>
        <span>{tr('editorial.filter')}</span>
        <select bind:value={filters.state} onchange={loadQueue}>
          <option value="">{tr('editorial.filter_pending')}</option>
          <option value="all">{tr('editorial.filter_all')}</option>
          <option value="ready">{tr('editorial.filter_ready')}</option>
          <option value="warning">{tr('editorial.filter_warnings')}</option>
          <option value="duplicate">{tr('editorial.filter_duplicates')}</option>
          <option value="approved">{tr('editorial.filter_approved')}</option>
          <option value="indexing">{tr('editorial.filter_indexing')}</option>
          <option value="indexed">{tr('editorial.filter_indexed')}</option>
          <option value="failed">{tr('editorial.filter_failed')}</option>
          <option value="rejected">{tr('editorial.filter_rejected')}</option>
          <option value="withdrawn">{tr('editorial.filter_withdrawn')}</option>
        </select>
      </label>
      <label>
        <span>{tr('editorial.source_quality')}</span>
        <select bind:value={filters.source_quality} onchange={loadQueue}>
          <option value="">{tr('editorial.filter_any')}</option>
          {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
        </select>
      </label>
      <label>
        <span>{tr('editorial.publisher')}</span>
        <input type="text" bind:value={filters.publisher} />
      </label>
      <label>
        <span>{tr('editorial.language')}</span>
        <select bind:value={filters.language} onchange={loadQueue}>
          <option value="">{tr('editorial.filter_any')}</option>
          {#each ['en', 'de', 'fr', 'es'] as code}<option value={code}>{code}</option>{/each}
        </select>
      </label>
      <label>
        <span>{tr('editorial.origin')}</span>
        <select bind:value={filters.origin} onchange={loadQueue}>
          <option value="">{tr('editorial.origin_all')}</option>
          <option value="local">{tr('editorial.origin_local')}</option>
          <option value="imported">{tr('editorial.origin_imported')}</option>
        </select>
      </label>
      <button type="submit" class="ghost">{tr('editorial.search')}</button>
    </form>

    <div class="split">
      <section class="list" aria-label={tr('editorial.queue')}>
        <div class="approve-controls">
          <label class="confirm">
            <input type="checkbox" bind:checked={licenseConfirmed} />
            <span>{tr('editorial.license_confirm')}</span>
          </label>
          <label class="redistribution">
            <span>{tr('editorial.redistribution')}</span>
            <select bind:value={redistribution}>
              <option value="metadata_only">{tr('editorial.redistribution_metadata')}</option>
              <option value="excerpts_only">{tr('editorial.redistribution_excerpts')}</option>
              <option value="full_text">{tr('editorial.redistribution_full_text')}</option>
            </select>
          </label>
          <label class="approval-quality">
            <span>{tr('editorial.source_quality')}</span>
            <select bind:value={batchQuality}>
              <option value="">{tr('editorial.quality_choose')}</option>
              {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
            </select>
          </label>
          <button
            type="button"
            onclick={approveSelected}
            disabled={allMatching || !approvableSelected || !batchQuality || busy === 'batch'}
            >{tr('editorial.approve_selected')} <span class="badge">{selectedIds.length}</span></button
          >
        </div>
        {#if allMatching}
          <p class="muted small">{tr('editorial.approve_page_only')}</p>
        {/if}
        <div class="list-head">
          <label class="select-all">
            <input
              type="checkbox"
              checked={allMatching || allVisibleSelected}
              onchange={toggleAll}
            />
            <span>{tr('editorial.select_all')}</span>
          </label>
          <span class="selected-count badge">{selectionCount} {tr('editorial.selected')}</span>
          <button
            type="button"
            class="danger"
            onclick={deleteSelected}
            disabled={!canDeleteSelected}
            >{tr('editorial.delete_selected')}
            <span class="badge">{allMatching ? selectionCount : deletableSelected.length}</span
            ></button
          >
          <div class="bulk-quality">
            <label>
              <span>{tr('editorial.source_quality')}</span>
              <select bind:value={headerQuality} disabled={selectionCount === 0}>
                <option value="">—</option>
                {#if headerQuality === 'mixed'}
                  <option value="mixed" disabled>{tr('editorial.quality_mixed')}</option>
                {/if}
                {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
              </select>
            </label>
            <button
              type="button"
              class="ghost"
              onclick={applyHeaderQuality}
              disabled={!canApplyQuality || busy === 'quality-bulk'}
              >{tr('editorial.quality_apply')}</button
            >
          </div>
        </div>
        {#if hasMore}
          <p class="muted small queue-total">
            {tr('editorial.showing_of_total', { shown: queue.length, total: queueTotal })}
          </p>
        {/if}
        {#if allMatching}
          <div class="selection-banner" role="status">
            <span>{tr('editorial.all_matching_selected', { count: queueTotal })}</span>
            <button type="button" class="ghost restart-button" onclick={clearSelection}
              >{tr('editorial.clear_selection')}</button
            >
          </div>
        {:else if pageSelectionBanner}
          <div class="selection-banner" role="status">
            <span>{tr('editorial.all_page_selected', { count: queue.length })}</span>
            <button type="button" class="ghost restart-button" onclick={selectAllMatching}
              >{tr('editorial.select_all_matching', { count: queueTotal })}</button
            >
          </div>
        {/if}
        {#if selectedIds.length > 0 && !qualityEligible}
          <p class="muted small">{tr('editorial.quality_only_approved')}</p>
        {/if}
        {#if selectedIds.length > 0 && deletableSelected.length === 0}
          <p class="muted small">{tr('editorial.delete_selected_hint')}</p>
        {/if}
        <div class="queue-wrap">
        <div
          class="queue-scroll"
          bind:this={queueScrollEl}
          onscroll={updateQueueScrollHints}
        >
        {#if queue.length === 0}
          <p class="muted">{tr('editorial.empty')}</p>
        {/if}
        <ul>
          {#each queue as document}
            <li class:active={detail?.id === document.id}>
              <input
                type="checkbox"
                checked={allMatching || selectedIds.includes(document.id)}
                disabled={allMatching}
                aria-label={`${tr('editorial.select')} ${document.title}`}
                onchange={() => toggle(document)}
              />
              <button type="button" class="entry" onclick={() => selectDocument(document)}>
                <span class="title">{document.title}</span>
                <span class="meta"
                  >{document.publisher} · {stateLabel(document.state)}
                  {#if (document.warnings?.length ?? 0) > 0}
                    · <span class="warn">{document.warnings?.length} {tr('editorial.warnings')}</span>
                  {/if}
                  {#if document.via_instance_id}
                    · <span class="imported"
                      >{tr('editorial.imported_from', { peer: peerLabel(document) })}</span
                    >
                  {/if}
                  {#if document.approval_preselected}
                    · <span class="preselect">{tr('editorial.preselected')}</span>
                  {/if}
                </span>
              </button>
              {#if ['approved', 'indexing', 'indexed'].includes(document.state)}
                <select
                  class="row-quality"
                  value={document.source_quality}
                  aria-label={`${tr('editorial.source_quality')} ${document.title}`}
                  disabled={busy === document.id}
                  onchange={(event) => saveRowQuality(document, event.currentTarget.value as SourceGrade)}
                >
                  {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                </select>
              {:else}
                <span class="quality-readonly" title={tr('editorial.quality_at_approval')}
                  >{document.source_quality}</span
                >
              {/if}
            </li>
          {/each}
        </ul>
        </div>
        <span class="queue-fade top" class:hidden={queueAtTop} aria-hidden="true"></span>
        <span class="queue-fade bottom" class:hidden={queueAtBottom} aria-hidden="true"></span>
        </div>
      </section>
      <section id="editorial-detail" class="detail" aria-label={tr('editorial.detail')}>
        {#if !detail}
          <p class="muted">{tr('editorial.select_hint')}</p>
        {:else}
          <header>
            <h2>{detail.title}</h2>
            <p class="meta">
              {detail.publisher} · {stateLabel(detail.state)} · {tr('editorial.version')} {detail.version}
            </p>
          </header>

          {#if detail.duplicate_of}
            <div class="duplicate">
              <h3>{tr('editorial.duplicate_title')}</h3>
              <p class="meta">{tr('editorial.duplicate_hint')}</p>
              {#if duplicateTarget}
                <p>
                  {duplicateTarget.title} · {duplicateTarget.publisher} ·
                  {stateLabel(duplicateTarget.state)}
                </p>
              {:else if duplicateTargetMissing}
                <p class="muted">
                  {tr('editorial.duplicate_missing', { id: detail.duplicate_of })}
                </p>
              {:else}
                <p class="muted">{detail.duplicate_of}</p>
              {/if}
              <div class="duplicate-actions">
                {#if duplicateTarget}
                  <button type="button" class="ghost" onclick={openDuplicate}
                    >{tr('editorial.duplicate_open')}</button
                  >
                {/if}
                {#if canDelete}
                  <button
                    type="button"
                    class="danger"
                    onclick={removeDocument}
                    disabled={busy === 'delete'}
                    >{tr('editorial.delete_duplicate')}</button
                  >
                {/if}
              </div>
            </div>
          {/if}

          <dl>
            <dt>{tr('editorial.language')}</dt><dd>{detail.language}</dd>
            <dt>{tr('editorial.license')}</dt><dd>{detail.license ?? '—'}</dd>
            <dt>{tr('editorial.source_url')}</dt>
            <dd>
              {#if safeHttpUrl(detail.url)}
                <a href={safeHttpUrl(detail.url) ?? undefined} rel="noreferrer noopener" target="_blank"
                  >{detail.url}</a
                >
              {:else}
                —
              {/if}
            </dd>
            <dt>{tr('editorial.source_quality')}</dt><dd>{detail.source_quality}</dd>
            <dt>{tr('editorial.submitted_by')}</dt><dd>{detail.submitted_by ?? '—'}</dd>
            <dt>{tr('editorial.state')}</dt><dd>{stateLabel(detail.state)}</dd>
            {#if detail.via_instance_id}
              <dt>{tr('editorial.origin')}</dt>
              <dd>{peerLabel(detail)} · <code>{detail.origin_instance_id}</code></dd>
              <dt>{tr('editorial.declared_grade')}</dt>
              <dd>
                {basisValue(detail, 'declared_grade')} · {tr('editorial.effective_grade')}:
                {detail.source_quality}
              </dd>
              <dt>{tr('editorial.peer_approved')}</dt>
              <dd>
                {detail.peer_approved_at
                  ? new Date(detail.peer_approved_at).toLocaleString()
                  : '—'}
              </dd>
              <dt>{tr('editorial.peer_policy')}</dt>
              <dd>{peerMode(detail) ? tr(`federation.mode_${peerMode(detail)}`) : '—'}</dd>
            {/if}
            {#if detail.extraction}
              <dt>{tr('editorial.extraction')}</dt>
              <dd>
                {detail.extraction.engine}
                {#if detail.extraction.version} {detail.extraction.version}{/if}
                {#if detail.extraction.fallback} · {tr('editorial.extraction_fallback')}{/if}
                {#if (detail.extraction.recovered_blocks ?? 0) > 0}
                  · {detail.extraction.recovered_blocks}
                  {tr('editorial.extraction_recovered')}
                {/if}
              </dd>
            {/if}
          </dl>

          {#if (detail.warnings?.length ?? 0) > 0}
            <div class="warnings" role="status">
              <h3>{tr('editorial.warnings')}</h3>
              <ul>
                {#each detail.warnings ?? [] as warning}
                  <li><strong>{warningLabel(tr, warning.code)}</strong> {warning.message}</li>
                {/each}
              </ul>
            </div>
          {/if}

          {#if (detail.figures?.length ?? 0) > 0}
            <div class="figures">
              <h3>{tr('editorial.figures')}</h3>
              {#each detail.figures ?? [] as figure}
                <div class="figure">
                  <p class="meta">
                    {tr('editorial.figure')} {figure.number ?? figure.id}
                    {#if figure.editor_checked}
                      · <span class="preselect">{tr('editorial.figure_checked')}</span>
                    {/if}
                  </p>
                  {#if figure.caption}<p>{figure.caption}</p>{/if}
                  <label>
                    <span>{tr('editorial.figure_description')}</span>
                    <textarea rows="3" bind:value={figureDraft[figure.id]}></textarea>
                  </label>
                  <button
                    type="button"
                    class="ghost"
                    onclick={() => saveFigure(figure.id)}
                    disabled={busy === figure.id}
                    >{tr('editorial.save_figure')}</button
                  >
                </div>
              {/each}
            </div>
          {/if}

          {#if detail.peer_summary}
            <div class="peer-summary">
              <h3>{tr('editorial.peer_summary')}</h3>
              <p>{detail.peer_summary.text}</p>
              <p class="hint">{tr('editorial.peer_summary_hint')}</p>
            </div>
          {/if}

          <div class="content-block">
            <h3>{tr('editorial.content')}</h3>
            <pre>{content || '…'}</pre>
          </div>

          {#if ['ready', 'warning', 'parsed', 'withdrawn'].includes(detail.state)}
            <div class="actions">
              <button
                type="button"
                class="ghost"
                onclick={reparse}
                disabled={busy === 'reparse'}
              >
                {tr('editorial.reparse')}
              </button>
            </div>
          {/if}

          {#if ['ready', 'warning', 'parsed'].includes(detail.state)}
            <div class="actions">
              <label>
                <span>{tr('editorial.source_quality')}</span>
                <select bind:value={approvalQuality} required>
                  <option value="">{tr('editorial.quality_choose')}</option>
                  {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                </select>
              </label>
              <label>
                <span>{tr('editorial.note')}</span>
                <input type="text" bind:value={note} />
              </label>
              <button
                type="button"
                onclick={approve}
                disabled={busy === 'approve' || !licenseConfirmed || !approvalQuality}
              >
                {tr('editorial.approve')}
              </button>
            </div>
            <div class="actions">
              <label>
                <span>{tr('editorial.reason')}</span>
                <input type="text" bind:value={rejectReason} />
              </label>
              <button
                type="button"
                class="danger"
                onclick={reject}
                disabled={busy === 'reject' || !rejectReason.trim()}>{tr('editorial.reject')}</button
              >
            </div>
          {:else if ['approved', 'indexing', 'indexed'].includes(detail.state)}
            <div class="actions">
              <label>
                <span>{tr('editorial.reason')}</span>
                <input type="text" bind:value={withdrawReason} />
              </label>
              <button
                type="button"
                class="danger"
                onclick={withdraw}
                disabled={busy === 'withdraw' || !withdrawReason.trim()}
                >{tr('editorial.withdraw')}</button
              >
            </div>
          {/if}

          {#if canDelete && detail.state !== 'duplicate'}
            <div class="actions danger-zone">
              <p class="muted small">{tr('editorial.delete_hint')}</p>
              <button
                type="button"
                class="danger"
                onclick={removeDocument}
                disabled={busy === 'delete'}
              >
                {tr('editorial.delete_document')}
              </button>
            </div>
          {/if}
        {/if}
      </section>
    </div>
  {:else if tab === 'contradictions'}
    <p class="muted">{tr('editorial.contradictions_hint')}</p>
    {#if contradictions.length === 0}<p class="muted">{tr('editorial.contradictions_empty')}</p>{/if}
    <ul class="records">
      {#each contradictions as entry}
        <li>
          <p class="statement">{entry.statement_text}</p>
          <p class="meta">
            {stateLabel(entry.state)} · {entry.detected_at} · {tr('editorial.supporting')}:
            {entry.supporting.length} · {tr('editorial.refuting')}: {entry.refuting.length}
          </p>
          {#if entry.result_ids.length > 0}
            <p class="meta">{tr('editorial.results')}: {entry.result_ids.join(', ')}</p>
          {/if}
          {#if entry.state === 'open'}
            <div class="buttons">
              <button type="button" class="ghost" onclick={() => setContradictionState(entry, 'acknowledged')}
                >{tr('editorial.acknowledge')}</button
              >
              <button type="button" class="ghost" onclick={() => setContradictionState(entry, 'resolved')}
                >{tr('editorial.resolve')}</button
              >
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">{tr('editorial.gaps_hint')}</p>
    {#if gaps.length === 0}<p class="muted">{tr('editorial.gaps_empty')}</p>{/if}
    <ul class="records">
      {#each gaps as entry}
        <li>
          <p class="statement">{entry.query}</p>
          <p class="meta">
            {stateLabel(entry.state)} · {entry.language} · {tr('editorial.frequency')}: {entry.frequency}
            · {tr('editorial.last_seen')}: {entry.last_seen}
          </p>
          <p class="meta">{tr('editorial.topics')}: {entry.topics.join(', ') || '—'}</p>
          {#if entry.state === 'open'}
            <div class="buttons">
              <button type="button" class="ghost" onclick={() => recheck(entry)} disabled={busy === entry.id}
                >{tr('editorial.recheck')}</button
              >
              <button type="button" class="ghost" onclick={() => setGapState(entry, 'linked')}
                >{tr('editorial.link')}</button
              >
              <button type="button" class="ghost" onclick={() => setGapState(entry, 'dismissed')}
                >{tr('editorial.dismiss')}</button
              >
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
{/if}

<style>
  .intro {
    max-width: 60rem;
    color: var(--fs-muted);
  }
  .tabs {
    display: flex;
    gap: 0.4rem;
    margin: 1.2rem 0;
    flex-wrap: wrap;
  }
  .tabs button {
    padding: 0.45rem 0.9rem;
    border-radius: 999px;
    border: none;
    background: var(--fs-surface);
    color: var(--fs-text);
    box-shadow: var(--fs-shadow-soft);
    font: inherit;
    cursor: pointer;
  }
  .tabs button[aria-selected='true'] {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    font-weight: 700;
  }
  .count {
    font-size: 0.8rem;
    opacity: 0.8;
  }
  .counts {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(8rem, 1fr));
    gap: 0.6rem;
    margin-bottom: 1rem;
  }
  .count-card {
    appearance: none;
    border: none;
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 0.7rem 0.9rem;
    display: grid;
    gap: 0.15rem;
    font: inherit;
    font-size: 0.85rem;
    color: var(--fs-muted);
    text-align: left;
    cursor: pointer;
  }
  .count-card:hover {
    box-shadow: var(--fs-shadow);
  }
  .count-card[aria-pressed='true'] {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
    outline: 2px solid var(--fs-accent);
    outline-offset: 1px;
  }
  .count-card[aria-pressed='true'] .count-value {
    color: var(--fs-accent);
  }
  .count-value {
    font-size: 1.3rem;
    font-weight: 700;
    color: var(--fs-text);
  }
  .index-progress {
    display: grid;
    gap: 0.35rem;
    margin-bottom: 1rem;
    padding: 0.75rem 1rem;
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
  }
  .progress-head {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
    color: var(--fs-muted);
    font-size: 0.85rem;
  }
  .progress-head strong {
    color: var(--fs-text);
  }
  .index-progress progress {
    appearance: none;
    width: 100%;
    height: 0.55rem;
    border: none;
    border-radius: 999px;
    overflow: hidden;
    background: var(--fs-bg);
  }
  .index-progress progress::-webkit-progress-bar {
    background: var(--fs-bg);
  }
  .index-progress progress::-webkit-progress-value {
    background: var(--fs-accent);
  }
  .index-progress progress::-moz-progress-bar {
    background: var(--fs-accent);
  }
  .progress-summary {
    margin: 0;
    color: var(--fs-muted);
    font-size: 0.8rem;
  }
  .indexing-now {
    display: grid;
    gap: 0.2rem;
  }
  .indexing-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 0.15rem;
    font-size: 0.8rem;
  }
  .aborted {
    display: grid;
    gap: 0.35rem;
    padding-top: 0.35rem;
    border-top: 1px solid var(--fs-border);
  }
  .aborted .indexing-list {
    max-height: 14rem;
    overflow-y: auto;
  }
  .aborted-item {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 0.75rem;
    align-items: flex-start;
    justify-content: space-between;
  }
  .aborted-copy {
    display: grid;
    gap: 0.1rem;
    min-width: 0;
  }
  .restart-button {
    padding: 0.35rem 0.7rem;
    border: none;
    border-radius: 0.4rem;
    font-weight: 600;
    white-space: nowrap;
    cursor: pointer;
  }
  .link-button {
    border: none;
    background: none;
    padding: 0;
    color: var(--fs-accent);
    font: inherit;
    text-align: left;
    text-decoration: underline;
    text-underline-offset: 0.15em;
    cursor: pointer;
  }
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: 0.55rem 0.7rem;
    align-items: end;
    margin-bottom: 0.9rem;
  }
  .filters label {
    display: grid;
    gap: 0.25rem;
    flex: 1 1 9rem;
    min-width: 8rem;
    font-size: 0.78rem;
    color: var(--fs-muted);
  }
  .filters label.search {
    flex: 2 1 16rem;
  }
  .filters input,
  .filters select,
  .list-head select,
  .approve-controls select,
  .actions select,
  .row-quality {
    padding: 0.42rem 0.55rem;
    font: inherit;
    border-radius: 0.4rem;
    border: 1px solid var(--fs-border);
    background: var(--fs-surface);
    color: var(--fs-text);
  }
  .filters input,
  .filters select {
    box-sizing: border-box;
    width: 100%;
    height: 2.4rem;
    padding: 0 0.55rem;
    font-size: 0.9rem;
  }
  .filters input[type='search'] {
    min-width: 0;
  }
  .filters button {
    height: 2.4rem;
    padding: 0 1rem;
    border: none;
    border-radius: 0.5rem;
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  .split {
    display: grid;
    grid-template-columns: minmax(24rem, 32rem) minmax(0, 1fr);
    gap: 1rem;
    align-items: start;
  }
  @media (max-width: 900px) {
    .split {
      grid-template-columns: 1fr;
    }
  }
  .list,
  .detail {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1rem;
  }
  .list {
    display: flex;
    flex-direction: column;
    /* The document list scrolls inside its own box instead of growing the page. */
    max-height: min(78vh, 64rem);
  }
  .queue-wrap {
    position: relative;
    display: flex;
    flex-direction: column;
    flex: 1 1 auto;
    min-height: 0;
  }
  .queue-scroll {
    flex: 1 1 auto;
    overflow-y: auto;
    overscroll-behavior: contain;
    min-height: 0;
    padding-right: 0.25rem;
    /* A visible scrollbar, so the box reads as scrollable at a glance. */
    scrollbar-width: thin;
    scrollbar-color: color-mix(in srgb, var(--fs-border) 65%, transparent) transparent;
  }
  .queue-scroll::-webkit-scrollbar {
    width: 0.45rem;
  }
  .queue-scroll::-webkit-scrollbar-thumb {
    border-radius: 999px;
    background: color-mix(in srgb, var(--fs-border) 65%, transparent);
  }
  .queue-scroll::-webkit-scrollbar-track {
    background: transparent;
  }
  /* Fades at the edge that still has content beyond it. */
  .queue-fade {
    position: absolute;
    left: 0;
    right: 0;
    height: 2.25rem;
    pointer-events: none;
    transition: opacity 0.18s ease-in-out;
  }
  .queue-fade.top {
    top: 0;
    background: linear-gradient(to bottom, var(--fs-surface), transparent);
  }
  .queue-fade.bottom {
    bottom: 0;
    background: linear-gradient(to top, var(--fs-surface), transparent);
  }
  .queue-fade.hidden {
    opacity: 0;
  }
  .badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 1.5rem;
    padding: 0.05rem 0.4rem;
    border-radius: 999px;
    background: color-mix(in srgb, currentColor 18%, transparent);
    font-size: 0.78em;
    font-weight: 700;
    line-height: 1.4;
    white-space: nowrap;
  }
  .list-head {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem 0.6rem;
    align-items: center;
    padding-bottom: 0.55rem;
    margin-bottom: 0.55rem;
    border-bottom: 1px solid color-mix(in srgb, var(--fs-border) 45%, transparent);
  }
  .select-all {
    display: inline-flex;
    gap: 0.4rem;
    align-items: center;
    font-size: 0.83rem;
    font-weight: 600;
    cursor: pointer;
  }
  .queue-total {
    margin: 0 0 0.4rem;
  }
  .selection-banner {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem 0.75rem;
    align-items: center;
    justify-content: space-between;
    padding: 0.5rem 0.7rem;
    margin-bottom: 0.55rem;
    border-radius: 0.6rem;
    background: var(--fs-accent-soft);
    font-size: 0.83rem;
  }
  .selected-count {
    color: var(--fs-muted);
    font-size: 0.78rem;
  }
  .bulk-quality {
    display: flex;
    gap: 0.4rem;
    align-items: center;
    margin-left: auto;
  }
  .bulk-quality label {
    display: inline-flex;
    gap: 0.4rem;
    align-items: center;
    font-size: 0.78rem;
    color: var(--fs-muted);
  }
  .bulk-quality select {
    min-width: 5.5rem;
    height: 2.4rem;
  }
  .bulk-quality button {
    height: 2.4rem;
  }
  .approve-controls {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem 0.6rem;
    align-items: center;
    padding-bottom: 0.6rem;
    margin-bottom: 0.4rem;
  }
  .approve-controls .confirm,
  .approve-controls .redistribution {
    margin-bottom: 0;
    min-height: 2.4rem;
  }
  .approve-controls .redistribution {
    justify-content: flex-start;
  }
  .approval-quality {
    display: inline-flex;
    gap: 0.4rem;
    align-items: center;
    min-height: 2.4rem;
    font-size: 0.78rem;
    color: var(--fs-muted);
  }
  .approve-controls .approval-quality select {
    min-width: 7rem;
    height: 2.4rem;
  }
  .approve-controls button,
  .list-head button {
    height: 2.4rem;
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
  }
  .list ul,
  .records {
    list-style: none;
    padding: 0;
    margin: 0;
    display: grid;
    gap: 0.5rem;
  }
  .list li {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: 0.5rem;
    align-items: center;
    border-radius: 0.6rem;
    padding: 0.5rem;
  }
  .list li.active {
    background: var(--fs-accent-soft);
  }
  .entry {
    background: none;
    border: none;
    padding: 0;
    min-width: 0;
    text-align: left;
    font: inherit;
    color: var(--fs-text);
    cursor: pointer;
    display: grid;
    gap: 0.2rem;
  }
  .title,
  .meta {
    overflow-wrap: anywhere;
  }
  .row-quality {
    width: 4.1rem;
  }
  .quality-readonly {
    min-width: 2.2rem;
    text-align: right;
    color: var(--fs-muted);
    font-size: 0.82rem;
    font-weight: 600;
  }
  .small {
    font-size: 0.8rem;
    margin: 0 0 0.4rem;
  }
  .title {
    font-weight: 600;
  }
  .meta {
    color: var(--fs-muted);
    font-size: 0.82rem;
  }
  .warn {
    color: var(--fs-false);
  }
  .preselect {
    color: var(--fs-accent);
    font-weight: 600;
  }
  .imported {
    color: var(--fs-accent);
    font-weight: 600;
  }
  .peer-summary {
    background: var(--fs-accent-soft);
    border-radius: 0.6rem;
    padding: 0.6rem 0.8rem;
    margin: 0.8rem 0;
  }
  .peer-summary h3 {
    margin: 0 0 0.3rem;
    font-size: 0.95rem;
  }
  .peer-summary p {
    margin: 0.2rem 0;
  }
  .detail header h2 {
    margin: 0 0 0.2rem;
  }
  dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: 0.3rem 1rem;
    font-size: 0.9rem;
  }
  dt {
    color: var(--fs-muted);
  }
  dd {
    margin: 0;
  }
  .warnings {
    background: var(--fs-warning-soft, #fdf6e3);
    border-radius: 0.6rem;
    padding: 0.6rem 0.8rem;
    margin: 0.8rem 0;
    color: var(--fs-text);
  }
  .duplicate {
    background: var(--fs-accent-soft);
    border-radius: 0.6rem;
    padding: 0.6rem 0.8rem;
    margin: 0.8rem 0;
    display: grid;
    gap: 0.35rem;
    justify-items: start;
  }
  .duplicate h3 {
    margin: 0;
    font-size: 0.95rem;
  }
  .duplicate p {
    margin: 0;
  }
  .duplicate-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .danger-zone {
    border-top: 1px solid var(--fs-border);
    padding-top: 0.8rem;
  }
  .figures,
  .content-block {
    margin-top: 1rem;
  }
  .figure {
    display: grid;
    gap: 0.4rem;
    background: var(--fs-bg);
    border-radius: 0.6rem;
    padding: 0.7rem;
    margin-bottom: 0.6rem;
  }
  .figure textarea {
    width: 100%;
    font: inherit;
    padding: 0.5rem;
    border-radius: 0.4rem;
    border: 1px solid var(--fs-border);
    background: var(--fs-surface);
    color: var(--fs-text);
  }
  .content-block pre {
    max-height: 24rem;
    overflow: auto;
    white-space: pre-wrap;
    background: var(--fs-bg);
    border-radius: 0.6rem;
    padding: 0.8rem;
    font-size: 0.85rem;
  }
  .actions {
    display: grid;
    gap: 0.4rem;
    margin-top: 0.9rem;
  }
  .actions input,
  .actions select,
  .redistribution select {
    width: 100%;
    padding: 0.5rem;
    font: inherit;
    border-radius: 0.4rem;
    border: 1px solid var(--fs-border);
    background: var(--fs-surface);
    color: var(--fs-text);
  }
  button {
    font: inherit;
  }
  .actions button,
  .duplicate-actions button,
  .list-head button,
  .approve-controls button {
    justify-self: start;
    box-sizing: border-box;
    height: 2.4rem;
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0 0.9rem;
    border-radius: 0.5rem;
    border: none;
    background: var(--fs-accent);
    color: var(--fs-accent-contrast);
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  button.ghost {
    background: var(--fs-accent-soft);
    color: var(--fs-accent);
  }
  button.danger {
    background: var(--fs-false);
    color: #fff;
  }
  .confirm,
  .redistribution {
    display: flex;
    gap: 0.45rem;
    align-items: center;
    font-size: 0.85rem;
    margin-bottom: 0.5rem;
  }
  .redistribution {
    justify-content: space-between;
  }
  .redistribution select {
    width: auto;
  }
  .records li {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 0.9rem 1rem;
  }
  .statement {
    font-weight: 600;
    margin: 0 0 0.25rem;
  }
  .buttons {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin-top: 0.5rem;
  }
  .buttons button {
    padding: 0.4rem 0.8rem;
    border-radius: 0.5rem;
    border: none;
    font-weight: 600;
    cursor: pointer;
  }
  .error {
    color: var(--fs-false);
  }
  .ok {
    color: var(--fs-true);
  }
  .muted {
    color: var(--fs-muted);
  }
  .notice {
    background: var(--fs-surface);
    border-radius: var(--fs-radius);
    box-shadow: var(--fs-shadow-soft);
    padding: 1rem;
  }
</style>
