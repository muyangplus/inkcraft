import type { DecodedPagePaths } from './f32PathDecoder';
import { paintStrokes } from './penPaint';

const MAX_CANVAS_DIM = 4096;
const DIMMED_INK = 'rgba(71, 85, 105, 0.25)';

function rasterBucket(scalePxPerMm: number): number {
  return scalePxPerMm < 2.2 ? 2.2 : scalePxPerMm < 4.5 ? 4.5 : 8.0;
}

/** Ink of a whole page. The line width follows the raster, so both ways of drawing look alike. */
export function paintPageInk(
  ctx: CanvasRenderingContext2D,
  paths: DecodedPagePaths,
  scalePxPerMm: number,
  inkColor: string,
  penColors: string[] | null,
  dimmed: boolean,
): void {
  ctx.save();
  ctx.lineWidth = Math.max(0.36, 0.9 / rasterBucket(scalePxPerMm));
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  paintStrokes(ctx, paths, 0, paths.strokeCount, dimmed ? DIMMED_INK : inkColor, dimmed ? null : penColors);
  ctx.restore();
}

/**
 * Offscreen raster cache for Layer 2 single-line ink strokes.
 * Keys by unique path object identity + DPR + zoom bucket + ink state, and caps dimensions at 4096px.
 */
export class StrokeLayerCache {
  private canvas: HTMLCanvasElement;
  private cacheKey = '';
  private inkKey = '';
  private pathIds = new WeakMap<DecodedPagePaths, number>();
  private nextPathId = 1;

  constructor() {
    this.canvas = document.createElement('canvas');
  }

  private getPathId(paths: DecodedPagePaths): number {
    let id = this.pathIds.get(paths);
    if (id === undefined) {
      id = this.nextPathId++;
      this.pathIds.set(paths, id);
    }
    return id;
  }

  ensure(
    paths: DecodedPagePaths,
    scalePxPerMm: number,
    inkColor: string,
    penColors: string[] | null,
    dimmed: boolean,
    keepScale: boolean,
  ): HTMLCanvasElement {
    const inkKey = `${this.getPathId(paths)}|${penColors?.join() ?? inkColor}|${dimmed}`;
    // Drawing the page again in the middle of a zoom would drop frames; it can wait for the end
    if (keepScale && this.inkKey === inkKey) return this.canvas;

    const bucket = rasterBucket(scalePxPerMm);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let cacheScale = bucket * dpr;

    const rawW = Math.max(1, Math.ceil(paths.widthMm * cacheScale));
    const rawH = Math.max(1, Math.ceil(paths.heightMm * cacheScale));
    if (Math.max(rawW, rawH) > MAX_CANVAS_DIM) {
      cacheScale *= MAX_CANVAS_DIM / Math.max(rawW, rawH);
    }

    const cw = Math.max(1, Math.min(MAX_CANVAS_DIM, Math.ceil(paths.widthMm * cacheScale)));
    const ch = Math.max(1, Math.min(MAX_CANVAS_DIM, Math.ceil(paths.heightMm * cacheScale)));
    const key = `${inkKey}|${dpr}|${bucket}|${cw}x${ch}`;

    if (this.cacheKey === key) return this.canvas;
    this.cacheKey = key;
    this.inkKey = inkKey;

    this.canvas.width = cw;
    this.canvas.height = ch;

    const ctx = this.canvas.getContext('2d');
    if (!ctx) return this.canvas;

    ctx.clearRect(0, 0, cw, ch);
    ctx.save();
    ctx.scale(cacheScale, cacheScale);
    paintPageInk(ctx, paths, scalePxPerMm, inkColor, penColors, dimmed);
    ctx.restore();
    return this.canvas;
  }

  destroy(): void {
    this.cacheKey = '';
    this.inkKey = '';
    this.canvas.width = 0;
    this.canvas.height = 0;
  }
}
