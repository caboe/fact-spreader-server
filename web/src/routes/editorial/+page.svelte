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
  import { confirmAction, notify } from '$lib/ui';

  const tr = $derived($t);
  type Tab = 'queue' | 'contradictions' | 'gaps';

  let tab = $state<Tab>('queue');
  let filtersOpen = $state(false);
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
    warning_code: '',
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
  /** Stored document-warning codes offered by the editorial warning-type filter. */
  const DOCUMENT_WARNING_CODES = [
    'duplicate_suspected',
    'federation_auto_refused',
    'federation_content_mismatch',
    'federation_content_too_large',
    'federation_excerpt_fallback',
    'federation_no_content',
    'federation_version_conflict',
    'injection_suspected',
    'license_missing',
    'low_source_grade',
    'ocr_transcription',
    'parse_warning',
    'retry_unavailable',
    'summary_consistency_failed',
    'summary_unavailable',
    'unsupported_language',
    'zip_sanitized',
  ];
  const warningTypeOptions = $derived(
    [...DOCUMENT_WARNING_CODES].sort((left, right) =>
      warningLabel(tr, left).localeCompare(warningLabel(tr, right)),
    ),
  );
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

  function fail(cause: unknown, fallbackKey = 'common.error'): void {
    notify(cause instanceof ApiError ? cause.message : tr(fallbackKey), 'danger');
  }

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
      await selectDocument(await getDocument(item.document_id), { scroll: true });
    } catch (cause) {
      fail(cause);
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
    try {
      const updated = await restartDocumentIndex(item.document_id);
      if (detail?.id === updated.id) detail = updated;
      notify(tr('editorial.restart_ok'), 'success');
      await loadQueue();
      await loadProgress();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function applyCountFilter(key: string): Promise<void> {
    const state = COUNT_FILTERS[key];
    if (!state) return;
    filters.state = state;
    filters.warning_code = '';
    await loadQueue();
  }

  async function loadQueue(): Promise<void> {
    // Every state-switch entry point funnels through here; never keep a hidden code filter.
    if (filters.state !== 'warning') filters.warning_code = '';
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
      fail(cause);
    }
  }

  function resetFilters(): void {
    filters = {
      state: '',
      warning_code: '',
      q: '',
      source_quality: '',
      publisher: '',
      language: '',
      origin: '',
    };
    void loadQueue();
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

  /** The review workspace is stacked below the list below 64 rem, so switching documents must bring the panel into view. */
  function revealDetail(): void {
    if (!window.matchMedia('(max-width: 63.999rem)').matches) return;
    scrollDetailIntoView();
  }

  async function selectDocument(
    document: DocumentInfo,
    options: { scroll?: boolean } = {},
  ): Promise<void> {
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
      if (options.scroll) revealDetail();
    } catch (cause) {
      fail(cause);
    }
  }

  /** Open a document by id, e.g. the target of a batch's "open duplicate" link. */
  async function openDocumentById(id: string): Promise<void> {
    try {
      await selectDocument(await getDocument(id), { scroll: true });
    } catch (cause) {
      fail(cause);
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
    await selectDocument(duplicateTarget, { scroll: true });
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
    const confirmed = await confirmAction({
      title: tr('editorial.delete_title'),
      message: tr('editorial.delete_confirm', { title: detail.title }),
      confirmLabel: tr('common.delete'),
      danger: true,
    });
    if (!confirmed) return;
    busy = 'delete';
    try {
      await deleteDocument(detail.id);
      detail = null;
      content = '';
      duplicateTarget = null;
      duplicateTargetMissing = false;
      notify(tr('editorial.deleted_ok'), 'success');
      await loadQueue();
    } catch (cause) {
      fail(cause);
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
      notify(tr('editorial.license_required'), 'danger');
      return;
    }
    if (!approvalQuality) {
      notify(tr('editorial.quality_required'), 'danger');
      return;
    }
    busy = 'approve';
    try {
      detail = await approveDocument(detail.id, {
        license_confirmed: true,
        redistribution,
        source_quality: approvalQuality,
        note: note || undefined,
      });
      notify(tr('editorial.approved_ok'), 'success');
      approvalQuality = '';
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function approveSelected(): Promise<void> {
    if (!licenseConfirmed) {
      notify(tr('editorial.license_required'), 'danger');
      return;
    }
    if (!batchQuality) {
      notify(tr('editorial.quality_required'), 'danger');
      return;
    }
    busy = 'batch';
    try {
      let approved = 0;
      for (const id of selectedIds) {
        try {
          await approveOne(id, batchQuality);
          approved += 1;
        } catch (cause) {
          fail(cause);
        }
      }
      selectedIds = [];
      batchQuality = '';
      syncHeaderQuality();
      notify(tr('editorial.approved_count', { count: approved }), 'success');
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
    const confirmed = await confirmAction({
      title: tr('editorial.delete_selected_title'),
      message: tr('editorial.delete_selected_confirm', { count: deletableSelected.length }),
      confirmLabel: tr('common.delete'),
      danger: true,
    });
    if (!confirmed) return;
    busy = 'delete-bulk';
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
          fail(cause);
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
        notify(tr('editorial.deleted_count', { count: deleted, skipped }), 'success');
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
    try {
      const result = await bulkUpdateDocumentQuality({
        document_ids: selectedIds,
        source_quality: quality,
        note: 'Editorial quality change',
      });
      const updated = result.results.filter((item) => !item.error).length;
      const skipped = result.results.filter((item) => item.error).length;
      notify(tr('editorial.quality_updated', { count: updated, skipped }), 'success');
      selectedIds = [];
      syncHeaderQuality();
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  /** The active filters as a bulk-action body; the server treats a missing state as pending. */
  function matchingFilters(): ReviewQueueFiltersPayload {
    const payload: ReviewQueueFiltersPayload = {};
    if (filters.state) payload.state = filters.state;
    if (filters.state === 'warning' && filters.warning_code) {
      payload.warning_code = filters.warning_code;
    }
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
    try {
      const preview = await bulkUpdateDocumentQuality({
        filters: selection,
        source_quality: quality,
        note: 'Editorial quality change',
        dry_run: true,
      });
      if (preview.eligible === 0) {
        notify(tr('editorial.quality_all_none', { matched: preview.matched }));
        return;
      }
      const confirmed = await confirmAction({
        title: tr('editorial.quality_all_title'),
        message: tr('editorial.quality_all_confirm', {
          quality,
          eligible: preview.eligible,
          matched: preview.matched,
          skipped: preview.skipped,
        }),
        confirmLabel: tr('editorial.quality_apply'),
      });
      if (!confirmed) return;
      const result = await bulkUpdateDocumentQuality({
        filters: selection,
        source_quality: quality,
        note: 'Editorial quality change',
        expected_count: preview.eligible,
      });
      notify(
        tr('editorial.quality_updated', {
          count: result.changed,
          skipped: result.skipped,
        }),
        'success',
      );
      allMatching = false;
      selectedIds = [];
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function deleteAllMatching(): Promise<void> {
    const selection = matchingFilters();
    busy = 'delete-bulk';
    try {
      const preview = await bulkDeleteDocuments({ filters: selection, dry_run: true });
      if (preview.eligible === 0) {
        notify(
          tr('editorial.delete_all_none', {
            matched: preview.matched,
            skipped: preview.skipped,
          }),
        );
        return;
      }
      const confirmed = await confirmAction({
        title: tr('editorial.delete_selected_title'),
        message: tr('editorial.delete_all_confirm', {
          eligible: preview.eligible,
          matched: preview.matched,
          skipped: preview.skipped,
        }),
        confirmLabel: tr('common.delete'),
        danger: true,
      });
      if (!confirmed) return;
      const result = await bulkDeleteDocuments({
        filters: selection,
        expected_count: preview.eligible,
      });
      notify(
        tr('editorial.deleted_count', {
          count: result.deleted,
          skipped: result.skipped,
        }),
        'success',
      );
      allMatching = false;
      selectedIds = [];
      detail = null;
      content = '';
      duplicateTarget = null;
      duplicateTargetMissing = false;
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function saveRowQuality(document: DocumentInfo, grade: SourceGrade): Promise<void> {
    busy = document.id;
    try {
      const updated = await updateDocumentQuality(document.id, {
        source_quality: grade,
        note: 'Editorial quality change',
      });
      queue = queue.map((item) => (item.id === updated.id ? updated : item));
      if (detail?.id === updated.id) detail = updated;
      syncHeaderQuality();
      notify(tr('editorial.quality_saved'), 'success');
    } catch (cause) {
      fail(cause);
      await loadQueue();
    } finally {
      busy = '';
    }
  }

  async function reparse(): Promise<void> {
    if (!detail) return;
    busy = 'reparse';
    try {
      detail = await reparseDocument(detail.id);
      content = await getDocumentContent(detail.id);
      notify(tr('editorial.reparsed_ok'), 'success');
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function reject(): Promise<void> {
    if (!detail || !rejectReason.trim()) return;
    busy = 'reject';
    try {
      detail = await rejectDocument(detail.id, rejectReason.trim());
      notify(tr('editorial.rejected_ok'), 'success');
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function withdraw(): Promise<void> {
    if (!detail || !withdrawReason.trim()) return;
    busy = 'withdraw';
    try {
      detail = await withdrawDocument(detail.id, withdrawReason.trim());
      notify(tr('editorial.withdrawn_ok'), 'success');
      await loadQueue();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function saveFigure(figureId: string): Promise<void> {
    if (!detail) return;
    busy = figureId;
    try {
      detail = await updateFigure(detail.id, figureId, figureDraft[figureId] ?? '');
      notify(tr('editorial.figure_saved'), 'success');
    } catch (cause) {
      fail(cause);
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
      fail(cause);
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
      fail(cause);
    } finally {
      busy = '';
    }
  }

  async function recheck(entry: EditorGap): Promise<void> {
    busy = entry.id;
    try {
      const result = await recheckGap(entry.id, 5);
      notify(
        tr('editorial.recheck_sent', {
          count: result.jobs.length,
          skipped: result.skipped_budget,
        }),
        'success',
      );
      await loadGaps();
    } catch (cause) {
      fail(cause);
    } finally {
      busy = '';
    }
  }

  function stateLabel(state: string): string {
    const key = `editorial.state_${state}`;
    const label = tr(key);
    return label === key ? state : label;
  }

  function resultCount(count: number): string {
    return count === 1
      ? tr('editorial.result_one', { count })
      : tr('editorial.result_many', { count });
  }
</script>

<svelte:head><title>{tr('editorial.title')} · Fact Spreader</title></svelte:head>

{#if !$session}
  <!-- The sign-in overlay covers this page; a signed-out visitor has no editorial role to
       report, so the queue area stays neutral instead of claiming a missing permission. -->
  <p class="notice-banner">{tr('common.loading')}</p>
{:else if !canReview}
  <p class="notice-banner" role="alert">{tr('editorial.forbidden')}</p>
{:else}
  {#if blockedPeers.length > 0}
    <p class="notice-banner" role="status">
      {tr('editorial.peer_blocked_alert', {
        peers: blockedPeers.map((peer) => peer.name || peer.instance_id).join(', '),
      })}
    </p>
  {/if}

  <div class="editorial-grid">
    <header class="intro">
      <h1 class="page-title">{tr('editorial.title')}</h1>
      <p class="intro-text">{tr('editorial.intro')}</p>
    </header>

    <section class="stats" aria-label={tr('editorial.counts')}>
      {#each ['ready', 'warnings', 'duplicates', 'approved', 'indexed'] as key}
        <button
          type="button"
          class="stat"
          aria-pressed={filters.state === COUNT_FILTERS[key]}
          title={tr(`editorial.count_${key}`)}
          onclick={() => applyCountFilter(key)}
        >
          <span class="stat-value">{counts[key] ?? 0}</span>
          <span class="stat-label section-label">{tr(`editorial.count_${key}`)}</span>
        </button>
      {/each}
    </section>

    {#if approvedCohort > 0 || abortedIndexing.length > 0 || failedCount > 0}
      <section class="progress" aria-label={tr('editorial.progress_title')}>
        {#if approvedCohort > 0}
          <div class="progress-head">
            <span class="section-label">{tr('editorial.progress_title')}</span>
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
            <span class="section-label">{tr('editorial.indexing_now')}</span>
            <ul class="indexing-list">
              {#each activeIndexing as item}
                <li>
                  <button type="button" class="btn-link" onclick={() => openIndexDocument(item)}
                    >{item.title}</button
                  >
                </li>
              {/each}
            </ul>
          </div>
        {/if}
        {#if abortedIndexing.length > 0}
          <div class="aborted">
            <span class="section-label"
              >{tr('editorial.aborted_title')} ({abortedIndexing.length})</span
            >
            <ul class="indexing-list">
              {#each abortedIndexing as item}
                <li class="aborted-item">
                  <div class="aborted-copy">
                    <button type="button" class="btn-link" onclick={() => openIndexDocument(item)}
                      >{item.title}</button
                    >
                    <span class="helper"
                      >{indexJobReason(item)}{#if item.job_id}
                        · {tr('editorial.index_attempts', { count: item.attempts })} {/if}</span
                    >
                    {#if indexJobError(item)}
                      <span class="warn helper">{indexJobError(item)}</span>
                    {/if}
                  </div>
                  <button
                    type="button"
                    class="btn btn-secondary"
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
          <p class="warn helper">
            {tr('editorial.progress_failed', { count: failedCount })}
            <button
              type="button"
              class="btn-link"
              onclick={() => {
                filters.state = 'failed';
                loadQueue();
              }}>{tr('editorial.progress_show_failed')}</button
            >
          </p>
        {/if}
      </section>
    {/if}

    <div class="tabs-rail">
      <div class="tab-group" role="tablist" aria-label={tr('editorial.title')}>
        <button
          type="button"
          role="tab"
          class="tab"
          aria-selected={tab === 'queue'}
          onclick={() => (tab = 'queue')}
        >
          {tr('editorial.tab_queue')}
        </button>
        <button
          type="button"
          role="tab"
          class="tab"
          aria-selected={tab === 'contradictions'}
          onclick={() => (tab = 'contradictions')}
        >
          {tr('editorial.tab_contradictions')}
          <span class="tab-count">{contradictions.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          class="tab"
          aria-selected={tab === 'gaps'}
          onclick={() => (tab = 'gaps')}
        >
          {tr('editorial.tab_gaps')}
          <span class="tab-count">{gaps.length}</span>
        </button>
      </div>
    </div>

    <div class="filter-rail">
      <button
        type="button"
        class="btn btn-secondary filters-toggle"
        aria-expanded={filtersOpen}
        aria-controls="editorial-filters"
        onclick={() => (filtersOpen = !filtersOpen)}
      >
        <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true" focusable="false">
          <path d="M3 5h14M6 10h8M8.5 15h3"></path>
        </svg>
        {tr('editorial.filters_toggle')}
      </button>
      <form
        id="editorial-filters"
        class="filters"
        class:open={filtersOpen}
        aria-label={tr('editorial.filters_heading')}
        onsubmit={(event) => {
          event.preventDefault();
          loadQueue();
        }}
      >
        <div class="filters-head">
          <h2 class="section-label">{tr('editorial.search')}</h2>
          <button type="button" class="reset-filter" onclick={resetFilters}>
            {tr('editorial.reset')}
          </button>
        </div>
        <label class="search-field">
          <span class="visually-hidden">{tr('editorial.search')}</span>
          <span class="search-icon" aria-hidden="true">
            <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true" focusable="false">
              <circle cx="8.5" cy="8.5" r="5.5"></circle>
              <path d="M13 13l4 4"></path>
            </svg>
          </span>
          <input
            class="search-input"
            type="search"
            bind:value={filters.q}
            placeholder={tr('editorial.search_placeholder')}
          />
        </label>
        <h2 class="section-label filters-heading">{tr('editorial.filters_heading')}</h2>
        <div class="filter-fields">
          <label class="field">
            <span class="field-label">{tr('editorial.filter')}</span>
            <select class="control" bind:value={filters.state} onchange={loadQueue}>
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
          {#if filters.state === 'warning'}
            <label class="field">
              <span class="field-label">{tr('editorial.filter_warning_type')}</span>
              <select class="control" bind:value={filters.warning_code} onchange={loadQueue}>
                <option value="">{tr('editorial.filter_any_warning_type')}</option>
                {#each warningTypeOptions as code}
                  <option value={code}>{warningLabel(tr, code)}</option>
                {/each}
              </select>
            </label>
          {/if}
          <label class="field">
            <span class="field-label">{tr('editorial.source_quality')}</span>
            <select class="control" bind:value={filters.source_quality} onchange={loadQueue}>
              <option value="">{tr('editorial.filter_any')}</option>
              {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
            </select>
          </label>
          <label class="field">
            <span class="field-label">{tr('editorial.publisher')}</span>
            <input class="control" type="text" bind:value={filters.publisher} />
          </label>
          <label class="field">
            <span class="field-label">{tr('editorial.language')}</span>
            <select class="control" bind:value={filters.language} onchange={loadQueue}>
              <option value="">{tr('editorial.filter_any')}</option>
              {#each ['en', 'de', 'fr', 'es'] as code}<option value={code}>{code}</option>{/each}
            </select>
          </label>
          <label class="field">
            <span class="field-label">{tr('editorial.origin')}</span>
            <select class="control" bind:value={filters.origin} onchange={loadQueue}>
              <option value="">{tr('editorial.origin_all')}</option>
              <option value="local">{tr('editorial.origin_local')}</option>
              <option value="imported">{tr('editorial.origin_imported')}</option>
            </select>
          </label>
        </div>
        <button type="submit" class="btn btn-primary search-submit">{tr('editorial.search')}</button>
      </form>
    </div>

    <section class="review" aria-label={tr('editorial.queue')}>
      {#if tab === 'queue'}
        <div class="review-grid">
          <section class="documents" aria-label={tr('editorial.queue')}>
            <div class="documents-head">
              <h2 class="section-label">{tr('editorial.documents_count', { count: queue.length })}</h2>
              <span class="results-count">{resultCount(queueTotal)}</span>
            </div>
            {#if hasMore}
              <p class="helper queue-total">
                {tr('editorial.showing_of_total', { shown: queue.length, total: queueTotal })}
              </p>
            {/if}
            <div class="queue-wrap">
              <div class="queue-scroll" bind:this={queueScrollEl} onscroll={updateQueueScrollHints}>
                {#if queue.length === 0}
                  <p class="empty-state">{tr('editorial.empty')}</p>
                {/if}
                <ul class="doc-list">
                  {#each queue as document (document.id)}
                    <li
                      class="doc-card"
                      class:selected={detail?.id === document.id}
                      class:checked={!allMatching && selectedIds.includes(document.id)}
                    >
                      <label class="row-select">
                        <input
                          type="checkbox"
                          checked={allMatching || selectedIds.includes(document.id)}
                          disabled={allMatching}
                          aria-label={`${tr('editorial.select')} ${document.title}`}
                          onchange={() => toggle(document)}
                        />
                      </label>
                      <button
                        type="button"
                        class="doc-entry"
                        onclick={() => selectDocument(document, { scroll: true })}
                      >
                        <span class="doc-title">{document.title}</span>
                        <span class="doc-meta">
                          {document.publisher} · {stateLabel(document.state)}
                          {#if (document.warnings?.length ?? 0) > 0}
                            · <span class="meta-warn"
                              >{document.warnings?.length} {tr('editorial.warnings')}</span
                            >
                          {/if}
                          {#if document.via_instance_id}
                            · <span class="meta-accent"
                              >{tr('editorial.imported_from', { peer: peerLabel(document) })}</span
                            >
                          {/if}
                          {#if document.approval_preselected}
                            · <span class="meta-accent">{tr('editorial.preselected')}</span>
                          {/if}
                          {#if document.approval?.method === 'direct'}
                            · <span class="meta-approved">{tr('editorial.direct_badge')}</span>
                          {/if}
                        </span>
                      </button>
                      {#if ['approved', 'indexing', 'indexed'].includes(document.state)}
                        <select
                          class="control row-quality"
                          value={document.source_quality}
                          aria-label={`${tr('editorial.source_quality')} ${document.title}`}
                          disabled={busy === document.id}
                          onchange={(event) => saveRowQuality(document, event.currentTarget.value as SourceGrade)}
                        >
                          {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                        </select>
                      {:else}
                        <span class="quality-badge" title={tr('editorial.quality_at_approval')}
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
              <p class="detail-empty">{tr('editorial.select_hint')}</p>
            {:else}
              <header class="detail-head">
                <div class="detail-badges">
                  {#if detail.duplicate_of}
                    <span class="status-badge" data-tone="accent">{tr('editorial.duplicate_title')}</span>
                  {/if}
                  {#if detail.approval?.method === 'direct'}
                    <span class="status-badge" data-tone="approved">{tr('editorial.direct_badge')}</span>
                  {/if}
                  <span class="detail-version">{tr('editorial.version')} {detail.version}</span>
                </div>
                <h2 class="detail-title">{detail.title}</h2>
                <p class="detail-meta">{detail.publisher} · {stateLabel(detail.state)}</p>
              </header>

              {#if detail.duplicate_of}
                <div class="duplicate">
                  <h3 class="section-label">{tr('editorial.duplicate_title')}</h3>
                  <p class="duplicate-hint">{tr('editorial.duplicate_hint')}</p>
                  {#if duplicateTarget}
                    <p class="duplicate-target">
                      {duplicateTarget.title}
                      <span class="detail-meta"
                        >{duplicateTarget.publisher} · {stateLabel(duplicateTarget.state)}</span
                      >
                    </p>
                  {:else if duplicateTargetMissing}
                    <p class="detail-meta">
                      {tr('editorial.duplicate_missing', { id: detail.duplicate_of })}
                    </p>
                  {:else}
                    <p class="detail-meta">{detail.duplicate_of}</p>
                  {/if}
                  <div class="duplicate-actions">
                    {#if duplicateTarget}
                      <button type="button" class="btn btn-secondary" onclick={openDuplicate}
                        >{tr('editorial.duplicate_open')} →</button
                      >
                    {/if}
                    {#if canDelete}
                      <button
                        type="button"
                        class="btn btn-danger-outline"
                        onclick={removeDocument}
                        disabled={busy === 'delete'}
                        >{tr('editorial.delete_duplicate')}</button
                      >
                    {/if}
                  </div>
                </div>
              {/if}

              <dl class="meta-grid">
                <div class="meta-row">
                  <dt>{tr('editorial.language')}</dt>
                  <dd>{detail.language}</dd>
                </div>
                <div class="meta-row">
                  <dt>{tr('editorial.license')}</dt>
                  <dd>{detail.license ?? '—'}</dd>
                </div>
                <div class="meta-row">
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
                </div>
                <div class="meta-row">
                  <dt>{tr('editorial.redistribution')}</dt>
                  <dd>
                    <label class="meta-select">
                      <span class="visually-hidden">{tr('editorial.redistribution')}</span>
                      <select class="control" bind:value={redistribution}>
                        <option value="metadata_only">{tr('editorial.redistribution_metadata')}</option>
                        <option value="excerpts_only">{tr('editorial.redistribution_excerpts')}</option>
                        <option value="full_text">{tr('editorial.redistribution_full_text')}</option>
                      </select>
                    </label>
                  </dd>
                </div>
                <div class="meta-row">
                  <dt>{tr('editorial.source_quality')}</dt>
                  <dd>{detail.source_quality}</dd>
                </div>
                <div class="meta-row">
                  <dt>{tr('editorial.submitted_by')}</dt>
                  <dd>{detail.submitted_by ?? '—'}</dd>
                </div>
                <div class="meta-row">
                  <dt>{tr('editorial.state')}</dt>
                  <dd>{stateLabel(detail.state)}</dd>
                </div>
                {#if detail.approval}
                  <div class="meta-row">
                    <dt>{tr('editorial.approval')}</dt>
                    <dd>
                      {#if detail.approval.method === 'direct'}
                        {tr('editorial.approved_directly')}
                      {:else if detail.approval.method === 'peer_adoption'}
                        {tr('editorial.approved_peer')}
                      {:else}
                        {tr('editorial.approved_by', { user: detail.approval.approved_by })}
                      {/if}
                    </dd>
                  </div>
                  <div class="meta-row">
                    <dt>{tr('editorial.approved_at')}</dt>
                    <dd>{new Date(detail.approval.approved_at).toLocaleString()}</dd>
                  </div>
                  {#if detail.approval.note}
                    <div class="meta-row">
                      <dt>{tr('editorial.note')}</dt>
                      <dd>{detail.approval.note}</dd>
                    </div>
                  {/if}
                {/if}
                {#if detail.via_instance_id}
                  <div class="meta-row">
                    <dt>{tr('editorial.origin')}</dt>
                    <dd>{peerLabel(detail)} · <code>{detail.origin_instance_id}</code></dd>
                  </div>
                  <div class="meta-row">
                    <dt>{tr('editorial.declared_grade')}</dt>
                    <dd>
                      {basisValue(detail, 'declared_grade')} · {tr('editorial.effective_grade')}:
                      {detail.source_quality}
                    </dd>
                  </div>
                  <div class="meta-row">
                    <dt>{tr('editorial.peer_approved')}</dt>
                    <dd>
                      {detail.peer_approved_at
                        ? new Date(detail.peer_approved_at).toLocaleString()
                        : '—'}
                    </dd>
                  </div>
                  <div class="meta-row">
                    <dt>{tr('editorial.peer_policy')}</dt>
                    <dd>{peerMode(detail) ? tr(`federation.mode_${peerMode(detail)}`) : '—'}</dd>
                  </div>
                {/if}
                {#if detail.extraction}
                  <div class="meta-row">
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
                  </div>
                {/if}
              </dl>

              {#if (detail.warnings?.length ?? 0) > 0}
                <div class="warnings" role="status">
                  <h3 class="section-label">{tr('editorial.warnings')}</h3>
                  <ul>
                    {#each detail.warnings ?? [] as warning}
                      <li><strong>{warningLabel(tr, warning.code)}</strong> {warning.message}</li>
                    {/each}
                  </ul>
                </div>
              {/if}

              {#if (detail.figures?.length ?? 0) > 0}
                <div class="figures">
                  <h3 class="section-label">{tr('editorial.figures')}</h3>
                  {#each detail.figures ?? [] as figure}
                    <div class="figure">
                      <p class="detail-meta">
                        {tr('editorial.figure')} {figure.number ?? figure.id}
                        {#if figure.editor_checked}
                          · <span class="meta-accent">{tr('editorial.figure_checked')}</span>
                        {/if}
                      </p>
                      {#if figure.caption}<p class="figure-caption">{figure.caption}</p>{/if}
                      <label class="field">
                        <span class="field-label">{tr('editorial.figure_description')}</span>
                        <textarea class="control" rows="3" bind:value={figureDraft[figure.id]}></textarea>
                      </label>
                      <button
                        type="button"
                        class="btn btn-secondary"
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
                  <h3 class="section-label">{tr('editorial.peer_summary')}</h3>
                  <p>{detail.peer_summary.text}</p>
                  <p class="helper">{tr('editorial.peer_summary_hint')}</p>
                </div>
              {/if}

              <div class="content-block">
                <h3 class="section-label">{tr('editorial.content')}</h3>
                <pre>{content || '…'}</pre>
              </div>

              <section class="review-actions" aria-label={tr('editorial.detail_actions')}>
                <h2 class="section-label">{tr('editorial.detail_actions')}</h2>

                <label class="check license-check">
                  <input type="checkbox" bind:checked={licenseConfirmed} />
                  <span>{tr('editorial.license_confirm')}</span>
                </label>

                {#if ['ready', 'warning', 'parsed'].includes(detail.state)}
                  <div class="action-panel">
                    <label class="field">
                      <span class="field-label">{tr('editorial.source_quality')}</span>
                      <select class="control approval-quality" bind:value={approvalQuality} required>
                        <option value="">{tr('editorial.quality_choose')}</option>
                        {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                      </select>
                    </label>
                    <label class="field">
                      <span class="field-label">{tr('editorial.note')}</span>
                      <input class="control" type="text" bind:value={note} />
                    </label>
                    <button
                      type="button"
                      class="btn btn-primary action-wide"
                      onclick={approve}
                      disabled={busy === 'approve' || !licenseConfirmed || !approvalQuality}
                    >
                      {tr('editorial.approve')}
                    </button>
                  </div>
                  <div class="action-panel">
                    <label class="field">
                      <span class="field-label">{tr('editorial.reason')}</span>
                      <input class="control" type="text" bind:value={rejectReason} />
                    </label>
                    <button
                      type="button"
                      class="btn btn-danger-outline action-wide"
                      onclick={reject}
                      disabled={busy === 'reject' || !rejectReason.trim()}
                      >{tr('editorial.reject')}</button
                    >
                  </div>
                {:else if ['approved', 'indexing', 'indexed'].includes(detail.state)}
                  <div class="action-panel">
                    <label class="field">
                      <span class="field-label">{tr('editorial.reason')}</span>
                      <input class="control" type="text" bind:value={withdrawReason} />
                    </label>
                    <button
                      type="button"
                      class="btn btn-danger-outline action-wide"
                      onclick={withdraw}
                      disabled={busy === 'withdraw' || !withdrawReason.trim()}
                      >{tr('editorial.withdraw')}</button
                    >
                  </div>
                {/if}

                {#if ['ready', 'warning', 'parsed', 'withdrawn'].includes(detail.state)}
                  <button
                    type="button"
                    class="btn btn-secondary action-wide"
                    onclick={reparse}
                    disabled={busy === 'reparse'}
                  >
                    {tr('editorial.reparse')}
                  </button>
                {/if}

                <div class="selection-panel">
                  {#if allMatching}
                    <div class="selection-banner" role="status">
                      <span>{tr('editorial.all_matching_selected', { count: queueTotal })}</span>
                      <button type="button" class="btn btn-secondary" onclick={clearSelection}
                        >{tr('editorial.clear_selection')}</button
                      >
                    </div>
                  {:else if pageSelectionBanner}
                    <div class="selection-banner" role="status">
                      <span>{tr('editorial.all_page_selected', { count: queue.length })}</span>
                      <button type="button" class="btn btn-secondary" onclick={selectAllMatching}
                        >{tr('editorial.select_all_matching', { count: queueTotal })}</button
                      >
                    </div>
                  {/if}
                  {#if allMatching}
                    <p class="helper">{tr('editorial.approve_page_only')}</p>
                  {/if}
                  {#if selectedIds.length > 0 && !qualityEligible}
                    <p class="helper">{tr('editorial.quality_only_approved')}</p>
                  {/if}
                  {#if selectedIds.length > 0 && deletableSelected.length === 0}
                    <p class="helper">{tr('editorial.delete_selected_hint')}</p>
                  {/if}

                  <div class="select-row">
                    <label class="check">
                      <input
                        type="checkbox"
                        checked={allMatching || allVisibleSelected}
                        onchange={toggleAll}
                      />
                      <span>{tr('editorial.select_all')}</span>
                    </label>
                    <span class="selected-count">{selectionCount} {tr('editorial.selected')}</span>
                  </div>

                  <div class="quality-row">
                    <span class="field-label quality-label">{tr('editorial.quality_override')}</span>
                    <select
                      class="control quality-select"
                      aria-label={tr('editorial.quality_override')}
                      bind:value={headerQuality}
                      disabled={selectionCount === 0}
                    >
                      <option value="">—</option>
                      {#if headerQuality === 'mixed'}
                        <option value="mixed" disabled>{tr('editorial.quality_mixed')}</option>
                      {/if}
                      {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                    </select>
                    <button
                      type="button"
                      class="btn btn-secondary"
                      onclick={applyHeaderQuality}
                      disabled={!canApplyQuality || busy === 'quality-bulk'}
                      >{tr('editorial.quality_apply')}</button
                    >
                  </div>

                  <label class="field">
                    <span class="field-label">{tr('editorial.batch_quality')}</span>
                    <select class="control batch-quality-select" bind:value={batchQuality}>
                      <option value="">{tr('editorial.quality_choose')}</option>
                      {#each GRADES as grade}<option value={grade}>{grade}</option>{/each}
                    </select>
                  </label>

                  <div class="bulk-actions">
                    <button
                      type="button"
                      class="btn btn-primary action-wide approve-selected"
                      onclick={approveSelected}
                      disabled={allMatching || !approvableSelected || !batchQuality || busy === 'batch'}
                    >
                      {tr('editorial.approve_selected')}
                      <span class="count-badge">{selectedIds.length}</span>
                    </button>
                    <button
                      type="button"
                      class="btn btn-danger action-wide delete-selected"
                      onclick={deleteSelected}
                      disabled={!canDeleteSelected}
                    >
                      {tr('editorial.delete_selected')}
                      <span class="count-badge"
                        >{allMatching ? selectionCount : deletableSelected.length}</span
                      >
                    </button>
                  </div>
                </div>

                {#if canDelete && detail.state !== 'duplicate'}
                  <div class="danger-zone">
                    <p class="helper">{tr('editorial.delete_hint')}</p>
                    <button
                      type="button"
                      class="btn btn-danger-outline action-wide"
                      onclick={removeDocument}
                      disabled={busy === 'delete'}
                    >
                      {tr('editorial.delete_document')}
                    </button>
                  </div>
                {/if}
              </section>
            {/if}
          </section>
        </div>
      {:else if tab === 'contradictions'}
        <p class="helper">{tr('editorial.contradictions_hint')}</p>
        {#if contradictions.length === 0}<p class="helper">{tr('editorial.contradictions_empty')}</p>{/if}
        <ul class="records">
          {#each contradictions as entry}
            <li class="panel">
              <p class="record-statement">{entry.statement_text}</p>
              <p class="detail-meta">
                {stateLabel(entry.state)} · {entry.detected_at} · {tr('editorial.supporting')}:
                {entry.supporting.length} · {tr('editorial.refuting')}: {entry.refuting.length}
              </p>
              {#if entry.result_ids.length > 0}
                <p class="detail-meta">{tr('editorial.results')}: {entry.result_ids.join(', ')}</p>
              {/if}
              {#if entry.state === 'open'}
                <div class="record-actions">
                  <button type="button" class="btn btn-secondary" onclick={() => setContradictionState(entry, 'acknowledged')}
                    >{tr('editorial.acknowledge')}</button
                  >
                  <button type="button" class="btn btn-secondary" onclick={() => setContradictionState(entry, 'resolved')}
                    >{tr('editorial.resolve')}</button
                  >
                </div>
              {/if}
            </li>
          {/each}
        </ul>
      {:else}
        <p class="helper">{tr('editorial.gaps_hint')}</p>
        {#if gaps.length === 0}<p class="helper">{tr('editorial.gaps_empty')}</p>{/if}
        <ul class="records">
          {#each gaps as entry}
            <li class="panel">
              <p class="record-statement">{entry.query}</p>
              <p class="detail-meta">
                {stateLabel(entry.state)} · {entry.language} · {tr('editorial.frequency')}: {entry.frequency}
                · {tr('editorial.last_seen')}: {entry.last_seen}
              </p>
              <p class="detail-meta">{tr('editorial.topics')}: {entry.topics.join(', ') || '—'}</p>
              {#if entry.state === 'open'}
                <div class="record-actions">
                  <button type="button" class="btn btn-secondary" onclick={() => recheck(entry)} disabled={busy === entry.id}
                    >{tr('editorial.recheck')}</button
                  >
                  <button type="button" class="btn btn-secondary" onclick={() => setGapState(entry, 'linked')}
                    >{tr('editorial.link')}</button
                  >
                  <button type="button" class="btn btn-secondary" onclick={() => setGapState(entry, 'dismissed')}
                    >{tr('editorial.dismiss')}</button
                  >
                </div>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  </div>
{/if}

<style>
  .editorial-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
    align-content: start;
  }
  .page-title {
    max-width: 10ch;
    margin: 0;
    overflow-wrap: anywhere;
    font-family: var(--font-display);
    font-size: clamp(50px, 15vw, 76px);
    font-weight: 400;
    font-variation-settings: 'wdth' 75;
    letter-spacing: -0.055em;
    line-height: 0.94;
  }
  .intro-text {
    max-width: 35ch;
    margin: 20px 0 0;
    color: var(--text-secondary);
    font-size: 1rem;
    line-height: 1.6;
    overflow-wrap: anywhere;
  }
  .notice-banner {
    margin: 0 0 1.25rem;
    padding: 0.85rem 1rem;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface-raised);
    font-size: 0.9rem;
  }
  /* ---------- Statistics ---------- */
  .stats {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-self: start;
    margin: 0;
    border-block: 1px solid var(--border);
  }
  .stat {
    display: grid;
    gap: 6px;
    justify-items: center;
    min-width: 0;
    padding: 19px 8px 17px;
    border: 0;
    border-left: 1px solid var(--border);
    background: none;
    color: var(--text);
    font: inherit;
    text-align: center;
    cursor: pointer;
    transition: background-color var(--motion-quick);
  }
  .stat:hover {
    background: var(--surface-selected);
  }
  .stat:nth-child(odd) {
    border-left: 0;
  }
  .stat:nth-child(n + 3) {
    border-top: 1px solid var(--border);
  }
  .stat:last-child {
    grid-column: 1 / -1;
    border-left: 0;
  }
  .stat[aria-pressed='true'] {
    background: var(--surface-selected);
  }
  .stat[aria-pressed='true'] .stat-value {
    color: var(--accent);
  }
  .stat-value {
    font-family: var(--font-display);
    font-size: 48px;
    font-weight: 400;
    font-variant-numeric: lining-nums;
    letter-spacing: -0.03em;
    line-height: 1;
  }
  .stat-label {
    color: var(--text-secondary);
    font-size: 0.75rem;
  }
  /* ---------- Tabs ---------- */
  .tabs-rail {
    align-self: start;
    min-width: 0;
  }
  .tab-count {
    color: var(--text-secondary);
    font-size: 0.8rem;
    font-weight: 600;
  }
  /* ---------- Indexing progress ---------- */
  .progress {
    display: grid;
    gap: 8px;
    min-width: 0;
    align-self: start;
  }
  .progress-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }
  .progress-head strong {
    font-size: 0.82rem;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }
  .progress progress {
    width: 100%;
    height: 5px;
    border: 0;
    border-radius: 4px;
    overflow: hidden;
    background: var(--progress-track);
  }
  .progress progress::-webkit-progress-bar {
    background: var(--progress-track);
  }
  .progress progress::-webkit-progress-value {
    background: var(--accent);
  }
  .progress progress::-moz-progress-bar {
    background: var(--accent);
  }
  .progress-summary {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.84rem;
  }
  .indexing-now,
  .aborted {
    display: grid;
    gap: 4px;
    padding-top: 6px;
  }
  .aborted {
    border-top: 1px solid var(--border);
  }
  .indexing-list {
    display: grid;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: 0.84rem;
  }
  .aborted .indexing-list {
    max-height: 14rem;
    overflow-y: auto;
  }
  .aborted-item {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px 12px;
    padding: 4px 0;
  }
  .aborted-copy {
    display: grid;
    gap: 2px;
    min-width: 0;
  }
  .aborted-item .btn {
    min-height: 36px;
    padding: 0.3rem 0.7rem;
    font-size: 0.8rem;
  }
  /* ---------- Filters ---------- */
  .filter-rail {
    min-width: 0;
    align-self: start;
  }
  .filters-toggle {
    width: 100%;
    justify-content: center;
    gap: 8px;
  }
  .filters {
    display: none;
    gap: 18px;
    margin: 0;
  }
  .filters.open {
    display: grid;
  }
  .filters-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }
  .reset-filter {
    padding: 4px 2px;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    font-size: 0.8rem;
    font-weight: 600;
    text-decoration: underline;
    text-underline-offset: 0.2em;
    cursor: pointer;
  }
  .search-field {
    position: relative;
    display: block;
    min-height: 46px;
  }
  .search-icon {
    position: absolute;
    top: 50%;
    left: 13px;
    display: grid;
    place-items: center;
    color: var(--text-secondary);
    transform: translateY(-50%);
    pointer-events: none;
  }
  .search-input {
    width: 100%;
    min-height: 46px;
    padding: 0 0.75rem 0 2.4rem;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface-raised);
    color: var(--text);
    font: inherit;
    font-size: 0.9rem;
  }
  .search-input:hover {
    border-color: var(--border-strong);
  }
  .filters-heading {
    margin-top: 2px;
  }
  .filter-fields {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  .search-submit {
    width: 100%;
  }
  /* ---------- Review workspace ---------- */
  .review {
    min-width: 0;
  }
  .review-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
    align-items: start;
  }
  .documents {
    min-width: 0;
  }
  .documents-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-height: 58px;
  }
  .results-count {
    color: var(--text-secondary);
    font-size: 0.8rem;
  }
  .queue-total {
    margin: 0 0 8px;
  }
  .helper {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.8rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .queue-wrap {
    position: relative;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .queue-scroll {
    overflow-y: auto;
    overscroll-behavior: contain;
    max-height: min(62vh, 52rem);
    padding-right: 2px;
    scrollbar-width: thin;
    scrollbar-color: color-mix(in srgb, var(--border) 65%, transparent) transparent;
  }
  .queue-scroll::-webkit-scrollbar {
    width: 6px;
  }
  .queue-scroll::-webkit-scrollbar-thumb {
    border-radius: 999px;
    background: color-mix(in srgb, var(--border) 65%, transparent);
  }
  .queue-scroll::-webkit-scrollbar-track {
    background: transparent;
  }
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
    background: linear-gradient(to bottom, var(--surface), transparent);
  }
  .queue-fade.bottom {
    bottom: 0;
    background: linear-gradient(to top, var(--surface), transparent);
  }
  .queue-fade.hidden {
    opacity: 0;
  }
  .empty-state {
    margin: 0;
    padding: 24px;
    border: 1px dashed var(--border);
    border-radius: var(--radius-small);
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .doc-list {
    display: grid;
    gap: 10px;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .doc-card {
    display: grid;
    grid-template-columns: 28px minmax(0, 1fr) auto;
    align-items: center;
    gap: 9px;
    padding: 16px 12px;
    border: 1px solid var(--border);
    border-left: 3px solid transparent;
    border-radius: 3px;
    background: var(--surface-raised);
    transition:
      background-color var(--motion-quick),
      border-color var(--motion-quick);
  }
  .doc-card:hover {
    border-color: var(--border-strong);
  }
  .doc-card.checked {
    border-color: var(--border-strong);
  }
  .doc-card.selected {
    border-color: var(--border-strong);
    border-left-color: var(--accent);
    background: var(--surface-selected);
  }
  .row-select {
    display: grid;
    place-items: center;
    min-height: 44px;
    cursor: pointer;
  }
  .doc-entry {
    display: grid;
    gap: 5px;
    min-width: 0;
    padding: 0;
    border: 0;
    background: none;
    color: var(--text);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .doc-title {
    font-family: var(--font-display);
    font-size: 19px;
    font-weight: 600;
    letter-spacing: -0.015em;
    line-height: 1.25;
    overflow-wrap: anywhere;
  }
  .doc-meta {
    color: var(--text-secondary);
    font-size: 0.78rem;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  .meta-warn {
    color: var(--danger);
    font-weight: 600;
  }
  .meta-accent {
    color: var(--accent);
    font-weight: 600;
  }
  .meta-approved {
    color: var(--approved-text);
    font-weight: 600;
  }
  .quality-badge {
    min-width: 24px;
    color: var(--text-secondary);
    font-size: 0.9rem;
    font-weight: 600;
    text-align: center;
  }
  .row-quality {
    width: 4.1rem;
    min-height: 40px;
    padding: 4px 22px 4px 8px;
    font-size: 0.82rem;
  }
  /* ---------- Detail panel ---------- */
  .detail {
    min-width: 0;
    padding: 22px 18px;
    border: 1px solid var(--border);
    border-radius: var(--radius-panel);
    background: var(--surface-raised);
    box-shadow: var(--panel-shadow);
  }
  .detail-empty {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .detail-head {
    display: grid;
    gap: 8px;
  }
  .detail-badges {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .detail-version {
    color: var(--text-secondary);
    font-size: 0.8rem;
  }
  .detail-title {
    margin: 0;
    overflow-wrap: anywhere;
    font-family: var(--font-display);
    font-size: clamp(27px, 7vw, 38px);
    font-weight: 500;
    letter-spacing: -0.025em;
    line-height: 1.12;
  }
  .detail-meta {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.84rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .duplicate {
    display: grid;
    gap: 10px;
    margin-top: 22px;
    padding: 18px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .duplicate-hint {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.86rem;
    line-height: 1.55;
  }
  .duplicate-target {
    display: grid;
    gap: 2px;
    margin: 0;
    font-size: 0.9rem;
    overflow-wrap: anywhere;
  }
  .duplicate-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    justify-content: space-between;
  }
  .meta-grid {
    display: grid;
    gap: 0;
    margin: 22px 0 0;
    padding: 0;
  }
  .meta-row {
    display: grid;
    grid-template-columns: minmax(96px, 0.38fr) minmax(0, 1fr);
    gap: 12px;
    padding: 11px 0;
    border-top: 1px solid color-mix(in srgb, var(--border) 60%, transparent);
  }
  .meta-row:first-child {
    border-top: 0;
  }
  dt {
    color: var(--text-secondary);
    font-size: 0.81rem;
    line-height: 1.45;
  }
  dd {
    margin: 0;
    font-size: 0.875rem;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  dd code {
    font-family: var(--fs-mono);
    font-size: 0.82em;
  }
  .meta-select {
    display: block;
    max-width: 16rem;
  }
  .meta-select .control {
    min-height: 44px;
    padding-block: 6px;
  }
  .warnings {
    display: grid;
    gap: 6px;
    margin-top: 22px;
    padding: 18px;
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-small);
    background: var(--danger-soft);
    color: var(--text);
  }
  .warnings h3 {
    color: var(--danger);
  }
  .warnings ul {
    display: grid;
    gap: 6px;
    margin: 0;
    padding-left: 1.1rem;
    font-size: 0.86rem;
    line-height: 1.55;
  }
  .figures {
    display: grid;
    gap: 12px;
    margin-top: 22px;
  }
  .figure {
    display: grid;
    gap: 10px;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .figure-caption {
    margin: 0;
    font-size: 0.88rem;
    line-height: 1.5;
  }
  .peer-summary {
    display: grid;
    gap: 6px;
    margin-top: 22px;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
  }
  .peer-summary p {
    margin: 0;
    font-size: 0.88rem;
    line-height: 1.55;
  }
  .content-block {
    margin-top: 22px;
  }
  .content-block h3 {
    margin-bottom: 8px;
  }
  .content-block pre {
    max-height: 26rem;
    margin: 0;
    padding: 14px;
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface);
    font-family: var(--fs-mono);
    font-size: 0.82rem;
    line-height: 1.55;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .review-actions {
    display: grid;
    gap: 14px;
    margin-top: 26px;
    padding-top: 22px;
    border-top: 1px solid var(--border);
  }
  .license-check {
    align-items: flex-start;
    font-weight: 600;
    line-height: 1.45;
  }
  .license-check input {
    margin-top: 2px;
  }
  .action-panel {
    display: grid;
    gap: 10px;
  }
  .action-wide {
    width: 100%;
  }
  .selection-panel {
    display: grid;
    gap: 12px;
    padding-top: 4px;
  }
  .selection-banner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-small);
    background: var(--surface-selected);
    font-size: 0.84rem;
  }
  .selection-banner .btn {
    min-height: 36px;
    padding: 0.3rem 0.75rem;
    font-size: 0.8rem;
  }
  .select-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: 6px;
  }
  .selected-count {
    color: var(--text-secondary);
    font-size: 0.78rem;
  }
  .quality-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
    align-items: end;
  }
  .quality-label {
    grid-column: 1 / -1;
  }
  .quality-row .btn {
    white-space: nowrap;
  }
  .bulk-actions {
    display: grid;
    gap: 10px;
  }
  .bulk-actions .count-badge {
    background: var(--counter-surface);
  }
  .danger-zone {
    display: grid;
    gap: 10px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
  }
  .record-statement {
    margin: 0 0 6px;
    font-size: 0.95rem;
    font-weight: 600;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .records {
    display: grid;
    gap: 12px;
    margin: 12px 0 0;
    padding: 0;
    list-style: none;
  }
  .records .panel {
    display: grid;
    gap: 6px;
    padding: 18px;
  }
  .record-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 6px;
  }
  .warn {
    color: var(--danger);
  }
  /* ---------- Responsive: tablet and up ---------- */
  @media (min-width: 40rem) {
    .stats {
      grid-template-columns: repeat(5, minmax(0, 1fr));
    }
    .stat {
      border-top: 0 !important;
    }
    .stat:nth-child(odd) {
      border-left: 1px solid var(--border);
    }
    .stat:first-child {
      border-left: 0;
    }
    .stat:last-child {
      grid-column: auto;
      border-left: 1px solid var(--border);
    }
    .stat-value {
      font-size: 56px;
    }
    .filter-fields {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .filters {
      display: grid;
      padding: 20px;
      border: 1px solid var(--border);
      border-radius: var(--radius-panel);
      background: var(--surface-raised);
      box-shadow: var(--panel-shadow);
    }
    .filters-toggle {
      display: none;
    }
    .filter-fields .field:first-child,
    .search-submit {
      grid-column: 1 / -1;
    }
    .detail {
      padding: 26px 22px;
    }
  }
  /* ---------- Responsive: 48 rem and up until the desktop rail ---------- */
  @media (min-width: 48rem) {
    .page-title {
      font-size: 76px;
    }
    .filter-fields {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .filter-fields .field:first-child {
      grid-column: auto;
    }
    .doc-title {
      font-size: 18px;
    }
  }
  @media (min-width: 48rem) and (max-width: 63.999rem) {
    .review-grid {
      grid-template-columns: 0.86fr 1.14fr;
    }
    .queue-scroll {
      max-height: min(58vh, 40rem);
    }
  }
  /* ---------- Responsive: desktop page grid ---------- */
  @media (min-width: 64rem) {
    .editorial-grid {
      grid-template-columns: repeat(12, minmax(0, 1fr));
      column-gap: 24px;
      row-gap: 30px;
      grid-auto-rows: max-content;
    }
    .intro {
      grid-column: 1 / 4;
      grid-row: 1;
    }
    .stats {
      grid-column: 4 / 13;
      grid-row: 1;
    }
    .tabs-rail {
      grid-column: 1 / 4;
      grid-row: 2;
    }
    .progress {
      grid-column: 4 / 13;
      grid-row: 2;
    }
    .filter-rail {
      grid-column: 1 / 4;
      grid-row: 3;
    }
    .review {
      grid-column: 4 / 13;
      grid-row: 3;
    }
    .page-title {
      font-size: clamp(64px, 6.2vw, 96px);
    }
    .filters {
      padding: 0;
      border: 0;
      border-radius: 0;
      background: none;
      box-shadow: none;
    }
    .filter-fields {
      grid-template-columns: minmax(0, 1fr);
    }
    .filter-fields .field:first-child {
      grid-column: auto;
    }
    .search-submit {
      grid-column: auto;
    }
    .review-grid {
      grid-template-columns: minmax(0, 1fr);
    }
    .detail {
      padding: 28px 26px;
    }
  }
  /* ---------- Responsive: two-column review ---------- */
  @media (min-width: 80rem) {
    .editorial-grid {
      column-gap: 32px;
    }
    .review-grid {
      grid-template-columns: minmax(270px, 0.78fr) minmax(0, 1.35fr);
    }
    .queue-scroll {
      max-height: min(72vh, 64rem);
    }
    .detail {
      padding: 30px 34px;
    }
  }
  @media (min-width: 100rem) {
    .review-grid {
      grid-template-columns: minmax(330px, 0.8fr) minmax(0, 1.4fr);
    }
  }
</style>
