import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { DEFAULT_LAYOUT_CONFIG } from '../api/types';
import { watchComposeAfterJob } from './composeAfterJob';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

const store = useDocumentLayoutStore;
const layout = (layout_id: string) =>
  ({ layout_id, page_count: 3, pages: [], batch: null, config: DEFAULT_LAYOUT_CONFIG }) as never;
const shown = () => store.getState().layout?.layout_id;
const biggerText = () =>
  store.getState().updateConfig((c) => ({ ...c, text: { ...c.text, font_size_mm: c.text.font_size_mm + 1 } }), true);
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

let stop = () => {};

beforeEach(() => {
  vi.restoreAllMocks();
  useViewportStore.setState({ toasts: [] });
  useMachineStore.setState({ machineState: 'RUNNING', activeJobId: 'job', busyAction: null });
  store.setState({
    currentDoc: { doc_id: 'doc' } as never,
    layout: layout('written'),
    currentPageIndex: 2,
    composing: false,
    composeAfterJob: false,
  });
  vi.spyOn(store.getState(), 'ensurePagePaths').mockResolvedValue(null);
  vi.spyOn(restClient, 'createLayout').mockResolvedValue({ layout_id: 'new' } as never);
  vi.spyOn(restClient, 'getLayout').mockImplementation(async (id) => layout(id));
  stop = watchComposeAfterJob();
});
afterEach(() => stop());

describe('changes while a job is running', () => {
  it('leave the written layout on the canvas and take effect once, afterwards', async () => {
    biggerText();
    biggerText();
    await settled();
    expect(restClient.createLayout).not.toHaveBeenCalled();
    expect(shown()).toBe('written');
    expect(useViewportStore.getState().toasts).toHaveLength(1);

    useMachineStore.setState({ activeJobId: null, machineState: 'ESTOPPED' });
    expect(restClient.createLayout).not.toHaveBeenCalled();
    useMachineStore.setState({ machineState: 'IDLE' });
    useMachineStore.setState({ pen: 'up' });
    await settled();
    expect(restClient.createLayout).toHaveBeenCalledTimes(1);
    expect(restClient.createLayout).toHaveBeenCalledWith('doc', null, store.getState().config);
    expect(shown()).toBe('new');
  });

  it('wait too when writing starts before composing has ended', async () => {
    useMachineStore.setState({ machineState: 'IDLE', activeJobId: null });
    biggerText();
    useMachineStore.setState({ busyAction: 'startJob' });
    await settled();
    expect(shown()).toBe('written');
    expect(store.getState()).toMatchObject({ composing: false, composeAfterJob: true });

    useMachineStore.setState({ busyAction: null }); // the machine refused the job
    await settled();
    expect(shown()).toBe('new');
  });

  it('are not announced while the page is opening during a job', async () => {
    store.setState({ layout: null });
    await store.getState().composeNow();
    expect(useViewportStore.getState().toasts).toHaveLength(0);
    expect(store.getState().composeAfterJob).toBe(true);
  });

  it('keep the written page when the document is closed', async () => {
    store.getState().clearDocument();
    expect(store.getState()).toMatchObject({ currentDoc: null, currentPageIndex: 2 });
    expect(shown()).toBe('written');
    useMachineStore.setState({ activeJobId: null, machineState: 'IDLE' });
    await settled();
    expect(store.getState().layout).toBeNull();
  });
});
