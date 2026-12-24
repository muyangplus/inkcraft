import { expect, it } from 'vitest';
import { decodeF32Paths } from './f32PathDecoder';
import { strokesInRect, subsetPaths } from './strokeSelection';

/** Three strokes: two on the first line, one long one on the second. */
const page = decodeF32Paths(
  new Float32Array([
    10, 10, 0, 14, 10, 2,
    20, 10, 0, 20, 14, 1, 24, 14, 2,
    10, 30, 0, 60, 30, 2,
  ]).buffer,
  { penRuns: [[0, 2], [1, 1]] },
);

it('selects strokes by their middle', () => {
  expect(strokesInRect(page, { x0: 0, y0: 0, x1: 100, y1: 20 })).toEqual([0, 1]);
  // Touches the long stroke but not its middle
  expect(strokesInRect(page, { x0: 0, y0: 25, x1: 20, y1: 35 })).toEqual([]);
});

it('keeps coordinates, pens and outline of the selected strokes', () => {
  const part = subsetPaths(page, [1, 2]);
  expect(part.strokeCount).toBe(2);
  expect(part.segCount).toBe(3);
  expect([...part.strokePens]).toEqual([0, 1]);
  expect(part.bbox).toEqual([10, 10, 60, 30]);
  expect(part.data).toBe(page.data);
});
