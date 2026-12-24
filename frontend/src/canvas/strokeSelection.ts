import type { DecodedPagePaths } from './f32PathDecoder';

export interface RectMm {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

function strokeBox({ data, strokeOffsets, strokeEnds }: DecodedPagePaths, index: number): RectMm {
  const box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
  for (let vi = strokeOffsets[index]; vi <= strokeEnds[index]; vi++) {
    const x = data[vi * 3];
    const y = data[vi * 3 + 1];
    box.x0 = Math.min(box.x0, x);
    box.y0 = Math.min(box.y0, y);
    box.x1 = Math.max(box.x1, x);
    box.y1 = Math.max(box.y1, y);
  }
  return box;
}

/** Strokes with their middle inside `rect`, so a loosely drawn frame does not catch the next line. */
export function strokesInRect(paths: DecodedPagePaths, rect: RectMm): number[] {
  const found: number[] = [];
  for (let i = 0; i < paths.strokeCount; i++) {
    const box = strokeBox(paths, i);
    const x = (box.x0 + box.x1) / 2;
    const y = (box.y0 + box.y1) / 2;
    if (x >= rect.x0 && x <= rect.x1 && y >= rect.y0 && y <= rect.y1) found.push(i);
  }
  return found;
}

/** The same page reduced to some of its strokes, which must be in ascending order. */
export function subsetPaths(paths: DecodedPagePaths, strokes: number[]): DecodedPagePaths {
  const kept = strokes.filter((i) => i < paths.strokeCount);
  const bbox: DecodedPagePaths['bbox'] = [Infinity, Infinity, -Infinity, -Infinity];
  let segCount = 0;
  for (const i of kept) {
    const box = strokeBox(paths, i);
    bbox[0] = Math.min(bbox[0], box.x0);
    bbox[1] = Math.min(bbox[1], box.y0);
    bbox[2] = Math.max(bbox[2], box.x1);
    bbox[3] = Math.max(bbox[3], box.y1);
    segCount += paths.strokeEnds[i] - paths.strokeOffsets[i];
  }
  return {
    ...paths,
    segCount,
    strokeCount: kept.length,
    strokeOffsets: Uint32Array.from(kept, (i) => paths.strokeOffsets[i]),
    strokeEnds: Uint32Array.from(kept, (i) => paths.strokeEnds[i]),
    strokePens: Uint8Array.from(kept, (i) => paths.strokePens[i]),
    bbox: kept.length > 0 ? bbox : [0, 0, 0, 0],
  };
}
