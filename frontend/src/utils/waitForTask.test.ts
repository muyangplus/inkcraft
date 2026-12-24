import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { nextComposeSeq, waitForLayoutTask, currentComposeSeq } from '../stores/slices/storeTypes';
import { pollTask, waitForTask } from './waitForTask';

const status = (state: string, extra: object = {}) =>
  ({ task_id: 't', kind: 'parse', state, stage: '', pct: 5, message: '正在解析', ...extra }) as never;

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('waiting for a background task', () => {
  it('goes on as long as the task does', async () => {
    let polls = 0;
    vi.spyOn(restClient, 'getTask').mockImplementation(async () =>
      (polls += 1) > 4000 ? status('done', { result: { doc_id: 'd' } }) : status('running'),
    );
    const result = waitForTask('t');
    await vi.advanceTimersByTimeAsync(20 * 60_000);
    expect(await result).toEqual({ doc_id: 'd' });
  });

  it('gives the reason of a failure', async () => {
    vi.spyOn(restClient, 'getTask').mockResolvedValue(status('failed', { error: '文件已损坏' }));
    await expect(pollTask('t')).rejects.toThrow('文件已损坏');
  });

  it('has the server drop a layout that something newer replaces', async () => {
    vi.spyOn(restClient, 'getTask').mockResolvedValue(status('running'));
    const cancel = vi.spyOn(restClient, 'cancelTask').mockResolvedValue(status('failed'));
    const mine = nextComposeSeq();
    const waiting = waitForLayoutTask('t', () => mine === currentComposeSeq());
    await vi.advanceTimersByTimeAsync(500);
    expect(cancel).not.toHaveBeenCalled();
    nextComposeSeq();
    await vi.advanceTimersByTimeAsync(500);
    await waiting;
    expect(cancel).toHaveBeenCalledExactlyOnceWith('t');
  });
});
