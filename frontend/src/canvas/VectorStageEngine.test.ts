import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { VectorStageEngine } from './VectorStageEngine';

let resize: () => void = () => undefined;
let stage = { x: 0, y: 0, w: 1000, h: 800 };
let engine: VectorStageEngine;
const reported = vi.fn();

beforeEach(() => {
  stage = { x: 0, y: 0, w: 1000, h: 800 };
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  const canvas = document.createElement('canvas');
  Object.defineProperty(canvas, 'clientWidth', { get: () => stage.w });
  Object.defineProperty(canvas, 'clientHeight', { get: () => stage.h });
  canvas.getBoundingClientRect = () => new DOMRect(stage.x, stage.y, stage.w, stage.h);
  reported.mockReset();
  engine = new VectorStageEngine({
    mainCanvas: canvas,
    topRuler: document.createElement('canvas'),
    leftRuler: document.createElement('canvas'),
    onCameraChange: reported,
  });
  resize();
});
afterEach(() => {
  engine.destroy();
  vi.unstubAllGlobals();
});

it('adds up zoom steps that arrive before the first one has finished', () => {
  engine.fitToViewport();
  const start = engine.getCamera().zoom;
  engine.zoomAtScreenPoint(1.2, 500, 400, 160);
  engine.zoomAtScreenPoint(1.2, 500, 400, 160);
  expect(reported.mock.lastCall![0]).toBeCloseTo(start * 1.44);
});

it('keeps the point under the pointer in place', () => {
  engine.fitToViewport();
  const before = engine.screenToWorld(300, 200);
  engine.zoomAtScreenPoint(1.5, 300, 200);
  const after = engine.screenToWorld(300, 200);
  expect(after.x).toBeCloseTo(before.x);
  expect(after.y).toBeCloseTo(before.y);
});

it('holds the sheet still on the screen when a panel opens, then heads for the new fit', () => {
  engine.fitToViewport();
  const { panX } = engine.getCamera();
  stage = { x: 336, y: 0, w: 664, h: 800 };
  resize();
  expect(engine.getCamera().panX).toBeCloseTo(panX - 336);
  const [zoom, targetX] = reported.mock.lastCall!;
  // Centred in the narrower stage
  expect(targetX + (210 * zoom * 2.85) / 2).toBeCloseTo(332);
});

it('stays where the user moved the sheet, and lets dragging take over', () => {
  engine.fitToViewport();
  engine.zoomAtScreenPoint(2, 500, 400, 160);
  engine.panBy(10, 0);
  const moved = engine.getCamera();
  expect(reported.mock.lastCall).toEqual([moved.zoom, moved.panX, moved.panY]);
  stage = { ...stage, w: 1020 };
  resize();
  expect(engine.getCamera().panX).toBeCloseTo(moved.panX + 10);
  expect(engine.getCamera().zoom).toBe(moved.zoom);
});
