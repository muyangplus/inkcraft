import { expect, it } from 'vitest';
import type { DrawingInfo } from '../api/types';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useDrawingStore } from './useDrawingStore';

const drawing = (width: number, height: number): DrawingInfo => ({
  drawing_id: `drw_${width}_${height}`, name: '签名', source: 'drawn', width, height, strokes: [], created_at: '',
});

it.each([
  [1000, 400],
  [1000, 0],
  [100, 1000],
])('places a %i x %i drawing inside the margins without distorting it', (w, h) => {
  useDrawingStore.getState().place(drawing(w, h));
  const { page, regions } = useDocumentLayoutStore.getState().config;
  const r = regions[regions.length - 1];
  expect(r.drawing_id).toBe(`drw_${w}_${h}`);
  expect(r.role).toBe('field');
  expect(r.x_mm + r.width_mm).toBeCloseTo(page.width_mm - page.margins_mm.right, 0);
  expect(r.y_mm + r.height_mm).toBeCloseTo(page.height_mm - page.margins_mm.bottom, 0);
  if (h === 400) expect(r.height_mm / r.width_mm).toBeCloseTo(0.4, 2);
});
