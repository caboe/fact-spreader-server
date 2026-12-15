/**
 * The editorial queue's explicit selection state (PROTOCOL §8.8).
 *
 * A selection is always exactly one of three kinds: none, a subset of the loaded page's
 * ids (at most 200), or every document matching the current queue filter. Matching scope
 * is never inferred from checking every row: the editor chooses it explicitly. Filters,
 * search and tab changes clear the selection, and a matching scope is frozen into the
 * server preview rather than re-evaluated on start.
 */

/** The selector endpoint accepts at most this many explicit document ids. */
export const MAX_VISIBLE_SELECTION = 200;

export type SelectionKind = 'none' | 'visible' | 'matching';

export type SelectionState =
  | { readonly kind: 'none' }
  | { readonly kind: 'visible'; readonly ids: readonly string[] }
  | { readonly kind: 'matching' };

export const NO_SELECTION: SelectionState = { kind: 'none' };
export const MATCHING_SELECTION: SelectionState = { kind: 'matching' };

/** The loaded page ids in page order, deduplicated and capped at the server limit. */
export function loadedPageIds(loadedIds: readonly string[]): string[] {
  const seen = new Set<string>();
  const ids: string[] = [];
  for (const id of loadedIds) {
    if (seen.has(id)) continue;
    seen.add(id);
    ids.push(id);
    if (ids.length === MAX_VISIBLE_SELECTION) break;
  }
  return ids;
}

export function clearSelection(): SelectionState {
  return NO_SELECTION;
}

export function matchingSelection(): SelectionState {
  return MATCHING_SELECTION;
}

/**
 * Build a visible selection from explicit ids. Ids that are not on the loaded page are
 * dropped, duplicates collapse, and the result follows page order up to 200 entries.
 */
export function visibleSelection(
  loadedIds: readonly string[],
  ids: readonly string[] = loadedIds,
): SelectionState {
  const page = loadedPageIds(loadedIds);
  const wanted = new Set(ids);
  const kept = page.filter((id) => wanted.has(id));
  return kept.length === 0 ? NO_SELECTION : { kind: 'visible', ids: kept };
}

/** Choosing the loaded-page scope selects every loaded document (at most 200). */
export function selectVisiblePage(loadedIds: readonly string[]): SelectionState {
  return visibleSelection(loadedIds, loadedIds);
}

/**
 * Switch a matching scope to the loaded page's rows, or normalise an existing visible
 * selection against the page. This is the banner's "limit to visible" action.
 */
export function limitToVisible(
  state: SelectionState,
  loadedIds: readonly string[],
): SelectionState {
  if (state.kind === 'matching') return selectVisiblePage(loadedIds);
  if (state.kind === 'visible') return visibleSelection(loadedIds, state.ids);
  return NO_SELECTION;
}

/**
 * Toggle one row. Matching scope ignores row toggles because its rows are disabled;
 * toggling a row outside the loaded page is ignored as well.
 */
export function toggleRow(
  state: SelectionState,
  id: string,
  loadedIds: readonly string[],
): SelectionState {
  if (state.kind === 'matching') return state;
  const page = loadedPageIds(loadedIds);
  if (!page.includes(id)) return state;
  const current = state.kind === 'visible' ? state.ids : [];
  const next = current.includes(id)
    ? current.filter((value) => value !== id)
    : [...current, id];
  return visibleSelection(loadedIds, next);
}

/** Check or clear every row on the loaded page; matching scope ignores the control. */
export function toggleAllVisible(
  state: SelectionState,
  loadedIds: readonly string[],
  checked: boolean,
): SelectionState {
  if (state.kind === 'matching') return state;
  return checked ? selectVisiblePage(loadedIds) : NO_SELECTION;
}

/**
 * Reconcile a preserved selection after the queue is reloaded. Filters, search and tabs
 * call clearSelection directly; this keeps a visible selection valid when rows disappear
 * and turns an empty matching set back into none.
 */
export function reconcileSelection(
  state: SelectionState,
  loadedIds: readonly string[],
  total: number,
): SelectionState {
  if (state.kind === 'none') return NO_SELECTION;
  if (state.kind === 'matching') return total > 0 ? MATCHING_SELECTION : NO_SELECTION;
  return visibleSelection(loadedIds, state.ids);
}

/** How many documents the selection covers: page ids, or every filter match. */
export function selectionCount(state: SelectionState, total: number): number {
  if (state.kind === 'none') return 0;
  if (state.kind === 'matching') return Math.max(total, 0);
  return state.ids.length;
}

/** Whether a row renders checked. Matching scope checks the whole loaded page. */
export function isRowSelected(state: SelectionState, id: string): boolean {
  if (state.kind === 'matching') return true;
  if (state.kind === 'visible') return state.ids.includes(id);
  return false;
}

/** True when every loaded row belongs to the visible selection. */
export function allLoadedSelected(
  state: SelectionState,
  loadedIds: readonly string[],
): boolean {
  const page = loadedPageIds(loadedIds);
  if (state.kind === 'matching') return page.length > 0;
  if (state.kind === 'none' || page.length === 0) return false;
  return page.every((id) => state.ids.includes(id));
}

/** The explicit ids of a visible selection; matching scope has none to approve. */
export function selectedVisibleIds(
  state: SelectionState,
  loadedIds: readonly string[],
): string[] {
  if (state.kind !== 'visible') return [];
  const normalized = visibleSelection(loadedIds, state.ids);
  return normalized.kind === 'visible' ? [...normalized.ids] : [];
}

/**
 * The selector body for POST /v1/documents/bulk/previews: ids for the loaded page, the
 * current queue filter for matching scope, or null when there is nothing to act on.
 */
export function selectorFor<F>(
  state: SelectionState,
  loadedIds: readonly string[],
  filters: F,
): { document_ids: string[] } | { filters: F } | null {
  if (state.kind === 'none') return null;
  if (state.kind === 'matching') return { filters };
  const ids = selectedVisibleIds(state, loadedIds);
  return ids.length === 0 ? null : { document_ids: ids };
}
