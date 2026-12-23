import type { DecodedPagePaths } from './f32PathDecoder';

/**
 * Stroke the strokes from `from` up to `to` with the current line style, each in the colour of its pen.
 * Without `penColors` everything is drawn as one path in `inkColor`.
 */
export function paintStrokes(
  ctx: CanvasRenderingContext2D,
  paths: DecodedPagePaths,
  from: number,
  to: number,
  inkColor: string,
  penColors: string[] | null,
): void {
  const { data, strokeOffsets, strokeEnds, strokePens } = paths;
  const penOf = (si: number) => (penColors && strokePens ? strokePens[si] : -1);
  let si = from;
  while (si < to) {
    const pen = penOf(si);
    ctx.strokeStyle = penColors?.[pen] ?? inkColor;
    ctx.beginPath();
    for (; si < to && penOf(si) === pen; si++) {
      const end = strokeEnds[si];
      let vi = strokeOffsets[si];
      ctx.moveTo(data[vi * 3], data[vi * 3 + 1]);
      for (vi += 1; vi <= end; vi++) {
        ctx.lineTo(data[vi * 3], data[vi * 3 + 1]);
      }
    }
    ctx.stroke();
  }
}
