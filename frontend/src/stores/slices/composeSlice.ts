import { restClient } from '../../api/restClient';
import { normalizeLayoutConfig, templatePageIndex, type PlacedBlockBox } from '../../api/types';
import { decodeF32Paths, type DecodedPagePaths } from '../../canvas/f32PathDecoder';
import { remakeCleanedLayout } from '../cleanedLayout';
import { isJobRunning } from '../loadStoredLayout';
import { useMachineStore } from '../useMachineStore';
import { useViewportStore } from '../useViewportStore';
import { useWriterStore } from '../useWriterStore';
import {
  cancelPendingCompose,
  currentComposeSeq,
  enforceUniformSSOT,
  nextComposeSeq,
  waitForLayoutTask,
  type ComposeSlice,
  type DocLayoutSliceCreator,
  type DocumentLayoutStoreState,
} from './storeTypes';

const MAX_PAGE_CACHE_ENTRIES = 24;
/** A copybook is made apart from the workbench: neither document nor settings on it belong together. */
const COPYBOOK_DOC_ID = '__copybook__';

/** The document a stored layout was made from; empty when it is gone or there never was one. */
async function readLayoutSource(docId: string) {
  const documents = await restClient.listDocuments();
  if (documents.some((d) => d.doc_id === docId)) {
    const [currentDoc, { blocks }, { markdown }] = await Promise.all([
      restClient.getDocument(docId),
      restClient.getDocumentBlocks(docId),
      restClient.getDocumentMarkdown(docId),
    ]);
    return { documents, currentDoc, blocks, markdown };
  }
  return { documents, currentDoc: null, blocks: [], markdown: '' };
}

/**
 * The canvas, frame checks and paper changes must keep using the layout that is being written.
 * Notes that something has changed instead; true if composing has to wait for the job.
 */
function deferToJob(store: Pick<DocumentLayoutStoreState, 'composeAfterJob' | 'layout'>): boolean {
  const running = isJobRunning();
  if (!running && useMachineStore.getState().busyAction !== 'startJob') return false;
  // Nothing is shown yet while the page is opening; that is not a change by the user.
  if (running && store.layout && !store.composeAfterJob) {
    useViewportStore.getState().pushToast('正在书写，改动会在写完后重新排版', 'info');
  }
  return true;
}

export const createComposeSlice: DocLayoutSliceCreator<ComposeSlice> = (set, get) => ({
  layout: null,
  currentPageIndex: 0,
  pagePathsCache: {},
  activePagePaths: null,
  composing: false,
  composeAfterJob: false,

  composeNow: async (overrideWriterId) => {
    const waits = deferToJob(get());
    set({ composeAfterJob: waits });
    if (waits) return;
    const doc = get().currentDoc;
    const cfg = get().config;
    const hasActiveFields = cfg.regions.some(
      (r) => r.enabled && r.role === 'field' && r.text.trim().length > 0,
    );
    if (!doc && !hasActiveFields) {
      set({ layout: null, activePagePaths: null, pagePathsCache: {}, composing: false });
      return;
    }
    const writerId =
      overrideWriterId !== undefined
        ? overrideWriterId
        : useWriterStore.getState().activeWriterId;

    const mySeq = nextComposeSeq();
    set({ composing: true });

    try {
      const created = await restClient.createLayout(doc ? doc.doc_id : null, writerId, cfg);
      if (created.task_id) {
        await waitForLayoutTask(created.task_id, () => mySeq === currentComposeSeq());
      }
      if (mySeq !== currentComposeSeq()) return;

      const detail = await restClient.getLayout(created.layout_id);
      if (mySeq !== currentComposeSeq()) return;
      if (deferToJob(get())) {
        set({ composeAfterJob: true }); // writing was started in the meantime
        return;
      }

      // Coming from a filled-in name list, stay on the page of the template that was shown.
      const shownPage = templatePageIndex(get().layout, get().currentPageIndex);
      const nextPageIdx = Math.min(shownPage, Math.max(0, detail.page_count - 1));
      set({ layout: detail, currentPageIndex: nextPageIdx });
      await get().ensurePagePaths(detail.layout_id, nextPageIdx);
    } catch (err) {
      if (mySeq === currentComposeSeq()) {
        useViewportStore
          .getState()
          .pushToast(`排版计算失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    } finally {
      if (mySeq === currentComposeSeq()) {
        set({ composing: false });
      }
    }
  },

  showLayout: async (layoutId, pageIndex, withSource = false) => {
    if (withSource || get().layout?.layout_id !== layoutId) {
      cancelPendingCompose();
      const mySeq = nextComposeSeq(); // supersede any compose still in flight
      const detail = await restClient.getLayout(layoutId);
      const source =
        withSource && detail.doc_id !== COPYBOOK_DOC_ID ? await readLayoutSource(detail.doc_id) : null;
      if (mySeq !== currentComposeSeq()) return;
      set({
        layout: detail,
        activePagePaths: null,
        composing: false,
        ...(source && {
          ...source,
          config: enforceUniformSSOT(normalizeLayoutConfig(detail.config)),
          composeAfterJob: false,
        }),
      });
      if (source && detail.config.mode === 'overlay') useViewportStore.getState().setShowUnderlay(true);
    }
    await get().setCurrentPageIndex(pageIndex);
  },

  setCurrentPageIndex: async (pageIndex) => {
    const layout = get().layout;
    if (!layout) return;
    const clamped = Math.max(0, Math.min(layout.page_count - 1, pageIndex));
    set({ currentPageIndex: clamped });
    // Keep selectedObjectId intact so cross-page Editor <-> Canvas jump keeps block highlighted
    useViewportStore.getState().setSelectedBlockId(null);
    await get().ensurePagePaths(layout.layout_id, clamped);
  },

  ensurePagePaths: async (layoutId, pageIndex) => {
    const key = `${layoutId}:${pageIndex}`;
    const cache = get().pagePathsCache;
    const cached = cache[key];
    if (cached) {
      const cur = get();
      const keys = Object.keys(cache);
      const isMostRecent = keys[keys.length - 1] === key;
      if (!isMostRecent) {
        const refreshed = { ...cache };
        delete refreshed[key];
        refreshed[key] = cached;
        set({
          pagePathsCache: refreshed,
          activePagePaths:
            cur.layout?.layout_id === layoutId && cur.currentPageIndex === pageIndex
              ? cached
              : cur.activePagePaths,
        });
      } else if (cur.layout?.layout_id === layoutId && cur.currentPageIndex === pageIndex) {
        set({ activePagePaths: cached });
      }
      return cached;
    }

    try {
      const res = await restClient.getPagePathsF32(layoutId, pageIndex);
      const decoded = decodeF32Paths(res.buffer, {
        widthMm: res.widthMm,
        heightMm: res.heightMm,
        bbox: res.bbox,
        penRuns: res.penRuns,
      });
      set((s) => {
        const nextCache: Record<string, DecodedPagePaths> = { ...s.pagePathsCache };
        delete nextCache[key];
        nextCache[key] = decoded;
        const keys = Object.keys(nextCache);
        while (keys.length > MAX_PAGE_CACHE_ENTRIES) {
          const oldest = keys.shift();
          if (oldest) delete nextCache[oldest];
        }
        return {
          pagePathsCache: nextCache,
          activePagePaths:
            s.layout?.layout_id === layoutId && s.currentPageIndex === pageIndex
              ? decoded
              : s.activePagePaths,
        };
      });
      return decoded;
    } catch (err) {
      if (remakeCleanedLayout(err, layoutId)) return null;
      useViewportStore
        .getState()
        .pushToast(`拉取路径数据失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return null;
    }
  },

  focusBlockOnCanvas: async (blockId) => {
    const { layout, blocks, setCurrentPageIndex } = get();
    const vp = useViewportStore.getState();
    if (vp.workspaceView === 'editor') {
      vp.setWorkspaceView('split');
    }
    vp.setSelectedObjectId(blockId);

    const pages = layout?.pages ?? [];
    let placed: PlacedBlockBox | undefined;
    let targetPage = -1;
    for (const p of pages) {
      const hit = p.placed_blocks?.find((pb) => pb.block_id === blockId);
      if (hit) {
        placed = hit;
        targetPage = p.page_index;
        break;
      }
    }

    const rawBlk = blocks.find((b) => b.block_id === blockId);
    if (!placed && rawBlk) {
      const snippet = (
        rawBlk.latex ||
        (rawBlk.inlines ?? [])
          .map((i) => (i.t === 'text' ? i.text : i.t === 'math' ? i.latex : ' '))
          .join('')
      )
        .replace(/\s+/g, '')
        .slice(0, 12);
      if (snippet.length >= 2) {
        for (const p of pages) {
          const hit = p.placed_blocks?.find((pb) =>
            pb.label.replace(/\s+/g, '').includes(snippet),
          );
          if (hit) {
            placed = hit;
            targetPage = p.page_index;
            break;
          }
        }
      }
    }

    if (placed && targetPage >= 0) {
      if (get().currentPageIndex !== targetPage) {
        await setCurrentPageIndex(targetPage);
      } else {
        await get().ensurePagePaths(layout!.layout_id, targetPage);
      }
      useViewportStore.getState().requestCameraFocus({
        pageIndex: targetPage,
        bboxMm: placed.bbox_mm,
        blockId,
        maxZoom: 2.2,
      });
      return;
    }

    if (rawBlk && typeof rawBlk.page_index === 'number') {
      const pIdx = Math.max(0, Math.min((layout?.page_count ?? 1) - 1, rawBlk.page_index));
      if (get().currentPageIndex !== pIdx) {
        await setCurrentPageIndex(pIdx);
      }
      useViewportStore.getState().requestCameraFocus({
        pageIndex: pIdx,
        bboxMm: rawBlk.bbox_mm ?? [20, 40, 180, 60],
        blockId,
        maxZoom: 2.0,
      });
      return;
    }

    vp.pushToast('该内容块尚未在当前排版页生成定位框', 'info');
  },

  focusMissingGlyph: async (mg) => {
    const vp = useViewportStore.getState();
    vp.setShowMissingGlyphs(true);
    vp.setActiveMissingGlyphId(mg.id);
    if (mg.block_id) {
      vp.setSelectedObjectId(mg.block_id);
    }
    if (vp.workspaceView === 'editor') {
      vp.setWorkspaceView('split');
    }
    if (get().currentPageIndex !== mg.page_index) {
      await get().setCurrentPageIndex(mg.page_index);
    }
    useViewportStore.getState().requestCameraFocus({
      pageIndex: mg.page_index,
      bboxMm: mg.bbox_mm,
      missingId: mg.id,
      blockId: mg.block_id || undefined,
      color: '#DC2626',
      maxZoom: 2.8,
    });
  },
});
