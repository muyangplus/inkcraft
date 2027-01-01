import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { JobEventData, QueueItem, WriteQueue } from '../api/types';
import { duplexOrder } from '../utils/duplex';
import { isJobRunning } from './loadStoredLayout';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore, watchJobStart } from './useMachineStore';
import { useSelectionStore } from './useSelectionStore';
import { useViewportStore } from './useViewportStore';

interface QueueStoreState {
  items: QueueItem[];
  nextItemId: string | null;
  /** The next document goes on with the zero point of the one before. */
  keepsZero: boolean;
  busy: boolean;

  sync: () => Promise<void>;
  add: (layoutId: string, pageIndices: number[], duplex: boolean) => Promise<void>;
  /** Swap a waiting item with the waiting one before (-1) or after it (1). */
  move: (itemId: string, by: -1 | 1) => Promise<void>;
  remove: (itemId: string) => Promise<void>;
  writeAgain: (itemId: string) => Promise<void>;
  clearWritten: () => Promise<void>;
  /** Write the next item. The operator has changed the paper. */
  start: (itemId: string) => Promise<void>;
  handleJobEvent: (ev: JobEventData) => void;
}

export function firstPageOf(item: QueueItem): number {
  return (item.duplex ? duplexOrder(item.page_indices) : item.page_indices)[0] ?? 0;
}

/** What was on the canvas before the queue put its own layouts there; null when nothing was. */
interface Own {
  layoutId: string | null;
  pageIndex: number;
}

/** The person may be preparing another document meanwhile, so the canvas goes back to it. */
let own: Own | null = null;

async function giveCanvasBack(): Promise<void> {
  const back = own;
  own = null;
  const { composing, composeAfterJob } = useDocumentLayoutStore.getState();
  // Changed settings are composed anew, which replaces the canvas and must not be cut off here.
  if (!back || composing || composeAfterJob) return;
  if (back.layoutId === null) {
    useDocumentLayoutStore.setState({ layout: null, activePagePaths: null, currentPageIndex: 0 });
    return;
  }
  await useDocumentLayoutStore.getState().showLayout(back.layoutId, back.pageIndex).catch(() => undefined);
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export const useQueueStore = create<QueueStoreState>((set, get) => {
  const apply = (queue: WriteQueue) =>
    set({ items: queue.items, nextItemId: queue.next_item_id, keepsZero: queue.keeps_zero });

  const change = async (request: () => Promise<WriteQueue>, failed: string) => {
    if (get().busy) return false;
    set({ busy: true });
    try {
      apply(await request());
      return true;
    } catch (err) {
      useViewportStore.getState().pushToast(`${failed}: ${message(err)}`, 'error');
      void get().sync();
      return false;
    } finally {
      set({ busy: false });
    }
  };

  return {
    items: [],
    nextItemId: null,
    keepsZero: false,
    busy: false,

    sync: async () => {
      try {
        apply(await restClient.getQueue());
      } catch {
        // The next event or reconnect brings it back.
      }
    },

    add: async (layoutId, pageIndices, duplex) => {
      const added = await change(
        () => restClient.addToQueue({ layout_id: layoutId, page_indices: pageIndices, duplex }),
        '加入队列失败',
      );
      if (!added) return;
      const waiting = get().items.filter((i) => i.status === 'waiting').length;
      useViewportStore
        .getState()
        .pushToast(`已加入书写队列，共 ${waiting} 份待写。之后再改文稿，不影响队列里的这一份`, 'success');
    },

    move: async (itemId, by) => {
      const ids = get().items.filter((i) => i.status === 'waiting').map((i) => i.item_id);
      const from = ids.indexOf(itemId);
      const to = from + by;
      if (from < 0 || to < 0 || to >= ids.length) return;
      [ids[from], ids[to]] = [ids[to], ids[from]];
      await change(() => restClient.reorderQueue(ids), '调整顺序失败');
    },

    remove: async (itemId) => void (await change(() => restClient.removeFromQueue(itemId), '移除失败')),
    writeAgain: async (itemId) =>
      void (await change(() => restClient.writeQueueItemAgain(itemId), '重新排队失败')),
    clearWritten: async () => void (await change(() => restClient.clearWrittenFromQueue(), '清除失败')),

    start: async (itemId) => {
      const item = get().items.find((i) => i.item_id === itemId);
      if (!item || get().busy || isJobRunning()) return;
      const doc = useDocumentLayoutStore.getState();
      const page = firstPageOf(item);
      set({ busy: true });
      useMachineStore.setState({ busyAction: 'startJob' });
      try {
        // Showing another layout cancels a compose under way
        if (doc.composing) useDocumentLayoutStore.setState({ composeAfterJob: true });
        own ??= { layoutId: doc.layout?.layout_id ?? null, pageIndex: doc.currentPageIndex };
        await doc.showLayout(item.layout_id, page);
        useSelectionStore.getState().clear();
        const hasEnded = watchJobStart();
        const res = await restClient.startQueueItem(itemId);
        if (hasEnded(res.job_id)) return;
        useMachineStore.setState({
          activeJobId: res.job_id,
          jobState: res.job_state,
          activeJobPageIndex: res.page_index,
          activeJobPageCount: item.page_indices.length,
          recoverableJob: null,
        });
        const vp = useViewportStore.getState();
        if (vp.activeModal === 'queue') vp.openModal(null);
      } catch (err) {
        useViewportStore.getState().pushToast(`启动书写失败: ${message(err)}`, 'error');
        await giveCanvasBack();
      } finally {
        useMachineStore.setState({ busyAction: null });
        set({ busy: false });
        void get().sync();
      }
    },

    handleJobEvent: (ev) => {
      if (!['started', 'job_done', 'aborted', 'failed', 'estop', 'alarm'].includes(ev.event)) return;
      void get().sync();
      if (ev.event === 'started') return;
      void giveCanvasBack();
      const vp = useViewportStore.getState();
      // Do not take away a window the person is working in; the notice names the next document
      if (ev.event === 'job_done' && ev.next_in_queue && vp.activeModal === null) vp.openModal('queue');
    },
  };
});
