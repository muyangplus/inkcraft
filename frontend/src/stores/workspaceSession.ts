import { normalizeLayoutConfig, templatePageIndex, type LayoutConfig, type PageRuleOverride } from '../api/types';
import { enforceUniformSSOT } from './slices/storeTypes';
import type { DocumentLayoutStoreState } from './slices/storeTypes';
import { useViewportStore } from './useViewportStore';

const SESSION_KEY = 'inkcraft_workspace_v1';
const SAVE_DELAY_MS = 300;

/** Layouts made without a document have an id like `__regions_only__` in its place. */
const STANDALONE_ID = /^__/;

/** What was on the workbench, so that a reload or a restart goes on from there. */
export interface WorkspaceSession {
  /** null: no document was open. */
  docId: string | null;
  pageIndex: number;
  config: LayoutConfig;
}

export function readWorkspaceSession(): WorkspaceSession | null {
  try {
    const saved = JSON.parse(window.localStorage.getItem(SESSION_KEY) ?? 'null');
    if (typeof saved !== 'object' || saved === null) return null;
    if (typeof saved.config !== 'object' || saved.config === null) return null;
    return {
      docId: typeof saved.docId === 'string' ? saved.docId : null,
      pageIndex: Number.isInteger(saved.pageIndex) && saved.pageIndex > 0 ? saved.pageIndex : 0,
      config: enforceUniformSSOT(normalizeLayoutConfig(saved.config)),
    };
  } catch {
    return null;
  }
}

/** Page rules may name an underlay that has been deleted since, e.g. from another browser. */
export function dropMissingBackgrounds(config: LayoutConfig, known: Set<string>): LayoutConfig {
  const clean = (rule: PageRuleOverride): PageRuleOverride =>
    rule.background_id && !known.has(rule.background_id) ? { ...rule, background_id: null } : rule;
  const rules = config.page_rules;
  return {
    ...config,
    page_rules: {
      ...rules,
      uniform: clean(rules.uniform),
      first_page: clean(rules.first_page),
      rest_pages: clean(rules.rest_pages),
      odd_pages: clean(rules.odd_pages),
      even_pages: clean(rules.even_pages),
      custom_pages: Object.fromEntries(
        Object.entries(rules.custom_pages).map(([page, rule]) => [page, clean(rule)]),
      ),
    },
  };
}

interface WatchedStore {
  getState: () => DocumentLayoutStoreState;
  subscribe: (
    listener: (state: DocumentLayoutStoreState, before: DocumentLayoutStoreState) => void,
  ) => () => void;
}

/** Keeps the session up to date. Start it only after the last one has been restored. */
export function watchWorkspaceSession(store: WatchedStore): () => void {
  let timer: number | null = null;

  const save = () => {
    if (timer === null) return;
    window.clearTimeout(timer);
    timer = null;
    const { currentDoc, config, layout, currentPageIndex } = store.getState();
    // The samples are gone after a reload, and must not replace the user's own work
    if (useViewportStore.getState().appMode === 'demo' || currentDoc?.is_builtin) return;
    // A layout can outlive its document. Keep that id: the next start then opens another document,
    // while null would mean that none was wanted.
    const lostDocId = layout && !STANDALONE_ID.test(layout.doc_id) ? layout.doc_id : null;
    const session: WorkspaceSession = {
      docId: currentDoc?.doc_id ?? lostDocId,
      pageIndex: templatePageIndex(layout, currentPageIndex),
      config,
    };
    try {
      window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    } catch {
      // Without storage the next start simply begins with the defaults
    }
  };

  const unsubscribe = store.subscribe((s, before) => {
    if (
      s.currentDoc?.doc_id === before.currentDoc?.doc_id &&
      s.config === before.config &&
      s.currentPageIndex === before.currentPageIndex
    ) {
      return;
    }
    if (timer !== null) window.clearTimeout(timer);
    timer = window.setTimeout(save, SAVE_DELAY_MS);
  });
  window.addEventListener('pagehide', save);
  return () => {
    save();
    unsubscribe();
    window.removeEventListener('pagehide', save);
  };
}
