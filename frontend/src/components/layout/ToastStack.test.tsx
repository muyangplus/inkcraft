import { act } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useViewportStore } from '../../stores/useViewportStore';
import { render } from '../../test/render';
import { ToastStack } from './ToastStack';

const items = (box: HTMLElement) =>
  Array.from(box.querySelectorAll('.toast-item')).map(
    (el) => `${el.textContent}${el.classList.contains('is-leaving') ? ' (leaving)' : ''}`,
  );
const push = (message: string) => act(() => useViewportStore.getState().pushToast(message));

beforeEach(() => {
  vi.useFakeTimers();
  useViewportStore.setState({ toasts: [] });
});
afterEach(() => {
  vi.useRealTimers();
});

it('fades a closed message out, then removes it', async () => {
  const box = await render(<ToastStack />);
  push('one');
  push('two');
  expect(items(box)).toEqual(['one', 'two']);

  act(() => box.querySelector<HTMLButtonElement>('.toast-item')!.click());
  expect(items(box)).toEqual(['one (leaving)', 'two']);
  act(() => vi.advanceTimersByTime(200));
  expect(items(box)).toEqual(['two']);
});

it('replaces a repeated message at once', async () => {
  const box = await render(<ToastStack />);
  push('same');
  push('same');
  expect(items(box)).toEqual(['same']);
});

it('still closes messages by itself', async () => {
  const box = await render(<ToastStack />);
  push('one');
  act(() => vi.advanceTimersByTime(3400));
  act(() => vi.advanceTimersByTime(200));
  expect(items(box)).toEqual([]);
});
