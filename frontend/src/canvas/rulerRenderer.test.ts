import { expect, it, vi } from 'vitest';
import type { StageColors } from '../theme/palette';
import { renderRulers } from './rulerRenderer';

function ruler(width: number, height: number) {
  const labels: number[] = [];
  const ctx = new Proxy({ fillText: (text: string) => labels.push(Number(text)) } as Record<string, unknown>, {
    get: (target, key: string) => target[key] ?? vi.fn(),
  });
  const canvas = { clientWidth: width, clientHeight: height, getContext: () => ctx };
  return { labels, canvas: canvas as unknown as HTMLCanvasElement };
}

it('labels both rulers at round numbers, wherever the page has been moved to', () => {
  const top = ruler(600, 20);
  const left = ruler(20, 600);
  renderRulers({
    topCanvas: top.canvas,
    leftCanvas: left.canvas,
    scalePxPerMm: 3,
    offsetX: -47,
    offsetY: -47,
    cursorMm: null,
    colors: {} as StageColors,
  });
  for (const { labels } of [top, left]) {
    expect(labels.length).toBeGreaterThan(5);
    expect(labels.filter((mm) => mm % 25 !== 0)).toEqual([]);
  }
});
