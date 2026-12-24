import { useMemo } from 'react';
import { create } from 'zustand';
import { restClient } from '../api/restClient';
import {
  matchesPageScope,
  underlaySource,
  type FormFieldItem,
  type FormFieldsResponse,
  type WritingRegion,
} from '../api/types';
import type { FormBlankView } from '../canvas/stageTypes';
import type { DocumentLayoutStoreState } from './slices/storeTypes';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

export interface FoundBlank extends FormFieldItem {
  checked: boolean;
}

interface FormFieldsState {
  /** The sheet the blanks were found on. They are shown only while the canvas shows it. */
  key: string | null;
  pageIndex: number;
  blanks: FoundBlank[];
  info: Pick<FormFieldsResponse, 'skew_deg' | 'truncated' | 'has_text'> | null;
  busy: boolean;

  detect: () => Promise<void>;
  /** Lays the file under the page as its background, then looks for blanks. */
  openForm: (file: File) => Promise<void>;
  toggle: (index: number) => void;
  setAll: (checked: boolean) => void;
  accept: () => void;
  discard: () => void;
}

type SheetState = Pick<
  DocumentLayoutStoreState,
  'config' | 'currentDoc' | 'layout' | 'currentPageIndex' | 'activePagePaths'
>;

function currentSheet(s: SheetState) {
  const source = underlaySource(s.config, s.currentDoc, s.layout, s.currentPageIndex);
  const page = {
    ...s.config.page,
    width_mm: s.activePagePaths?.widthMm || s.config.page.width_mm,
    height_mm: s.activePagePaths?.heightMm || s.config.page.height_mm,
  };
  return { source, page };
}

/** Changes whenever the form under the page, or its place on it, does. Null without a form. */
export function selectSheetKey(s: SheetState): string | null {
  const { source } = currentSheet(s);
  // From the settings: composing may round the size of the page without changing the sheet
  const { page } = s.config;
  if (!source.docId && !source.backgroundId) return null;
  return JSON.stringify([
    source.docId ?? source.backgroundId,
    source.pageIndex,
    page.width_mm,
    page.height_mm,
    page.underlay_fit,
    page.underlay_width_mm,
    page.underlay_height_mm,
    page.underlay_offset_x_mm,
    page.underlay_offset_y_mm,
  ]);
}

type Rect = Pick<WritingRegion, 'x_mm' | 'y_mm' | 'width_mm' | 'height_mm'>;

/** Whether a region already covers most of the blank, e.g. from looking for blanks before. */
export function isCovered(blank: Rect, regions: Rect[]): boolean {
  const area = blank.width_mm * blank.height_mm;
  return regions.some((r) => {
    const w =
      Math.min(blank.x_mm + blank.width_mm, r.x_mm + r.width_mm) - Math.max(blank.x_mm, r.x_mm);
    const h =
      Math.min(blank.y_mm + blank.height_mm, r.y_mm + r.height_mm) - Math.max(blank.y_mm, r.y_mm);
    return w > 0 && h > 0 && w * h > 0.5 * area;
  });
}

const NOTHING = { key: null, blanks: [] as FoundBlank[], info: null };
let requestSeq = 0;

export const useFormFieldsStore = create<FormFieldsState>((set, get) => ({
  ...NOTHING,
  pageIndex: 0,
  busy: false,

  detect: async () => {
    const state = useDocumentLayoutStore.getState();
    const key = selectSheetKey(state);
    if (key === null) return;
    const { source, page } = currentSheet(state);
    const seq = ++requestSeq;
    set({ ...NOTHING, busy: true });
    const vp = useViewportStore.getState();
    try {
      const found = await restClient.findFormFields({
        doc_id: source.docId,
        background_id: source.docId ? null : source.backgroundId,
        page_index: source.pageIndex,
        page,
      });
      if (seq !== requestSeq) return;
      if (found.fields.length === 0) {
        vp.pushToast('没有找到横线、方框或空单元格，可以在画布上手动框选', 'info');
        return;
      }
      const onPage = useDocumentLayoutStore
        .getState()
        .config.regions.filter((r) => matchesPageScope(r.page_scope, source.pageIndex));
      set({
        key,
        pageIndex: source.pageIndex,
        info: found,
        blanks: found.fields.map((f, i) => ({
          ...f,
          name: f.name || `空位 ${i + 1}`,
          checked: !isCovered(f.region, onPage),
        })),
      });
      vp.setShowUnderlay(true);
      if (vp.workspaceView === 'editor') vp.setWorkspaceView('canvas');
    } catch (err) {
      if (seq === requestSeq) {
        vp.pushToast(`识别失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    } finally {
      if (seq === requestSeq) set({ busy: false });
    }
  },

  openForm: async (file) => {
    const store = useDocumentLayoutStore.getState();
    // The size of the sheet comes from the file, not from the paper used so far
    const background = await store.uploadBackground(file, { width_mm: 210, height_mm: 297 });
    if (!background) return;
    store.assignBackgroundToSlot(background, 'uniform');
    if (store.config.mode === 'overlay') store.setMode('reflow');
    await useDocumentLayoutStore.getState().composeNow();
    await get().detect();
  },

  toggle: (index) =>
    set((s) => ({
      blanks: s.blanks.map((b, i) => (i === index ? { ...b, checked: !b.checked } : b)),
    })),

  setAll: (checked) => set((s) => ({ blanks: s.blanks.map((b) => ({ ...b, checked })) })),

  accept: () => {
    const { blanks, pageIndex } = get();
    const chosen = blanks.filter((b) => b.checked);
    if (chosen.length === 0) return;
    useDocumentLayoutStore.getState().addRegions(
      chosen.map((b) => ({ ...b.region, name: b.name, role: 'field', page_scope: String(pageIndex + 1) })),
    );
    set(NOTHING);
    useViewportStore.getState().pushToast(`已生成 ${chosen.length} 个书写区域`, 'success');
  },

  discard: () => set(NOTHING),
}));

const NO_BLANKS: FormBlankView[] = [];

/** The blanks to draw on the canvas: none once another sheet is shown. */
export function useShownFormFields(): FormBlankView[] {
  const sheet = useDocumentLayoutStore(selectSheetKey);
  const key = useFormFieldsStore((s) => s.key);
  const blanks = useFormFieldsStore((s) => s.blanks);
  return useMemo(
    () =>
      key !== null && key === sheet
        ? blanks.map((b) => ({ rect: b.region, name: b.name, checked: b.checked }))
        : NO_BLANKS,
    [blanks, key, sheet],
  );
}
