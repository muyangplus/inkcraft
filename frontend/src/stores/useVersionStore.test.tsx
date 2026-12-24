import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { DocumentVersionsModal } from '../components/editor/DocumentVersionsModal';
import { useGlobalShortcuts } from '../hooks/useGlobalShortcuts';
import { button, click, render } from '../test/render';
import { condenseDiff } from '../utils/documentVersions';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useVersionStore } from './useVersionStore';
import { useViewportStore } from './useViewportStore';

const doc = (doc_id: string) => ({ doc_id, source: { filename: '信', sha256: 'now' } }) as never;
const answer = (markdown: string, changed = true) => ({ doc_id: 'a', sha256: markdown, markdown, blocks: [], changed });
const version = (version_id: string, action: 'original' | 'markdown') => ({
  version_id,
  action,
  saved_at: '2026-12-24T01:00:00.000Z',
  chars: 10,
  restored_from: null,
});
const toasts = () => useViewportStore.getState().toasts.map((t) => t.message);

beforeEach(() => {
  vi.restoreAllMocks();
  useVersionStore.setState({ docId: null, versions: [], busy: false, unsavedDraft: false });
  useViewportStore.setState({ activeModal: null, workspaceView: 'split', toasts: [], formulaEditorTarget: null });
  useDocumentLayoutStore.setState({
    currentDoc: doc('a'),
    markdown: '现在',
    savingDoc: false,
    composeNow: vi.fn(async () => undefined) as never,
  });
});

describe('undo', () => {
  it('shows the earlier text and lays it out again', async () => {
    vi.spyOn(restClient, 'undoDocument').mockResolvedValue(answer('以前'));
    await act(() => useVersionStore.getState().undo());
    const s = useDocumentLayoutStore.getState();
    expect([s.markdown, s.currentDoc?.source.sha256]).toEqual(['以前', '以前']);
    expect(s.composeNow).toHaveBeenCalledOnce();
  });

  it('waits for an edit that is still being saved', async () => {
    const request = vi.spyOn(restClient, 'undoDocument').mockResolvedValue(answer('以前'));
    useDocumentLayoutStore.setState({ savingDoc: true });
    const done = useVersionStore.getState().undo();
    await Promise.resolve();
    expect(request).not.toHaveBeenCalled();
    useDocumentLayoutStore.setState({ savingDoc: false });
    await act(async () => void (await done));
    expect(request).toHaveBeenCalledOnce();
  });

  it('never drops Markdown that is not applied', async () => {
    const request = vi.spyOn(restClient, 'undoDocument');
    useVersionStore.setState({ unsavedDraft: true });
    await act(() => useVersionStore.getState().undo());
    expect(request).not.toHaveBeenCalled();
    expect(toasts()).toEqual(['Markdown 中有未应用的修改，请先应用或放弃']);
  });

  it('leaves a manuscript alone that was opened meanwhile', async () => {
    vi.spyOn(restClient, 'undoDocument').mockImplementation(async () => {
      useDocumentLayoutStore.setState({ currentDoc: doc('b'), markdown: '另一份' });
      return answer('以前');
    });
    await act(() => useVersionStore.getState().undo());
    expect(useDocumentLayoutStore.getState().markdown).toBe('另一份');
  });
});

describe('Ctrl+Z', () => {
  const Shortcuts = () => {
    useGlobalShortcuts();
    return <textarea />;
  };
  const press = (target: EventTarget, init: KeyboardEventInit) =>
    act(async () => {
      target.dispatchEvent(new KeyboardEvent('keydown', { ctrlKey: true, bubbles: true, cancelable: true, ...init }));
    });

  it('undoes and redoes, except while typing, in dialogs and on the canvas', async () => {
    const undo = vi.spyOn(restClient, 'undoDocument').mockResolvedValue(answer('以前'));
    const redo = vi.spyOn(restClient, 'redoDocument').mockResolvedValue(answer('现在'));
    const box = await render(<Shortcuts />);
    await press(box, { key: 'z' });
    await press(box, { key: 'Z', shiftKey: true });
    expect([undo.mock.calls.length, redo.mock.calls.length]).toEqual([1, 1]);

    await press(box.querySelector('textarea')!, { key: 'z' });
    useViewportStore.setState({ activeModal: 'quick-text' });
    await press(box, { key: 'z' });
    useViewportStore.setState({ activeModal: null, workspaceView: 'canvas' });
    await press(box, { key: 'z' });
    expect(undo).toHaveBeenCalledOnce();
  });
});

describe('the list of versions', () => {
  it('compares the version before the present one and brings it back', async () => {
    useViewportStore.setState({ activeModal: 'document-versions' });
    vi.spyOn(restClient, 'listDocumentVersions').mockResolvedValue({
      doc_id: 'a',
      versions: [version('v2', 'markdown'), version('v1', 'original')],
      current: 'v2',
      can_undo: true,
      can_redo: false,
    });
    vi.spyOn(restClient, 'getDocumentVersion').mockResolvedValue({
      ...version('v1', 'original'),
      doc_id: 'a',
      diff: [
        { kind: 'removed', text: '现在' },
        { kind: 'added', text: '以前' },
      ],
    });
    const restore = vi.spyOn(restClient, 'restoreDocumentVersion').mockResolvedValue(answer('以前'));
    const box = await render(<DocumentVersionsModal />);
    expect(box.querySelector('.versions-diff')?.textContent).toBe('恢复后去掉：现在恢复后增加：以前');
    await click(button(box, '恢复到这个版本'));
    expect(restore).toHaveBeenCalledWith('a', 'v1');
    expect(useViewportStore.getState().activeModal).toBeNull();
  });

  it('shows unchanged text only next to a change', () => {
    const same = (text: string) => ({ kind: 'same' as const, text });
    const rows = condenseDiff([
      same('一\n\n二\n\n三\n\n四'),
      { kind: 'added', text: '新' },
      same('五\n\n六'),
      { kind: 'removed', text: '旧' },
    ]);
    expect(rows.map((r) => r.text)).toEqual(['相同的 3 段', '四', '新', '五', '六', '旧']);
  });
});
