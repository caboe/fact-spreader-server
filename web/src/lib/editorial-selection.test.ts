import { describe, expect, it } from 'vitest';
import {
  MAX_VISIBLE_SELECTION,
  NO_SELECTION,
  allLoadedSelected,
  clearSelection,
  isRowSelected,
  limitToVisible,
  loadedPageIds,
  matchingSelection,
  reconcileSelection,
  selectedVisibleIds,
  selectionCount,
  selectorFor,
  selectVisiblePage,
  toggleAllVisible,
  toggleRow,
  visibleSelection,
} from './editorial-selection';

const PAGE = ['doc_a', 'doc_b', 'doc_c'];

describe('editorial selection scopes', () => {
  it('starts with no selection and exposes exactly the three kinds', () => {
    expect(NO_SELECTION.kind).toBe('none');
    expect(matchingSelection().kind).toBe('matching');
    expect(selectVisiblePage(PAGE).kind).toBe('visible');
    expect(selectionCount(NO_SELECTION, 99)).toBe(0);
    expect(selectionCount(matchingSelection(), 99)).toBe(99);
    expect(clearSelection()).toEqual(NO_SELECTION);
  });

  it('chooses the loaded page or all matches up front without checking rows first', () => {
    expect(selectVisiblePage(PAGE)).toEqual({ kind: 'visible', ids: PAGE });
    expect(matchingSelection()).toEqual({ kind: 'matching' });
    expect(allLoadedSelected(selectVisiblePage(PAGE), PAGE)).toBe(true);
    expect(allLoadedSelected(NO_SELECTION, PAGE)).toBe(false);
  });

  it('keeps visible ids on the loaded page, in page order and capped at 200', () => {
    expect(visibleSelection(PAGE, ['doc_c', 'doc_x', 'doc_a', 'doc_c'])).toEqual({
      kind: 'visible',
      ids: ['doc_a', 'doc_c'],
    });
    expect(visibleSelection(PAGE, ['doc_x'])).toEqual(NO_SELECTION);
    const many = Array.from({ length: 250 }, (_, index) => `doc_${index}`);
    const selected = selectVisiblePage(many);
    expect(selected.kind).toBe('visible');
    if (selected.kind === 'visible') {
      expect(selected.ids).toHaveLength(MAX_VISIBLE_SELECTION);
      expect(selected.ids[0]).toBe('doc_0');
      expect(selected.ids.at(-1)).toBe('doc_199');
    }
    expect(loadedPageIds(['a', 'a', 'b'])).toEqual(['a', 'b']);
  });

  it('never infers matching scope from checking every row', () => {
    let state = NO_SELECTION;
    for (const id of PAGE) state = toggleRow(state, id, PAGE);
    expect(state).toEqual({ kind: 'visible', ids: PAGE });
    expect(state.kind).not.toBe('matching');
    expect(selectionCount(state, 500)).toBe(3);
    expect(toggleAllVisible(state, PAGE, true)).toEqual({ kind: 'visible', ids: PAGE });
    expect(toggleAllVisible(state, PAGE, false)).toEqual(NO_SELECTION);
  });

  it('toggles rows only in visible scope and ignores rows outside the page', () => {
    let state = toggleRow(NO_SELECTION, 'doc_b', PAGE);
    expect(state).toEqual({ kind: 'visible', ids: ['doc_b'] });
    expect(toggleRow(state, 'doc_x', PAGE)).toEqual(state);
    state = toggleRow(state, 'doc_a', PAGE);
    expect(state).toEqual({ kind: 'visible', ids: ['doc_a', 'doc_b'] });
    state = toggleRow(state, 'doc_b', PAGE);
    expect(state).toEqual({ kind: 'visible', ids: ['doc_a'] });
    expect(toggleRow(matchingSelection(), 'doc_a', PAGE)).toEqual(matchingSelection());
    expect(toggleAllVisible(matchingSelection(), PAGE, false)).toEqual(matchingSelection());
  });

  it('disables row selection in matching scope and limits it to the loaded page', () => {
    const state = matchingSelection();
    expect(isRowSelected(state, 'any_id')).toBe(true);
    expect(selectionCount(state, 900)).toBe(900);
    const limited = limitToVisible(state, PAGE);
    expect(limited).toEqual({ kind: 'visible', ids: PAGE });
    expect(selectionCount(limited, 900)).toBe(3);
    expect(limitToVisible(NO_SELECTION, PAGE)).toEqual(NO_SELECTION);
    expect(limitToVisible({ kind: 'visible', ids: ['doc_b'] }, PAGE)).toEqual({
      kind: 'visible',
      ids: ['doc_b'],
    });
  });

  it('clears on context changes and reconciles only preserved selections', () => {
    // A filter, search or tab change calls clearSelection; nothing survives it.
    expect(clearSelection()).toEqual(NO_SELECTION);
    // A background refresh may keep a selection, but drops rows that left the page.
    expect(reconcileSelection({ kind: 'visible', ids: ['doc_a', 'doc_b'] }, ['doc_b'], 1)).toEqual({
      kind: 'visible',
      ids: ['doc_b'],
    });
    expect(reconcileSelection({ kind: 'visible', ids: ['doc_a'] }, ['doc_b'], 1)).toEqual(
      NO_SELECTION,
    );
    expect(reconcileSelection(matchingSelection(), PAGE, 10)).toEqual(matchingSelection());
    expect(reconcileSelection(matchingSelection(), [], 0)).toEqual(NO_SELECTION);
  });

  it('separates the visible-only approval ids from the bulk selector', () => {
    expect(selectedVisibleIds({ kind: 'visible', ids: ['doc_b'] }, PAGE)).toEqual(['doc_b']);
    expect(selectedVisibleIds(matchingSelection(), PAGE)).toEqual([]);
    expect(selectedVisibleIds(NO_SELECTION, PAGE)).toEqual([]);
    const filters = { state: 'warning' };
    expect(selectorFor(NO_SELECTION, PAGE, filters)).toBeNull();
    expect(selectorFor(visibleSelection(PAGE, ['doc_b', 'doc_x']), PAGE, filters)).toEqual({
      document_ids: ['doc_b'],
    });
    expect(selectorFor(matchingSelection(), PAGE, filters)).toEqual({ filters });
    expect(selectorFor(visibleSelection(PAGE, ['doc_x']), PAGE, filters)).toBeNull();
  });
});
