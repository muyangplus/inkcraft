import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { DEFAULT_LAYOUT_CONFIG, normalizeLayoutConfig } from '../api/types';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';
import { readWorkspaceSession, watchWorkspaceSession } from './workspaceSession';

const KEY = 'inkcraft_workspace_v1';
const doc = (doc_id: string, is_builtin = false) => ({ doc_id, is_builtin, source: { filename: doc_id } }) as never;
const config = (font: number, background_id: string | null = null) => {
  const c = normalizeLayoutConfig(structuredClone(DEFAULT_LAYOUT_CONFIG));
  c.text.font_size_mm = font;
  c.page_rules.uniform.background_id = background_id;
  c.overlay.blocks = { b1: { enabled: false, nudge_mm: { x: 1, y: 2 } } };
  return c;
};
const store = useDocumentLayoutStore;

beforeEach(() => {
  vi.restoreAllMocks();
  useViewportStore.setState({ appMode: 'production', toasts: [] });
  store.setState({ currentDoc: null, documents: [], backgrounds: [], layout: null, currentPageIndex: 0, config: config(5) });
  vi.spyOn(restClient, 'listLayoutPresets').mockResolvedValue({ presets: [] } as never);
  vi.spyOn(restClient, 'listBackgrounds').mockResolvedValue({ backgrounds: [{ background_id: 'kept' }] } as never);
  vi.spyOn(restClient, 'getLayoutDefaults').mockResolvedValue({ config: config(5) } as never);
  vi.spyOn(restClient, 'listDocuments').mockResolvedValue([doc('newest'), doc('mine')]);
  vi.spyOn(restClient, 'getDocument').mockImplementation(async (id) => doc(id));
  vi.spyOn(restClient, 'getDocumentBlocks').mockResolvedValue({ blocks: [] } as never);
  vi.spyOn(restClient, 'getDocumentMarkdown').mockResolvedValue({ markdown: '' } as never);
  vi.spyOn(restClient, 'createLayout').mockRejectedValue(new Error('not needed here'));
});

/** Changes the workbench as a user would, then closes the page. */
function leaveBehind(state: Partial<ReturnType<typeof store.getState>>): void {
  const stop = watchWorkspaceSession(store);
  store.setState(state);
  stop();
}

describe('workspace session', () => {
  it('brings back the document, page and settings', async () => {
    leaveBehind({ currentDoc: doc('mine'), currentPageIndex: 2, config: config(8, 'kept') });
    store.setState({ currentDoc: null, currentPageIndex: 0, config: config(5) });
    await store.getState().bootstrap();
    const s = store.getState();
    expect(s.currentDoc?.doc_id).toBe('mine');
    expect(s.currentPageIndex).toBe(2);
    expect(s.config.text.font_size_mm).toBe(8);
    expect(s.config.page_rules.uniform.background_id).toBe('kept');
    expect(s.config.overlay.blocks.b1.enabled).toBe(false);
  });

  it('leaves writing both sides switched off', async () => {
    useViewportStore.getState().setDuplex(true);
    leaveBehind({ currentDoc: doc('mine'), currentPageIndex: 2, config: config(8) });
    expect(JSON.stringify({ ...localStorage })).not.toContain('duplex');
    vi.resetModules(); // a reload
    const reloaded = (await import('./useViewportStore')).useViewportStore;
    expect(reloaded.getState().duplex).toBe(false);

    useViewportStore.setState({ duplex: false });
    await store.getState().bootstrap();
    expect(store.getState().currentPageIndex).toBe(2);
    expect(useViewportStore.getState().duplex).toBe(false);
  });

  it('keeps the settings when the document or an underlay is gone', async () => {
    leaveBehind({ currentDoc: doc('deleted'), config: config(8, 'deleted-too') });
    await store.getState().bootstrap();
    const s = store.getState();
    expect(s.currentDoc?.doc_id).toBe('newest');
    expect(s.config.text.font_size_mm).toBe(8);
    expect(s.config.page_rules.uniform.background_id).toBeNull();
  });

  it('stays blank when the document had been closed', async () => {
    store.setState({ currentDoc: doc('mine') });
    leaveBehind({ currentDoc: null });
    await store.getState().bootstrap();
    expect(store.getState().currentDoc).toBeNull();
  });

  describe('with a job being written', () => {
    const jobLayout = (doc_id: string) =>
      ({ layout_id: 'ly_job', writer_id: 'w', doc_id, page_count: 3, config: config(9), pages: [], batch: null }) as never;

    beforeEach(() => {
      vi.spyOn(restClient, 'getPagePathsF32').mockRejectedValue(new Error('not needed here'));
    });

    /** Opens the page anew while the job is written, as App does, and closes it again. */
    async function reloadWhileWriting(doc_id: string): Promise<void> {
      leaveBehind({ currentDoc: doc('mine'), config: config(8) });
      store.setState({ currentDoc: null, config: config(5) });
      await store.getState().bootstrap();
      const stop = watchWorkspaceSession(store);
      vi.spyOn(restClient, 'getLayout').mockResolvedValue(jobLayout(doc_id));
      await store.getState().showLayout('ly_job', 1, true);
      stop();
    }

    it('shows the document and settings of the job', async () => {
      await reloadWhileWriting('newest');
      const s = store.getState();
      expect([s.currentDoc?.doc_id, s.config.text.font_size_mm, s.currentPageIndex]).toEqual(['newest', 9, 1]);
      expect(readWorkspaceSession()?.docId).toBe('newest');
    });

    it('keeps the own document and settings while a copybook is written', async () => {
      await reloadWhileWriting('__copybook__');
      const s = store.getState();
      expect(s.layout?.layout_id).toBe('ly_job');
      expect([s.currentDoc?.doc_id, s.config.text.font_size_mm]).toEqual(['mine', 8]);
      expect(readWorkspaceSession()?.docId).toBe('mine');
    });

    it('opens another document later when that of the job is gone', async () => {
      await reloadWhileWriting('deleted');
      expect(store.getState().currentDoc).toBeNull();
      expect(store.getState().layout?.layout_id).toBe('ly_job');
      await store.getState().bootstrap();
      expect(store.getState().currentDoc?.doc_id).toBe('newest');
    });
  });

  it('opens the newest document on a first start and survives damaged data', async () => {
    localStorage.setItem(KEY, '{"config":7}');
    expect(readWorkspaceSession()).toBeNull();
    await store.getState().bootstrap();
    expect(store.getState().currentDoc?.doc_id).toBe('newest');
  });

  it('does not let the samples replace the own work', () => {
    leaveBehind({ currentDoc: doc('mine') });
    useViewportStore.setState({ appMode: 'demo' });
    leaveBehind({ currentDoc: doc('doc_demo', true), config: config(9) });
    expect(readWorkspaceSession()?.docId).toBe('mine');
  });
});
