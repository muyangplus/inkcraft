import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { AlignmentState, Vec2 } from '../api/types';
import type { AlignmentMarkView } from '../canvas/stageTypes';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

export type MarkIndex = 0 | 1;
type Points = [Vec2 | null, Vec2 | null];

interface AlignmentStoreState {
  /** The guide is shown in the machine panel. */
  open: boolean;
  /** Where the user clicked on the page. They outlive a lost zero, the recorded pen positions do not. */
  points: Points;
  /** The mark a click on the canvas sets while the `pick_mark` tool is active. */
  pickIndex: MarkIndex;
  state: AlignmentState | null;
  busy: boolean;

  setOpen: (open: boolean) => void;
  startPicking: (index: MarkIndex) => void;
  setPoint: (point: Vec2) => void;
  refresh: () => Promise<void>;
  /** The pen stands on this mark of the real sheet now. */
  record: (index: MarkIndex) => Promise<void>;
  confirm: () => Promise<void>;
  clear: () => Promise<void>;
}

/** Whether the backend holds a pen position for exactly this page point. */
export function isRecorded(
  state: AlignmentState | null,
  index: number,
  point: Vec2 | null,
): boolean {
  const mark = state?.marks.find((m) => m.index === index);
  return Boolean(point && mark && mark.page.x === point.x && mark.page.y === point.y);
}

export function alignmentMarkViews(points: Points, state: AlignmentState | null): AlignmentMarkView[] {
  return points.flatMap((p, index) =>
    p ? [{ index, x: p.x, y: p.y, recorded: isRecorded(state, index, p) }] : [],
  );
}

function currentPageSize(): { width: number; height: number } {
  const { activePagePaths, config } = useDocumentLayoutStore.getState();
  return {
    width: activePagePaths?.widthMm || config.page.width_mm,
    height: activePagePaths?.heightMm || config.page.height_mm,
  };
}

let requestSeq = 0;

export const useAlignmentStore = create<AlignmentStoreState>((set, get) => {
  /** Runs a request; only the newest answer is kept. */
  const run = async (failure: string, request: () => Promise<AlignmentState>): Promise<boolean> => {
    const seq = ++requestSeq;
    set({ busy: true });
    try {
      const state = await request();
      if (seq === requestSeq) set({ state });
      return true;
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`${failure}: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    } finally {
      if (seq === requestSeq) set({ busy: false });
    }
  };

  const stopPicking = () => {
    const vp = useViewportStore.getState();
    if (vp.stageTool === 'pick_mark') vp.setStageTool('pan');
  };

  return {
    open: false,
    points: [null, null],
    pickIndex: 0,
    state: null,
    busy: false,

    setOpen: (open) => {
      set({ open });
      if (!open) stopPicking();
    },

    startPicking: (pickIndex) => {
      const vp = useViewportStore.getState();
      set({ pickIndex });
      // The canvas is not mounted in the full-page editor
      if (vp.workspaceView === 'editor') vp.setWorkspaceView('split');
      vp.setStageTool('pick_mark');
    },

    setPoint: (point) => {
      const { points, pickIndex } = get();
      const next: Points = pickIndex === 0 ? [point, points[1]] : [points[0], point];
      set({ points: next });
      if (pickIndex === 0 && !next[1]) set({ pickIndex: 1 });
      else stopPicking();
    },

    refresh: async () => {
      const seq = ++requestSeq;
      try {
        const state = await restClient.getAlignment();
        if (seq === requestSeq) set({ state, busy: false });
      } catch {
        if (seq === requestSeq) set({ busy: false });
      }
    },

    record: async (index) => {
      const point = get().points[index];
      if (!point) return;
      const page = currentPageSize();
      await run('记录对位点失败', () =>
        restClient.recordAlignmentMark(index, {
          x_mm: point.x,
          y_mm: point.y,
          page_width_mm: page.width,
          page_height_mm: page.height,
        }),
      );
    },

    confirm: async () => {
      if (await run('启用对位失败', () => restClient.confirmAlignment())) {
        // Closing also keeps a stray third click off the jog buttons, which would move up here
        get().setOpen(false);
        set({ points: [null, null] });
        useViewportStore.getState().pushToast('已对位，先试跑外框核对一遍再书写', 'success');
      }
    },

    clear: async () => {
      if (await run('清除对位失败', () => restClient.clearAlignment())) {
        set({ points: [null, null] });
        useViewportStore.getState().pushToast('已清除纸张对位，恢复按 0 点定位', 'info');
      }
    },
  };
});
