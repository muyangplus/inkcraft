import { create } from 'zustand';
import { restClient } from '../api/restClient';
import { normalizeLayoutConfig, type LayoutHandoff } from '../api/types';
import { cancelPendingCompose, enforceUniformSSOT } from './slices/storeTypes';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';
import { useWriterStore } from './useWriterStore';

interface HandoffStoreState {
  /** Layout an AI assistant sent over, waiting for the person to open or ignore it. */
  handoff: LayoutHandoff | null;
  opening: boolean;

  setHandoff: (handoff: LayoutHandoff | null) => void;
  syncHandoff: () => Promise<void>;
  openHandoff: () => Promise<void>;
  dismissHandoff: () => Promise<void>;
}

/** Load the handed-over document, settings and layout together, so later edits start from them. */
async function loadHandoff(handoff: LayoutHandoff): Promise<void> {
  const [layout, doc, blocks, markdown, documents] = await Promise.all([
    restClient.getLayout(handoff.layout_id),
    restClient.getDocument(handoff.doc_id),
    restClient.getDocumentBlocks(handoff.doc_id),
    restClient.getDocumentMarkdown(handoff.doc_id),
    restClient.listDocuments(),
  ]);

  const writers = useWriterStore.getState();
  if (
    writers.activeWriterId !== layout.writer_id &&
    writers.writers.some((w) => w.writer_id === layout.writer_id)
  ) {
    // Set locally first: the server's writer.changed event would otherwise recompose the old document.
    writers.setActiveWriterLocal(layout.writer_id);
    await restClient.setActiveWriter(layout.writer_id);
  }

  cancelPendingCompose();
  const vp = useViewportStore.getState();
  vp.setSelectedBlockId(null);
  vp.setSelectedObjectId(null);
  vp.setActiveMissingGlyphId(null);
  useDocumentLayoutStore.setState({
    documents,
    currentDoc: doc,
    blocks: blocks.blocks,
    markdown: markdown.markdown,
    config: enforceUniformSSOT(normalizeLayoutConfig(layout.config)),
    layout,
    activePagePaths: null,
    currentPageIndex: 0,
    composing: false,
  });
  if (vp.workspaceView === 'editor') vp.setWorkspaceView('canvas');
  if (layout.config.mode === 'overlay') vp.setShowUnderlay(true);
  await useDocumentLayoutStore.getState().setCurrentPageIndex(0);
  void useWriterStore.getState().fetchCoverage(undefined, handoff.doc_id);
}

export const useHandoffStore = create<HandoffStoreState>((set, get) => ({
  handoff: null,
  opening: false,

  setHandoff: (handoff) => set({ handoff }),

  syncHandoff: async () => {
    try {
      set({ handoff: (await restClient.getHandoff()).handoff });
    } catch {
      // The next event or reconnect brings it back.
    }
  },

  openHandoff: async () => {
    const { handoff, opening } = get();
    if (!handoff || opening) return;
    set({ opening: true });
    try {
      await loadHandoff(handoff);
      await get().dismissHandoff();
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`打开排版失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ opening: false });
    }
  },

  dismissHandoff: async () => {
    const { handoff } = get();
    if (!handoff) return;
    set({ handoff: null });
    await restClient.dismissHandoff(handoff.handoff_id).catch(() => undefined);
  },
}));
