import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import { DEFAULT_LAYOUT_CONFIG } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useHistoryStore } from '../../stores/useHistoryStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { button, click, render } from '../../test/render';
import { PaperChangeModal } from '../hardware/PaperChangeModal';
import { RunDock } from './RunDock';

const page = (page_index: number, over: object = {}) => ({
  page_index,
  bbox: [10, 10, 150, 200],
  stats: { stroke_count: 5, est_s: 10, draw_mm: 100, travel_mm: 10 },
  missing_glyphs: [],
  ...over,
});
const missing = (page_index: number) => ({
  missing_glyphs: [{ char: '鑫', policy: 'blank', page_index }],
});
const showPages = (pages: object[], over: object = {}) =>
  useDocumentLayoutStore.setState({
    layout: { layout_id: 'ly', page_count: pages.length, pages, batch: null, config: DEFAULT_LAYOUT_CONFIG, ...over } as never,
    currentPageIndex: 0,
    activePagePaths: null,
  });
const tickDuplex = (box: HTMLElement) =>
  click(box.querySelector<HTMLInputElement>('.dock-duplex input')!);
const check = (box: HTMLElement) => box.querySelector<HTMLElement>('.start-check');

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(restClient, 'createJob').mockResolvedValue({ job_id: 'job', job_state: 'STREAMING' } as never);
  useMachineStore.setState({
    machineState: 'IDLE',
    jobState: null,
    activeJobId: null,
    recoverableJob: null,
    workZero: 'set',
    aligned: false,
    busyAction: null,
  });
  useViewportStore.setState({ writeScope: 'all', duplex: false, activeModal: null, toasts: [] });
  showPages([page(0), page(1), page(2)]);
});

describe('starting to write both sides', () => {
  it('is off until ticked', async () => {
    const box = await render(<RunDock />);
    await click(button(box, '开始书写'));
    expect(restClient.createJob).toHaveBeenCalledWith(
      expect.objectContaining({ page_indices: [0, 1, 2], duplex: false }),
    );
  });

  it('reaches the job when nothing needs attention', async () => {
    const box = await render(<RunDock />);
    await tickDuplex(box);
    expect(box.textContent).toContain('先写正面第 1、3 页，翻面后写第 2 页');
    await click(button(box, '开始书写'));
    expect(check(box)).toBeNull();
    expect(restClient.createJob).toHaveBeenCalledWith(
      expect.objectContaining({ page_indices: [0, 1, 2], duplex: true }),
    );
  });

  it('reaches the job through the check, which looks at the backs too', async () => {
    showPages([page(0), page(1, missing(1)), page(2)]);
    const box = await render(<RunDock />);
    await tickDuplex(box);
    await click(button(box, '开始书写'));
    expect(check(box)!.textContent).toContain('1 处缺字');
    expect(restClient.createJob).not.toHaveBeenCalled();
    await click(button(check(box)!, '就这样开始书写'));
    expect(restClient.createJob).toHaveBeenCalledWith(
      expect.objectContaining({ page_indices: [0, 1, 2], duplex: true }),
    );
  });

  it('does not reach a job of one page', async () => {
    const box = await render(<RunDock />);
    await tickDuplex(box);
    await act(async () => useViewportStore.setState({ writeScope: 'page' }));
    expect(box.querySelector('.dock-duplex')).toBeNull();
    await click(button(box, '开始书写'));
    expect(restClient.createJob).toHaveBeenCalledWith(
      expect.objectContaining({ page_indices: [0], duplex: false }),
    );
  });

  it('is refused while aligned, until one of the two is given up', async () => {
    useMachineStore.setState({ aligned: true });
    const clear = vi.spyOn(restClient, 'clearAlignment').mockRejectedValue(new Error('not needed here'));
    const box = await render(<RunDock />);
    await tickDuplex(box);
    expect(box.querySelector('.dock-hint')!.textContent).toContain('不能沿用正面的套打对位');
    await click(button(box, '开始书写'));
    expect(button(check(box)!, '处理后才能开始').disabled).toBe(true);

    await click(button(check(box)!, '清除对位'));
    expect(clear).not.toHaveBeenCalled();
    await click(button(check(box)!, '再点一次清除对位'));
    expect(clear).toHaveBeenCalledTimes(1);

    await click(button(check(box)!, '取消双面'));
    await click(button(check(box)!, '开始书写'));
    expect(restClient.createJob).toHaveBeenCalledTimes(1);
    expect(restClient.createJob).toHaveBeenCalledWith(expect.objectContaining({ duplex: false }));
  });

  it('is refused when a sheet would hold two records of a name list', async () => {
    const records = [0, 1].map((first_page) => ({ label: `${first_page}`, row: first_page + 2, first_page, page_count: 1 }));
    showPages([page(0), page(1)], { batch: { records, template_pages: [0, 0] } });
    const box = await render(<RunDock />);
    await tickDuplex(box);
    await click(button(box, '开始书写'));
    expect(check(box)!.textContent).toContain('不是正反两面成对');
    expect(button(check(box)!, '处理后才能开始').disabled).toBe(true);
    expect(restClient.createJob).not.toHaveBeenCalled();
  });
});

it('does not start while the last change is still being composed', async () => {
  useDocumentLayoutStore.setState({ composing: true });
  const box = await render(<RunDock />);
  expect(button(box, '开始书写').disabled).toBe(true);
  await act(async () => useDocumentLayoutStore.setState({ composing: false }));
  expect(button(box, '开始书写').disabled).toBe(false);
});

it('asks to turn the stack over again after a reload', async () => {
  useMachineStore.setState({ machineState: 'PAPER_CHANGE' });
  vi.spyOn(useDocumentLayoutStore.getState(), 'showLayout').mockResolvedValue(undefined as never);
  vi.spyOn(useDocumentLayoutStore.getState(), 'ensurePagePaths').mockResolvedValue(null as never);
  vi.spyOn(restClient, 'getCurrentJob').mockResolvedValue({
    active: {
      job_id: 'job', layout_id: 'ly', job_state: 'WAIT_PAPER', page_indices: [0, 2, 1], duplex: true,
      current_page_index: 2, next_page_index: 1, progress: null,
      next_sheet: { side: 'back', flip: true, sheet_page_index: 0, on_top: true, blank_backs: [2] },
    },
    recoverable: null,
  } as never);
  await useMachineStore.getState().syncJob();
  const box = await render(<PaperChangeModal />);
  expect(box.textContent).toContain('请把整叠纸翻面');
  expect(box.textContent).toContain('它的背面写第 2 页');
  // Not at once: the window opens by itself, maybe under a click meant for something else
  const confirm = () => button(box, '已翻面放好，开始第 2 页');
  expect(confirm().disabled).toBe(true);
  await act(() => new Promise((resolve) => window.setTimeout(resolve, 650)));
  expect(confirm().disabled).toBe(false);
});

it('ticks both sides again only when a past job is loaded for rewriting', async () => {
  vi.spyOn(restClient, 'getJobRewrite').mockResolvedValue({
    layout_id: 'ly', doc_id: null, document_name: null, page_indices: [0, 2, 1], duplex: true, source_changed: false,
  } as never);
  vi.spyOn(restClient, 'listDocuments').mockResolvedValue([]);
  vi.spyOn(restClient, 'getLayout').mockResolvedValue(useDocumentLayoutStore.getState().layout as never);
  vi.spyOn(useDocumentLayoutStore.getState(), 'ensurePagePaths').mockResolvedValue(null as never);
  await useHistoryStore.getState().rewrite('job');
  expect(useViewportStore.getState()).toMatchObject({ duplex: true, writeScope: 'all' });
});
