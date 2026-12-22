import { create } from 'zustand';
import { ApiError, restClient } from '../api/restClient';
import type { AiAction, AiSettings, AiStreamEvent, DocBlock } from '../api/types';
import type { AiTarget } from '../utils/aiEdit';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

export interface AiRun {
  action: AiAction;
  target: AiTarget;
  /** Host and model it was sent to, which may not be the ones in the settings any more. */
  recipient: string;
  phase: 'running' | 'done' | 'stopped' | 'error';
  thinking: boolean;
  text: string;
  reason: AiStreamEvent['reason'];
  error: { message: string; detail: string | null } | null;
}

interface AiUndo {
  docId: string;
  blocks: DocBlock[];
  markdown: string;
  /** The Markdown on screen before, with edits that were not saved yet. */
  draft: string;
  /** The version the change produced; another one means that something was edited since. */
  sha256: string;
}

interface AiWritingState {
  settings: AiSettings | null;
  settingsError: string | null;
  panelOpen: boolean;
  run: AiRun | null;
  /** A result is being saved, so the text must not be edited. */
  applying: boolean;
  undo: AiUndo[];

  applySettings: (settings: AiSettings) => void;
  loadSettings: () => Promise<void>;
  setPanelOpen: (open: boolean) => void;
  togglePanel: () => void;
  generate: (action: AiAction, target: AiTarget, text: string, instruction: string) => Promise<void>;
  stop: () => void;
  discard: () => void;
  /** Save the changed Markdown. The state before can be brought back with `undoLast`. */
  apply: (next: string, draft: string) => Promise<boolean>;
  /** Returns the Markdown that was on screen before, or null if nothing was undone. */
  undoLast: () => Promise<string | null>;
}

const MAX_UNDO = 10;

// Not in the store: it is not state, and there is never more than one request
let controller: AbortController | null = null;

const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** Host of the address that text is sent to. */
export function recipientOf(settings: AiSettings): string {
  return settings.request_url ? new URL(settings.request_url).host : '';
}

/** The latest change to a manuscript; changes to other ones are left alone. */
export function lastUndoOf(undo: AiUndo[], docId: string | null | undefined): AiUndo | undefined {
  return undo.filter((u) => u.docId === docId).pop();
}

export const useAiWritingStore = create<AiWritingState>((set, get) => ({
  settings: null,
  settingsError: null,
  panelOpen: false,
  run: null,
  applying: false,
  undo: [],

  applySettings: (settings) => set({ settings, settingsError: null }),

  loadSettings: async () => {
    try {
      set({ settings: await restClient.getAiSettings(), settingsError: null });
    } catch (err) {
      set({ settingsError: messageOf(err) });
    }
  },

  setPanelOpen: (panelOpen) => {
    if (panelOpen) {
      // Leaving a text field of the visual editor is what saves it
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const vp = useViewportStore.getState();
      if (vp.workspaceView === 'canvas') vp.setWorkspaceView('split');
      vp.clearEditorScrollTarget();
      vp.setEditorSubMode('markdown');
      void get().loadSettings();
    }
    set({ panelOpen });
  },

  togglePanel: () => {
    const visible = get().panelOpen && useViewportStore.getState().workspaceView !== 'canvas';
    get().setPanelOpen(!visible);
  },

  generate: async (action, target, text, instruction) => {
    const { settings } = get();
    if (!settings?.ready || !settings.request_url || get().run?.phase === 'running') return;
    const mine = new AbortController();
    controller = mine;
    const run: AiRun = {
      action,
      target,
      recipient: `${recipientOf(settings)}（${settings.model}）`,
      phase: 'running',
      thinking: false,
      text: '',
      reason: null,
      error: null,
    };
    set({ run });
    const update = (changes: Partial<AiRun>) =>
      set((s) => (controller === mine && s.run ? { run: { ...s.run, ...changes } } : s));

    let ended = false;
    try {
      const events = restClient.generateText(
        { action, text, instruction, request_url: settings.request_url, model: settings.model },
        mine.signal,
      );
      for await (const batch of events) {
        let added = '';
        for (const event of batch) {
          if (event.type === 'delta') added += event.text ?? '';
          else if (event.type === 'thinking') update({ thinking: true });
          else {
            ended = true;
            update(
              event.type === 'done'
                ? { phase: 'done', reason: event.reason }
                : {
                    phase: 'error',
                    error: { message: event.message ?? '生成失败', detail: event.detail ?? null },
                  },
            );
          }
        }
        if (added) update({ thinking: false, text: (get().run?.text ?? '') + added });
      }
      if (!ended) update({ phase: 'error', error: { message: '与墨迹工坊的连接中断，内容不完整', detail: null } });
    } catch (err) {
      if (mine.signal.aborted) return;
      const message = err instanceof ApiError ? err.message : '连不上墨迹工坊，请确认程序仍在运行';
      update({ phase: 'error', error: { message, detail: null } });
      if (err instanceof ApiError && err.status === 409) void get().loadSettings();
    } finally {
      if (controller === mine) controller = null;
    }
  },

  stop: () => {
    const { run } = get();
    if (run?.phase !== 'running') return;
    controller?.abort(); // closing the connection also ends the request to the provider
    controller = null;
    set({ run: { ...run, phase: 'stopped' } });
  },

  discard: () => {
    get().stop();
    set({ run: null });
  },

  apply: async (next, draft) => {
    const { currentDoc, blocks, markdown, saveDocumentMarkdown } = useDocumentLayoutStore.getState();
    if (!currentDoc || get().applying) return false;
    set({ applying: true });
    try {
      if (!(await saveDocumentMarkdown(next))) return false;
      // Another document may have been opened meanwhile, e.g. from the writing history. Without a
      // known version, undoing asks for confirmation.
      const now = useDocumentLayoutStore.getState().currentDoc;
      const sha256 = now?.doc_id === currentDoc.doc_id ? now.source.sha256 : '';
      const entry: AiUndo = { docId: currentDoc.doc_id, blocks, markdown, draft, sha256 };
      set((s) => ({ run: null, undo: [...s.undo, entry].slice(-MAX_UNDO) }));
      return true;
    } finally {
      set({ applying: false });
    }
  },

  undoLast: async () => {
    const doc = useDocumentLayoutStore.getState();
    const entry = lastUndoOf(get().undo, doc.currentDoc?.doc_id);
    if (!entry || get().applying) return null;
    set({ applying: true });
    try {
      if (!(await doc.saveDocumentBlocks(entry.blocks))) return null;
      const restored = useDocumentLayoutStore.getState();
      const sha256 = restored.currentDoc?.source.sha256 ?? '';
      set((s) => {
        const undo = s.undo.filter((u) => u !== entry);
        // The change before this one is again the latest, so it can be undone without a warning
        const previous = lastUndoOf(undo, entry.docId);
        return { undo: undo.map((u) => (u === previous ? { ...u, sha256 } : u)) };
      });
      return entry.draft === entry.markdown ? restored.markdown : entry.draft;
    } finally {
      set({ applying: false });
    }
  },
}));
