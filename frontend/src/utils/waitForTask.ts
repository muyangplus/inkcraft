import type { TaskStatus } from '../api/types';
import { restClient } from '../api/restClient';

interface WaitOptions {
  onStatus?: (task: TaskStatus) => void;
  /** Once this is false nobody waits any more, and the result is null. */
  isWanted?: () => boolean;
  intervalMs?: number;
}

/**
 * Polls a background task until it is done; resolves with its last status, rejects if it failed.
 * There is no time limit: a long document or a full font takes minutes, and a task that was cut off
 * by a restart is reported as failed.
 */
export async function pollTask(
  taskId: string,
  { onStatus, isWanted = () => true, intervalMs = 300 }: WaitOptions = {},
): Promise<TaskStatus | null> {
  while (isWanted()) {
    const task = await restClient.getTask(taskId);
    if (!isWanted()) break;
    onStatus?.(task);
    if (task.state === 'failed') throw new Error(task.error || task.message || '任务失败');
    if (task.state === 'done') return task;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return null;
}

/** Like `pollTask`, for the result alone. */
export async function waitForTask<T>(
  taskId: string,
  onProgress?: (pct: number, message: string) => void,
): Promise<T> {
  const task = await pollTask(taskId, { onStatus: (t) => onProgress?.(t.pct, t.message) });
  return task?.result as T;
}

export const errorText = (err: unknown): string => (err instanceof Error ? err.message : String(err));
