import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import type { DocBlock } from '../api/types';
import { DocumentEditorPane } from '../components/editor/DocumentEditorPane';
import { textInline } from '../components/editor/inlineFormat';
import { createBlock, createCell, serializeTextRun } from '../components/editor/unifiedDocUtils';
import { button, click, render, unmountAll } from '../test/render';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMarkdownDraftStore } from './useMarkdownDraftStore';
import { useViewportStore } from './useViewportStore';

const para = (id: string, text: string) =>
  createBlock({ block_id: id, type: 'paragraph', inlines: [textInline(text)] });
const doc = (doc_id: string) => ({ doc_id, source: { filename: doc_id, sha256: '0' } }) as never;
const store = () => useDocumentLayoutStore.getState();
const brief = (blocks: DocBlock[]) => blocks.map((b) => b.latex ?? serializeTextRun([b]));

/** Stores like the server does, but answers only when told to. */
function slowServer() {
  const answers: Array<() => void> = [];
  const hold = <T,>(answer: T) => new Promise<T>((resolve) => answers.push(() => resolve(answer)));
  let stored = store().blocks;
  const result = () => ({ doc_id: 'a', sha256: '1', markdown: brief(stored).join('\n'), blocks: stored });
  vi.spyOn(restClient, 'replaceDocumentBlocks').mockImplementation((_id, blocks) => {
    stored = blocks as DocBlock[];
    return hold(result()) as never;
  });
  vi.spyOn(restClient, 'patchDocumentBlock').mockImplementation((_id, blockId, patch) => {
    stored = stored.map((b) => (b.block_id === blockId ? ({ ...b, ...patch } as DocBlock) : b));
    const block = stored.find((b) => b.block_id === blockId);
    return hold({ doc_id: 'a', sha256: '1', markdown: '', block }) as never;
  });
  vi.spyOn(restClient, 'updateDocumentMarkdown').mockImplementation(
    (_id, markdown) => hold({ ...result(), markdown }) as never,
  );
  return {
    stored: () => stored,
    async answerAll() {
      for (let i = 0; i < 10; i += 1) {
        await act(async () => answers.splice(0).forEach((answer) => answer()));
      }
    },
  };
}

function type(field: HTMLInputElement | HTMLTextAreaElement, text: string) {
  return act(async () => {
    const proto = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value')!.set!.call(field, text);
    field.dispatchEvent(new Event('input', { bubbles: true }));
  });
}
const focus = (field: HTMLElement) => act(async () => field.focus());
const leave = (field: HTMLElement) => act(async () => field.blur());

beforeEach(() => {
  useMarkdownDraftStore.setState({ drafts: {} });
  useViewportStore.setState({ editorSubMode: 'visual', toasts: [], editorScrollTarget: null });
  useDocumentLayoutStore.setState({
    currentDoc: doc('a'),
    blocks: [para('p', '旧文字')],
    markdown: '旧文字',
    savingDoc: false,
    composeNow: vi.fn(async () => undefined) as never,
  });
});

describe('edits made while another one is still being saved', () => {
  it('keeps the text that was typed just before inserting a formula', async () => {
    const server = slowServer();
    const box = await render(<DocumentEditorPane />);
    await click(button(box, '编辑文字'));
    const field = box.querySelector('textarea')!;
    await focus(field);
    await type(field, '新文字\n\n第二段');
    await leave(field); // what pressing the mouse on the next button does
    await click(button(box, '+ 公式'));
    await server.answerAll();
    expect(brief(server.stored())).toEqual(['新文字', '第二段', '\\frac{a}{b}']);
    expect(brief(store().blocks)).toEqual(brief(server.stored()));
    expect(store().savingDoc).toBe(false);
  });

  it('keeps every table cell when tabbing through them', async () => {
    const table = { rows: 1, cols: 2, col_widths_mm: [], row_heights_mm: [], border_style: null, width_ratio: null, align: null };
    const cells = [createCell(0, 0), createCell(0, 1)];
    useDocumentLayoutStore.setState({ blocks: [createBlock({ block_id: 't', type: 'table', table: { ...table, cells } })] });
    const server = slowServer();
    const box = await render(<DocumentEditorPane />);
    const fields = Array.from(box.querySelectorAll<HTMLInputElement>('td input'));
    for (const [i, text] of ['甲', '乙'].entries()) {
      await focus(fields[i]);
      await type(fields[i], text);
      await leave(fields[i]);
    }
    await server.answerAll();
    const inlines = server.stored()[0].table!.cells.map((c) => c.inlines.map((n) => (n.t === 'text' ? n.text : '')).join(''));
    expect(inlines).toEqual(['甲', '乙']);
  });

  it('keeps what is typed in the Markdown text until the answer arrives', async () => {
    useViewportStore.setState({ editorSubMode: 'markdown' });
    const server = slowServer();
    const box = await render(<DocumentEditorPane />);
    const field = box.querySelector('textarea')!;
    await type(field, '第一句');
    await act(async () => void field.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true })));
    await type(field, '第一句，第二句');
    await server.answerAll();
    expect(store().markdown).toBe('第一句');
    expect(field.value).toBe('第一句，第二句');
  });
});

describe('another manuscript opened meanwhile', () => {
  it('does not take over the text of the one that was edited', async () => {
    const server = slowServer();
    const saved = store().saveDocumentBlocks([para('p', '改过的')]);
    useDocumentLayoutStore.setState({ currentDoc: doc('b'), blocks: [para('q', '另一份')], markdown: '另一份' });
    await server.answerAll();
    expect(await saved).toBe(true);
    expect([store().markdown, brief(store().blocks)]).toEqual(['另一份', ['另一份']]);
    expect(store().composeNow).not.toHaveBeenCalled();
  });

  it('shows the one asked for last, even if an earlier one loads slower', async () => {
    const loading: Record<string, () => void> = {};
    vi.spyOn(restClient, 'getDocument').mockImplementation(
      (id) => new Promise((resolve) => (loading[id] = () => resolve(doc(id)))),
    );
    vi.spyOn(restClient, 'getDocumentBlocks').mockResolvedValue({ doc_id: '', blocks: [] });
    vi.spyOn(restClient, 'getDocumentMarkdown').mockResolvedValue({ doc_id: '', sha256: '', markdown: '' });
    const opened = [store().selectDocument('slow'), store().selectDocument('fast')];
    loading.fast();
    await opened[1];
    loading.slow();
    await opened[0];
    expect(store().currentDoc?.doc_id).toBe('fast');
  });
});

describe('Markdown that was typed but not applied', () => {
  const openB = () =>
    act(async () => useDocumentLayoutStore.setState({ currentDoc: doc('b'), blocks: [para('q', '另一份')], markdown: '另一份' }));
  const openA = (markdown: string) =>
    act(async () => useDocumentLayoutStore.setState({ currentDoc: doc('a'), blocks: [para('p', markdown)], markdown }));
  beforeEach(() => useViewportStore.setState({ editorSubMode: 'markdown' }));

  it('is still there after another manuscript was opened', async () => {
    const box = await render(<DocumentEditorPane />);
    const text = () => box.querySelector('textarea')!.value;
    await type(box.querySelector('textarea')!, '还没应用');
    await openB();
    expect(text()).toBe('另一份');
    await openA('旧文字');
    expect(text()).toBe('还没应用');
    expect(box.textContent).not.toContain('在别处又改过');
  });

  it('is still there after the editor was closed', async () => {
    const first = await render(<DocumentEditorPane />);
    await type(first.querySelector('textarea')!, '还没应用');
    unmountAll();
    const again = await render(<DocumentEditorPane />);
    expect(again.querySelector('textarea')!.value).toBe('还没应用');
  });

  it('stays when the manuscript is changed elsewhere, which is pointed out', async () => {
    const box = await render(<DocumentEditorPane />);
    await type(box.querySelector('textarea')!, '还没应用');
    await openA('别处改的');
    expect(box.querySelector('textarea')!.value).toBe('还没应用');
    expect(box.textContent).toContain('在别处又改过');
    await click(button(box, '放弃修改'));
    await click(button(box, '确认放弃'));
    expect(box.querySelector('textarea')!.value).toBe('别处改的');
  });

  it('is gone once applied, even if another manuscript was opened meanwhile', async () => {
    const server = slowServer();
    const box = await render(<DocumentEditorPane />);
    const field = box.querySelector('textarea')!;
    await type(field, '应用了');
    await act(async () => void field.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true })));
    await openB();
    await server.answerAll();
    expect(useMarkdownDraftStore.getState().drafts).toEqual({});
    expect(field.value).toBe('另一份');
  });
});
