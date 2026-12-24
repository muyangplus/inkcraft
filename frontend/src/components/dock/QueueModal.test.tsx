import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import { DEFAULT_LAYOUT_CONFIG } from '../../api/types';
import { decodeF32Paths } from '../../canvas/f32PathDecoder';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useQueueStore } from '../../stores/useQueueStore';
import { useSelectionStore } from '../../stores/useSelectionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { button, click, render } from '../../test/render';
import { QueueModal } from './QueueModal';
import { RunDock } from './RunDock';

const paths = decodeF32Paths(
  new Float32Array([10, 10, 0, 14, 10, 2, 20, 10, 0, 24, 14, 2, 10, 30, 0, 14, 30, 2]).buffer,
);
const item = (n: number, over: object = {}) => ({
  item_id: `q${n}`, layout_id: `ly${n}`, document_name: `文稿${n}`, page_indices: [0], duplex: false,
  status: 'waiting', missing_count: 0, first_pen: null, blocker: null, ...over,
});
const queue = (items: object[], next: string | null, keeps_zero = false) =>
  ({ items, next_item_id: next, keeps_zero }) as never;
const waitForConfirm = () => act(() => new Promise((resolve) => window.setTimeout(resolve, 650)));
const showLayout = vi.fn(async (layoutId: string) => {
  const layout = useDocumentLayoutStore.getState().layout!;
  useDocumentLayoutStore.setState({ layout: { ...layout, layout_id: layoutId } });
});

beforeEach(() => {
  vi.restoreAllMocks();
  showLayout.mockClear();
  vi.spyOn(restClient, 'createJob').mockResolvedValue({ job_id: 'job', job_state: 'STREAMING' } as never);
  useMachineStore.setState({
    machineState: 'IDLE', jobState: null, activeJobId: null, recoverableJob: null, workZero: 'set',
    aligned: false, busyAction: null,
  });
  useViewportStore.setState({ writeScope: 'all', duplex: false, activeModal: null, toasts: [] });
  useSelectionStore.setState({ selection: null, mode: 'replace' });
  useQueueStore.setState({ items: [], nextItemId: null, keepsZero: false, busy: false });
  useDocumentLayoutStore.setState({
    layout: {
      layout_id: 'own', page_count: 2, batch: null, config: DEFAULT_LAYOUT_CONFIG,
      pages: [0, 1].map((page_index) => ({
        page_index, bbox: [10, 10, 900, 200], stats: { stroke_count: 3, est_s: 30, draw_mm: 3, travel_mm: 3 },
        missing_glyphs: [{ char: '鑫', policy: 'blank', page_index }],
      })),
    } as never,
    currentPageIndex: 0,
    activePagePaths: paths,
    composing: false,
    composeAfterJob: false,
    showLayout: showLayout as never,
  });
});

describe('writing only a selection', () => {
  it('sends the selected strokes of this page and nothing else', async () => {
    const box = await render(<RunDock />);
    await act(async () => useSelectionStore.getState().selectRect({ x0: 0, y0: 0, x1: 50, y1: 20 }));
    expect(box.textContent).toContain('只写选中的 2 笔');
    // The rest of the page lies outside the workspace and lacks a character; neither matters here
    await click(button(box, '开始书写'));
    expect(restClient.createJob).toHaveBeenCalledWith(
      expect.objectContaining({ page_indices: [0], selection: [0, 1], duplex: false }),
    );
  });

  it('adds to and removes from what is selected', () => {
    const { selectRect } = useSelectionStore.getState();
    selectRect({ x0: 0, y0: 0, x1: 16, y1: 20 });
    selectRect({ x0: 0, y0: 25, x1: 50, y1: 35 }, 'add');
    expect(useSelectionStore.getState().selection?.strokes).toEqual([0, 2]);
    selectRect({ x0: 0, y0: 0, x1: 16, y1: 20 }, 'remove');
    expect(useSelectionStore.getState().selection?.strokes).toEqual([2]);
  });

  it('means nothing on another page', async () => {
    useSelectionStore.getState().setSelection('own', 1, [0]);
    const box = await render(<RunDock />);
    expect(box.textContent).not.toContain('只写选中');
  });

  it('asks for the old zero point when it is lost, even with auto-zero on', async () => {
    const profile = useMachineStore.getState().getActiveProfile();
    useMachineStore.setState({ workZero: 'unknown', profiles: [{ ...profile, auto_zero_on_start: true }] });
    useSelectionStore.getState().setSelection('own', 0, [0]);
    const box = await render(<RunDock />);
    await click(button(box, '开始书写'));
    expect(box.textContent).toContain('补写要对准纸上原来的字');
    expect(restClient.createJob).not.toHaveBeenCalled();
    useMachineStore.setState({ profiles: [profile] });
  });
});

describe('the writing queue', () => {
  it('starts the next document only after the paper is confirmed, then gives the canvas back', async () => {
    const waiting = queue([item(1, { status: 'done' }), item(2)], 'q2', true);
    vi.spyOn(restClient, 'getQueue').mockResolvedValue(waiting);
    vi.spyOn(restClient, 'startQueueItem').mockResolvedValue({
      job_id: 'job2', job_state: 'STREAMING', page_index: 0,
    } as never);
    const box = await render(<QueueModal />);
    const done = { job_id: 'job1', event: 'job_done', page_index: 0, message: '', next_in_queue: '文稿2' } as const;
    await act(async () => useQueueStore.getState().handleJobEvent(done));

    expect(box.textContent).toContain('换纸后写下一份：文稿2');
    const start = () => button(box, '纸已放好，开始写');
    expect(start().disabled).toBe(true);
    await waitForConfirm();
    await click(start());
    expect(restClient.startQueueItem).toHaveBeenCalledWith('q2');
    expect(useMachineStore.getState().activeJobId).toBe('job2');
    expect(useViewportStore.getState().activeModal).toBeNull();
    expect(useDocumentLayoutStore.getState().layout?.layout_id).toBe('ly2');

    useMachineStore.setState({ activeJobId: null });
    await act(async () => useQueueStore.getState().handleJobEvent({ ...done, next_in_queue: null }));
    expect(useDocumentLayoutStore.getState().layout?.layout_id).toBe('own');
  });

  it('does not take away a window that is open', async () => {
    vi.spyOn(restClient, 'getQueue').mockResolvedValue(queue([item(2)], 'q2'));
    useViewportStore.setState({ activeModal: 'glyph-editor' });
    useQueueStore.getState().handleJobEvent({
      job_id: 'j', event: 'job_done', page_index: 0, message: '', next_in_queue: '文稿2',
    });
    expect(useViewportStore.getState().activeModal).toBe('glyph-editor');
  });

  it('cannot start while the machine is not ready', async () => {
    vi.spyOn(restClient, 'getQueue').mockResolvedValue(queue([item(1)], 'q1'));
    useMachineStore.setState({ machineState: 'DISCONNECTED' });
    useViewportStore.setState({ activeModal: 'queue' });
    const box = await render(<QueueModal />);
    await waitForConfirm();
    expect(button(box, '纸已放好，开始写').disabled).toBe(true);
    expect(box.textContent).toContain('写字机就绪后才能开始');
  });
});
