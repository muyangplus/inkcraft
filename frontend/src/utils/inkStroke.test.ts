import { describe, expect, it } from 'vitest';
import { finishStroke, flatten, unflatten, type InkPoint } from './inkStroke';

describe('finishStroke', () => {
  it('keeps start, end and direction, and drops points nobody would miss', () => {
    const raw = Array.from({ length: 101 }, (_, i): InkPoint => [900 - i * 8, 500 + (i % 2) * 0.8]);
    expect(finishStroke(raw, 1000, 1000)).toEqual([
      [900, 500],
      [100, 500],
    ]);
  });

  it('keeps corners', () => {
    const raw: InkPoint[] = [];
    for (let i = 0; i <= 50; i++) raw.push([100 + i * 10, 200]);
    for (let i = 1; i <= 50; i++) raw.push([600, 200 + i * 10]);
    const line = finishStroke(raw, 1000, 1000);
    expect(line.some(([x, y]) => Math.hypot(x - 600, y - 200) < 10)).toBe(true);
    expect(line.length).toBeLessThan(8);
  });

  it('does not round corners when the pen moved fast and left few points', () => {
    const line = finishStroke([[100, 200], [350, 200], [600, 200], [600, 450], [600, 700]], 1000, 1000);
    expect(line.some(([x, y]) => Math.hypot(x - 600, y - 200) < 10)).toBe(true);
  });

  it('turns a tap into a dot that stays on the pad', () => {
    expect(finishStroke([[999, 40]], 1000, 1000)).toEqual([
      [992, 40],
      [1000, 40],
    ]);
  });

  it('holds back what goes over the edge', () => {
    const line = finishStroke([[500, 500], [1200, -80]], 1000, 1000);
    expect(line).toEqual([
      [500, 500],
      [1000, 0],
    ]);
  });
});

it('converts to flat coordinates and back', () => {
  const strokes: InkPoint[][] = [[[1, 2], [3, 4]], [[5, 6], [7, 8]]];
  expect(flatten(strokes)).toEqual([[1, 2, 3, 4], [5, 6, 7, 8]]);
  expect(unflatten(flatten(strokes))).toEqual(strokes);
});
