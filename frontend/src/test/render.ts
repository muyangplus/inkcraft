import { act, type ReactElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';

const roots: Root[] = [];

export async function render(element: ReactElement): Promise<HTMLElement> {
  const box = document.body.appendChild(document.createElement('div'));
  const root = createRoot(box);
  roots.push(root);
  await act(async () => root.render(element));
  return box;
}

export function unmountAll(): void {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.replaceChildren();
}

/** The button with exactly this text or accessible name. */
export function button(box: HTMLElement, name: string): HTMLButtonElement {
  const found = Array.from(box.querySelectorAll('button')).find(
    (b) => (b.getAttribute('aria-label') ?? b.textContent)?.trim() === name,
  );
  if (!found) throw new Error(`No button "${name}" in: ${box.textContent}`);
  return found;
}

export async function click(element: HTMLElement): Promise<void> {
  await act(async () => element.click());
}
