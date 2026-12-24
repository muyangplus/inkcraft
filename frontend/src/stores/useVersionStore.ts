import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { DocumentRestoreResponse, DocumentVersion } from '../api/types';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

interface VersionState {
  /** The manuscript the rest belongs to. */
  docId: string | null;
  versions: DocumentVersion[];
  current: string | null;
  canUndo: boolean;
  canRedo: boolean;
  error: string | null;
  busy: boolean;
  /** The Markdown editor holds changes that are not applied; going to another version would drop them. */
  unsavedDraft: boolean;

  setUnsavedDraft: (unsavedDraft: boolean) => void;
  refresh: () => Promise<void>;
  undo: () => Promise<boolean>;
  redo: () => Promise<boolean>;
  restore: (versionId: string) => Promise<boolean>;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** Leaving a text field saves it, so a click on "undo" may arrive while that is still under way. */
function whenSaved(): Promise<void> {
  if (!useDocumentLayoutStore.getState().savingDoc) return Promise.resolve();
  return new Promise((resolve) => {
    const stop = useDocumentLayoutStore.subscribe((s) => {
      if (s.savingDoc) return;
      stop();
      resolve();
    });
  });
}

let refreshSeq = 0;

export const useVersionStore = create<VersionState>((set, get) => {
  const travel = async (
    request: (docId: string) => Promise<DocumentRestoreResponse>,
    done: string,
    nothing: string,
  ): Promise<boolean> => {
    const { pushToast } = useViewportStore.getState();
    if (get().busy) return false;
    if (get().unsavedDraft) {
      pushToast('Markdown 中有未应用的修改，请先应用或放弃', 'warn');
      return false;
    }
    const docId = useDocumentLayoutStore.getState().currentDoc?.doc_id;
    if (!docId) return false;
    set({ busy: true });
    try {
      await whenSaved();
      const res = await request(docId);
      if (!res.changed) {
        pushToast(nothing, 'info');
        return false;
      }
      // Another manuscript may have been opened meanwhile
      if (useDocumentLayoutStore.getState().currentDoc?.doc_id !== docId) return true;
      useDocumentLayoutStore.setState((s) => ({
        blocks: res.blocks,
        markdown: res.markdown,
        currentDoc: s.currentDoc && {
          ...s.currentDoc,
          source: { ...s.currentDoc.source, sha256: res.sha256 },
        },
        pagePathsCache: {},
      }));
      pushToast(done, 'success');
      await useDocumentLayoutStore.getState().composeNow();
      return true;
    } catch (err) {
      pushToast(`没有完成：${messageOf(err)}`, 'error');
      return false;
    } finally {
      set({ busy: false });
    }
  };

  return {
    docId: null,
    versions: [],
    current: null,
    canUndo: false,
    canRedo: false,
    error: null,
    busy: false,
    unsavedDraft: false,

    setUnsavedDraft: (unsavedDraft) => set({ unsavedDraft }),

    refresh: async () => {
      const seq = ++refreshSeq;
      const docId = useDocumentLayoutStore.getState().currentDoc?.doc_id ?? null;
      if (docId !== get().docId) {
        set({ docId, versions: [], current: null, canUndo: false, canRedo: false, error: null });
      }
      if (!docId) return;
      try {
        const res = await restClient.listDocumentVersions(docId);
        if (seq !== refreshSeq) return;
        set({
          versions: res.versions ?? [],
          current: res.current ?? null,
          canUndo: res.can_undo ?? false,
          canRedo: res.can_redo ?? false,
          error: null,
        });
      } catch (err) {
        if (seq === refreshSeq) set({ error: messageOf(err) });
      }
    },

    undo: () => travel((id) => restClient.undoDocument(id), '已撤销上一次修改', '没有可撤销的修改'),
    redo: () => travel((id) => restClient.redoDocument(id), '已重做', '没有可重做的修改'),
    restore: (versionId) =>
      travel(
        (id) => restClient.restoreDocumentVersion(id, versionId),
        '已恢复到所选版本，可用「撤销」退回',
        '当前内容与这个版本相同',
      ),
  };
});
