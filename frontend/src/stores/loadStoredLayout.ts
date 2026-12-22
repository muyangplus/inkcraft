import { restClient } from '../api/restClient';
import { normalizeLayoutConfig } from '../api/types';
import { isJobLockedState } from '../utils/machineLabels';
import { cancelPendingCompose, enforceUniformSSOT } from './slices/storeTypes';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';
import { useWriterStore } from './useWriterStore';

/** While a job runs, the canvas, frame checks and paper changes belong to its layout. */
export function isJobRunning(): boolean {
  const { activeJobId, machineState } = useMachineStore.getState();
  return activeJobId !== null || isJobLockedState(machineState);
}

/**
 * Put a stored layout on the canvas together with its document, settings and writer, so later edits
 * start from them. `docId` is null for layouts made of writing regions only. Never moves the machine.
 */
export async function loadStoredLayout(
  layoutId: string,
  docId: string | null,
  pageIndex = 0,
): Promise<void> {
  const [layout, documents, source] = await Promise.all([
    restClient.getLayout(layoutId),
    restClient.listDocuments(),
    docId
      ? Promise.all([
          restClient.getDocument(docId),
          restClient.getDocumentBlocks(docId),
          restClient.getDocumentMarkdown(docId),
        ])
      : null,
  ]);
  // Writing may have started while this was loading.
  if (isJobRunning()) throw new Error('写字机正在书写，请等书写结束后再打开');

  const writers = useWriterStore.getState();
  if (
    writers.activeWriterId !== layout.writer_id &&
    writers.writers.some((w) => w.writer_id === layout.writer_id)
  ) {
    // Set locally first: the server's writer.changed event would otherwise recompose the old document.
    writers.setActiveWriterLocal(layout.writer_id);
    await restClient.setActiveWriter(layout.writer_id);
    if (isJobRunning()) throw new Error('写字机正在书写，请等书写结束后再打开');
  }

  cancelPendingCompose();
  const vp = useViewportStore.getState();
  vp.setSelectedBlockId(null);
  vp.setSelectedObjectId(null);
  vp.setActiveMissingGlyphId(null);
  useDocumentLayoutStore.setState({
    documents,
    currentDoc: source?.[0] ?? null,
    blocks: source?.[1].blocks ?? [],
    markdown: source?.[2].markdown ?? '',
    config: enforceUniformSSOT(normalizeLayoutConfig(layout.config)),
    layout,
    activePagePaths: null,
    currentPageIndex: pageIndex,
    composing: false,
  });
  if (vp.workspaceView === 'editor') vp.setWorkspaceView('canvas');
  if (layout.config.mode === 'overlay') vp.setShowUnderlay(true);
  await useDocumentLayoutStore.getState().setCurrentPageIndex(pageIndex);
  if (docId) void useWriterStore.getState().fetchCoverage(undefined, docId);
}
