import { restClient } from '../api/restClient';

/** Polls a background task until it is done; resolves with its result, rejects if it failed. */
export async function waitForTask<T>(
  taskId: string,
  onProgress?: (pct: number, message: string) => void,
): Promise<T> {
  for (;;) {
    const task = await restClient.getTask(taskId);
    if (task.state === 'failed') throw new Error(task.error || task.message);
    if (task.state === 'done') return task.result as T;
    onProgress?.(task.pct, task.message);
    await new Promise((r) => setTimeout(r, 300));
  }
}

export const errorText = (err: unknown): string => (err instanceof Error ? err.message : String(err));
