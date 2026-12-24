import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { DrawingInfo } from '../api/types';
import { errorText } from '../utils/waitForTask';
import { selectTemplatePageIndex, useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

const WIDTH_MM = 45;
const MAX_HEIGHT_MM = 45;

interface DrawingStoreState {
  drawings: DrawingInfo[];
  /** False until the list was read once: only then can a drawing be called missing */
  loaded: boolean;
  fetch: () => Promise<void>;
  save: (name: string, strokes: number[][]) => Promise<DrawingInfo | null>;
  importSvg: (file: File) => Promise<void>;
  rename: (drawingId: string, name: string) => Promise<void>;
  remove: (drawingId: string) => Promise<void>;
  /** Puts the drawing on the shown page, near the bottom right corner, where signatures go. */
  place: (drawing: DrawingInfo) => void;
}

const fail = (what: string, err: unknown) =>
  useViewportStore.getState().pushToast(`${what}：${errorText(err)}`, 'error');

const withFirst = (list: DrawingInfo[], drawing: DrawingInfo) => [
  drawing,
  ...list.filter((d) => d.drawing_id !== drawing.drawing_id),
];

export const useDrawingStore = create<DrawingStoreState>((set) => ({
  drawings: [],
  loaded: false,

  fetch: async () => {
    try {
      set({ drawings: (await restClient.listDrawings()).drawings, loaded: true });
    } catch (err) {
      fail('读取签名与图形失败', err);
    }
  },

  save: async (name, strokes) => {
    try {
      const { drawing } = await restClient.createDrawing({ name, strokes });
      set((s) => ({ drawings: withFirst(s.drawings, drawing) }));
      return drawing;
    } catch (err) {
      fail('没有保存', err);
      return null;
    }
  },

  importSvg: async (file) => {
    try {
      const res = await restClient.importSvgDrawing(file);
      set((s) => ({ drawings: withFirst(s.drawings, res.drawing) }));
      const notes = [
        res.filled_shapes > 0 && `${res.filled_shapes} 个填充图形只写轮廓`,
        res.skipped_texts > 0 && `${res.skipped_texts} 处文字没有导入，需先在绘图软件里转成路径`,
      ].filter(Boolean);
      useViewportStore
        .getState()
        .pushToast(`已导入「${res.drawing.name}」${notes.length ? `；${notes.join('；')}` : ''}`, notes.length ? 'warn' : 'success');
    } catch (err) {
      fail('导入 SVG 失败', err);
    }
  },

  rename: async (drawingId, name) => {
    try {
      const { drawing } = await restClient.renameDrawing(drawingId, name);
      set((s) => ({ drawings: s.drawings.map((d) => (d.drawing_id === drawingId ? drawing : d)) }));
    } catch (err) {
      fail('改名失败', err);
    }
  },

  remove: async (drawingId) => {
    try {
      await restClient.deleteDrawing(drawingId);
      set((s) => ({ drawings: s.drawings.filter((d) => d.drawing_id !== drawingId) }));
    } catch (err) {
      fail('删除失败', err);
    }
  },

  place: (drawing) => {
    const store = useDocumentLayoutStore.getState();
    const { width_mm: pw, height_mm: ph, margins_mm: m } = store.config.page;
    // A straight line has no height, but a region needs some
    const ratio = drawing.height / Math.max(drawing.width, 1);
    const scale = Math.min(1, MAX_HEIGHT_MM / (WIDTH_MM * ratio || 1));
    const w = Math.max(4, Math.min(WIDTH_MM * scale, pw - 8));
    const h = Math.max(3, Math.min(WIDTH_MM * ratio * scale, ph - 8));
    const round = (v: number) => Number(Math.max(0, v).toFixed(1));
    store.addRegion({
      name: drawing.name,
      role: 'field',
      drawing_id: drawing.drawing_id,
      page_scope: String(selectTemplatePageIndex(store) + 1),
      x_mm: round(pw - m.right - w),
      y_mm: round(ph - m.bottom - h),
      width_mm: round(w),
      height_mm: round(h),
      align: 'center',
      valign: 'middle',
    });
  },
}));
