import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { LayoutHandoff } from '../api/types';
import { loadStoredLayout } from './loadStoredLayout';
import { useViewportStore } from './useViewportStore';

interface HandoffStoreState {
  /** Layout an AI assistant sent over, waiting for the person to open or ignore it. */
  handoff: LayoutHandoff | null;
  opening: boolean;

  setHandoff: (handoff: LayoutHandoff | null) => void;
  syncHandoff: () => Promise<void>;
  openHandoff: () => Promise<void>;
  dismissHandoff: () => Promise<void>;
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
      await loadStoredLayout(handoff.layout_id, handoff.doc_id);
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
