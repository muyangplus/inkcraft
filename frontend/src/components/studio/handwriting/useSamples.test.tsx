import { act } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { restClient } from '../../../api/restClient';
import type { HandwritingSession } from '../../../api/types';
import { render, unmountAll } from '../../../test/render';
import { useSamples } from './useSamples';

const session: HandwritingSession = {
  session_id: 'hws_1', name: '我', writer_id: null, writer_name: null, chars: ['十', '三'],
  repeats: 2, written: { 三: 1 }, in_font: [], baseline_y: 800, created_at: '',
};
let api: ReturnType<typeof useSamples>;
const Probe = () => {
  api = useSamples(session);
  return null;
};

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  unmountAll();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it('saves by itself, keeps what could not be saved and tries it again', async () => {
  const save = vi
    .spyOn(restClient, 'saveHandwritingSamples')
    .mockRejectedValueOnce(new Error('断线'))
    .mockImplementation(async (_, char) => ({ char, checks: [{ problem: null, recognized: true }] }));
  await render(<Probe />);

  act(() => api.set('十', [[[[1, 2], [3, 4]]], []]));
  expect(api.written.has('十')).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(api.error).toBe('断线');
  expect(api.get('十')?.[0]).toHaveLength(1);

  await act(async () => expect(await api.flush()).toBe(true));
  expect(save).toHaveBeenLastCalledWith('hws_1', '十', [[[1, 2, 3, 4]]]);
  expect(api.error).toBeNull();
  expect(api.checks['十']).toHaveLength(1);
});

it('reads characters written earlier before they can be changed', async () => {
  vi.spyOn(restClient, 'getHandwritingSamples').mockResolvedValue({ char: '三', samples: [[[5, 6, 7, 8]]] });
  await render(<Probe />);
  expect(api.get('三')).toBeUndefined();
  await act(() => api.load('三'));
  expect(api.get('三')).toEqual([[[[5, 6], [7, 8]]], []]);
});
