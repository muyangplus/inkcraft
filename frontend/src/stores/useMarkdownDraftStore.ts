import { create } from 'zustand';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';

interface MarkdownDraft {
  text: string;
  /** The Markdown of the manuscript the draft was last in step with. */
  base: string;
}

interface MarkdownDraftState {
  /** Changes not applied yet, by manuscript: they stay when another one is opened or the editor is closed. */
  drafts: Record<string, MarkdownDraft>;
  write: (docId: string, text: string) => void;
  /** `text` was stored: what was typed meanwhile stays a draft. */
  applied: (docId: string, text: string) => void;
}

export const useMarkdownDraftStore = create<MarkdownDraftState>((set) => ({
  drafts: {},

  write: (docId, text) =>
    set(({ drafts }) => {
      const { currentDoc, markdown } = useDocumentLayoutStore.getState();
      const { [docId]: old, ...rest } = drafts;
      const stored = currentDoc?.doc_id === docId ? markdown : old?.base;
      if (stored === undefined || text === stored) return { drafts: rest };
      return { drafts: { ...rest, [docId]: { text, base: old?.base ?? stored } } };
    }),

  applied: (docId, text) =>
    set(({ drafts }) => {
      const { [docId]: draft, ...rest } = drafts;
      if (!draft) return {};
      if (draft.text === text) return { drafts: rest };
      const { currentDoc, markdown } = useDocumentLayoutStore.getState();
      const base = currentDoc?.doc_id === docId ? markdown : text;
      return { drafts: { ...rest, [docId]: { ...draft, base } } };
    }),
}));
