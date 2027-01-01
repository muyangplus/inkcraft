import { act } from 'react';
import { expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import { useViewportStore } from '../../stores/useViewportStore';
import { useWriterStore } from '../../stores/useWriterStore';
import { render } from '../../test/render';
import { FontBuilderModal } from './FontBuilderModal';

it('does not keep showing a build that was refused', async () => {
  vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('offline'));
  const build = vi.spyOn(restClient, 'startLocalFontBuild').mockRejectedValue(new Error('正在写字'));
  useViewportStore.setState({ activeModal: 'font-builder', toasts: [] });
  const box = await render(<FontBuilderModal />);
  const sample = Array.from(box.querySelectorAll('label')).find((l) => l.textContent?.includes('合成样例'))!;
  const check = sample.querySelector('input')!;
  if (!check.checked) await act(async () => check.click());
  const name = box.querySelector<HTMLInputElement>('input[type="text"], input:not([type])')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(name, '小明');
    name.dispatchEvent(new Event('input', { bubbles: true }));
  });
  const start = Array.from(box.querySelectorAll('button')).find((b) => b.textContent?.includes('开始本机训练'))!;
  await act(async () => start.click());
  expect(build).toHaveBeenCalled();
  expect(useWriterStore.getState().fontBuildTask).toBeNull();
});
