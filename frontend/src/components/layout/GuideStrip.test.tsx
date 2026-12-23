import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import type { MachineState } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useGuideStore, watchGuideSteps } from '../../stores/useGuideStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { useWriterStore } from '../../stores/useWriterStore';
import { button, click, render } from '../../test/render';
import { WriterListPanel } from '../studio/WriterListPanel';
import { GuideStrip } from './GuideStrip';
import { HelpCard } from './HelpCard';

const KEY = 'inkcraft_guide_v1';
const saved = () => JSON.parse(localStorage.getItem(KEY) ?? 'null');
const writer = (writer_id: string) =>
  ({ writer_id, writer_name: writer_id, builder: '', glyph_count: 1, variant_count: 1 }) as never;
const machine = (machineState: MachineState, mock: boolean) =>
  act(async () => useMachineStore.setState({ machineState, mock }));

let stop: () => void;

beforeEach(() => {
  vi.restoreAllMocks();
  stop?.();
  useGuideStore.setState({ open: false, done: [], reopened: 0 });
  useMachineStore.setState({ machineState: 'DISCONNECTED', mock: false, jobState: null, activeJobId: null });
  useDocumentLayoutStore.setState({ currentDoc: null, layout: null, composing: false });
  useWriterStore.setState({ writers: [], activeWriterId: null });
  useViewportStore.setState({ appMode: 'production', activeModal: null, toasts: [], leftTab: 'document' });
  stop = watchGuideSteps();
});

async function firstStart(has_data = false): Promise<HTMLElement> {
  vi.spyOn(restClient, 'usage').mockResolvedValue({ has_data });
  await useGuideStore.getState().begin();
  return render(<GuideStrip />);
}

describe('when it appears', () => {
  it('appears on a fresh installation and stays away once skipped', async () => {
    const box = await firstStart();
    expect(box.textContent).toContain('选书写者');
    await click(button(box, '跳过引导'));
    expect(box.textContent).toBe('');

    useGuideStore.setState({ open: true });
    await useGuideStore.getState().begin(); // the next start
    expect(useGuideStore.getState().open).toBe(false);
    expect(restClient.usage).toHaveBeenCalledTimes(1);
  });

  it('keeps the progress over a reload', async () => {
    await firstStart();
    useGuideStore.getState().complete('writer');
    useGuideStore.setState({ open: false, done: [] });
    await useGuideStore.getState().begin();
    expect(useGuideStore.getState()).toMatchObject({ open: true, done: ['writer'] });
  });

  it('does not bother anyone who has data on the server', async () => {
    expect((await firstStart(true)).textContent).toBe('');
    expect(saved()).toEqual({ open: false, done: [] });
  });

  it.each(['handwrite_theme_v2', 'inkcraft.update.lastVersion', 'inkcraft_panels_v1'])(
    'does not bother anyone whose browser has %s',
    async (key) => {
      localStorage.setItem(key, 'x');
      expect((await firstStart()).textContent).toBe('');
      expect(restClient.usage).not.toHaveBeenCalled();
    },
  );

  it('stays away when the server does not answer or nothing can be stored', async () => {
    vi.spyOn(restClient, 'usage').mockRejectedValue(new Error('offline'));
    await useGuideStore.getState().begin();
    expect(useGuideStore.getState().open).toBe(false);
    expect(saved()).toBeNull();

    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    await firstStart();
    expect(useGuideStore.getState().open).toBe(false);
  });

  it('reopens from the settings, takes the focus, and starts over once finished', async () => {
    const box = await firstStart(true);
    useViewportStore.setState({ activeModal: 'about' });
    const help = await render(<HelpCard health={null} />);
    await click(button(help, '打开首次使用引导'));
    expect(useViewportStore.getState().activeModal).toBeNull();
    expect(document.activeElement).toBe(box.querySelector('section'));

    await act(async () => useGuideStore.setState({ done: ['writer', 'document', 'simulate', 'connect'] }));
    expect(box.textContent).toContain('四步都完成了');
    await click(button(box, '完成'));
    await act(async () => useGuideStore.getState().reopen());
    expect(useGuideStore.getState().done).toEqual([]);
  });
});

describe('progress', () => {
  it('counts a writer only when the user picks one, also the one that was active already', async () => {
    const box = await firstStart();
    await act(async () => useWriterStore.setState({ writers: [writer('w1')], activeWriterId: 'w1' }));
    expect(useGuideStore.getState().done).toEqual([]);
    await click(button(box, '打开笔迹列表'));
    expect(useViewportStore.getState().leftTab).toBe('writer');
    expect(useGuideStore.getState().done).toEqual([]);

    HTMLCanvasElement.prototype.getContext = (() => null) as never;
    vi.spyOn(useDocumentLayoutStore.getState(), 'composeNow').mockResolvedValue(undefined as never);
    const list = await render(<WriterListPanel embedded />);
    const card = list.querySelector<HTMLElement>('.writer-card')!;
    await act(async () => card.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })));
    expect(useGuideStore.getState().done).toEqual(['writer']);
  });

  it('counts a document once it is open', async () => {
    await firstStart();
    await act(async () => useDocumentLayoutStore.setState({ currentDoc: { doc_id: 'd' } as never }));
    expect(useGuideStore.getState().done).toEqual(['document']);
  });

  it('counts only a finished job, and only on the simulator', async () => {
    await firstStart();
    const finish = async (mock: boolean, jobState: 'COMPLETED' | 'ABORTED') => {
      await act(async () => useMachineStore.setState({ mock, jobState: 'STREAMING' }));
      await act(async () => useMachineStore.setState({ jobState }));
    };
    await finish(false, 'COMPLETED');
    await finish(true, 'ABORTED');
    expect(useGuideStore.getState().done).toEqual([]);
    await finish(true, 'COMPLETED');
    expect(useGuideStore.getState().done).toEqual(['simulate']);
  });

  it('counts a connection only to a real machine', async () => {
    await firstStart();
    await machine('CONNECTING', false);
    await machine('ERROR', false);
    await machine('IDLE', true);
    expect(useGuideStore.getState().done).toEqual([]);
    await machine('DISCONNECTED', false);
    await machine('IDLE', false);
    expect(useGuideStore.getState().done).toEqual(['connect']);
  });
});

describe('safety', () => {
  const steps = async (...done: string[]) => {
    const box = await firstStart();
    await act(async () => {
      useDocumentLayoutStore.setState({ layout: {} as never });
      useGuideStore.setState({ done: done as never });
    });
    return box;
  };

  it('neither disconnects nor switches a real machine for the simulation', async () => {
    const box = await steps('writer', 'document');
    const setMock = vi.spyOn(useMachineStore.getState(), 'setMock');
    useViewportStore.setState({ machinePanelOpen: false });
    const calls = [vi.spyOn(restClient, 'connectMachine'), vi.spyOn(restClient, 'disconnectMachine')];
    await machine('IDLE', false);
    expect(box.textContent).toContain('连着真实写字机');
    for (const b of box.querySelectorAll('button')) {
      if (!b.textContent?.includes('跳过引导')) await click(b);
    }
    expect(useViewportStore.getState().machinePanelOpen).toBe(true);
    expect(setMock).not.toHaveBeenCalled();
    calls.forEach((call) => expect(call).not.toHaveBeenCalled());
    expect(useMachineStore.getState().mock).toBe(false);
  });

  it('turns the simulation on only when asked, and leaves connecting to the user', async () => {
    const connect = vi.spyOn(restClient, 'connectMachine');
    const box = await steps('writer', 'document');
    expect(useMachineStore.getState().mock).toBe(false);
    await click(button(box, '打开仿真模式'));
    expect(useMachineStore.getState().mock).toBe(true);
    expect(box.textContent).toContain('不会驱动真实的机器');
    expect(connect).not.toHaveBeenCalled();
  });

  it('only opens the panel for the real machine and tells where the E-STOP is', async () => {
    const connect = vi.spyOn(restClient, 'connectMachine');
    const box = await steps('writer', 'document', 'simulate');
    expect(box.textContent).toContain('急停在窗口右上角');
    useViewportStore.setState({ machinePanelOpen: false });
    await click(button(box, '打开写字机面板'));
    expect(useViewportStore.getState().machinePanelOpen).toBe(true);
    expect(connect).not.toHaveBeenCalled();
  });

  it('leaves the page while a real machine writes, but not during the simulation', async () => {
    const box = await steps('writer', 'document');
    await machine('RUNNING', true);
    expect(box.textContent).toContain('正在仿真书写');
    await machine('RUNNING', false);
    expect(box.textContent).toBe('');
  });

  it('lets every key through', async () => {
    const box = await steps();
    const seen: string[] = [];
    const listen = (e: KeyboardEvent) => {
      if (!e.defaultPrevented) seen.push(e.key);
    };
    window.addEventListener('keydown', listen);
    for (const key of ['Escape', ' ']) {
      box.querySelector('button')!.dispatchEvent(
        new KeyboardEvent('keydown', { key, shiftKey: key === ' ', bubbles: true, cancelable: true }),
      );
    }
    window.removeEventListener('keydown', listen);
    expect(seen).toEqual(['Escape', ' ']);
    expect(useGuideStore.getState().open).toBe(true);
  });
});
