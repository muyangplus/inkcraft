import { useMemo } from 'react';
import { create } from 'zustand';
import type { DecodedPagePaths } from '../canvas/f32PathDecoder';
import { strokesInRect, subsetPaths, type RectMm } from '../canvas/strokeSelection';
import { isJobRunning } from './loadStoredLayout';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';

export type SelectMode = 'replace' | 'add' | 'remove';

interface SelectionStoreState {
  /**
   * Strokes to write on their own, ascending, counted as in the page paths. They belong to one page
   * of one layout: on any other page, and once the page is composed anew, they mean nothing.
   */
  selection: { layoutId: string; pageIndex: number; strokes: number[] } | null;
  mode: SelectMode;

  setMode: (mode: SelectMode) => void;
  setSelection: (layoutId: string, pageIndex: number, strokes: number[] | null) => void;
  selectRect: (rect: RectMm, mode?: SelectMode) => void;
  clear: () => void;
}

export const useSelectionStore = create<SelectionStoreState>((set, get) => ({
  selection: null,
  mode: 'replace',

  setMode: (mode) => set({ mode }),
  setSelection: (layoutId, pageIndex, strokes) =>
    set({ selection: strokes && strokes.length > 0 ? { layoutId, pageIndex, strokes } : null }),

  selectRect: (rect, mode = get().mode) => {
    const { layout, currentPageIndex, activePagePaths } = useDocumentLayoutStore.getState();
    if (!layout || !activePagePaths || isJobRunning()) return;
    const inside = strokesInRect(activePagePaths, rect);
    const before = mode === 'replace' ? [] : (selectedStrokes(layout.layout_id, currentPageIndex) ?? []);
    const strokes = new Set(before);
    for (const i of inside) {
      if (mode === 'remove') strokes.delete(i);
      else strokes.add(i);
    }
    get().setSelection(layout.layout_id, currentPageIndex, [...strokes].sort((a, b) => a - b));
  },

  clear: () => set({ selection: null }),
}));

export function selectedStrokes(layoutId: string | undefined, pageIndex: number): number[] | null {
  const { selection } = useSelectionStore.getState();
  return selection?.layoutId === layoutId && selection?.pageIndex === pageIndex ? selection.strokes : null;
}

/** The selection on the page on screen, with its paths once they are loaded. */
export function usePageSelection(): { strokes: number[]; paths: DecodedPagePaths | null } | null {
  const layoutId = useDocumentLayoutStore((s) => s.layout?.layout_id);
  const pageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const pagePaths = useDocumentLayoutStore((s) => s.activePagePaths);
  const selection = useSelectionStore((s) => s.selection);
  return useMemo(() => {
    if (!selection || selection.layoutId !== layoutId || selection.pageIndex !== pageIndex) return null;
    return { strokes: selection.strokes, paths: pagePaths && subsetPaths(pagePaths, selection.strokes) };
  }, [selection, layoutId, pageIndex, pagePaths]);
}
