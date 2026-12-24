/** Turning pointer movements into pen strokes. */

export type InkPoint = readonly [number, number];
export type InkStroke = readonly InkPoint[];

/** Length of the short line that stands for a dot */
const DOT = 8;
const SMOOTHING_PASSES = 2;
/** Spacing of the points while smoothing; keeps corners sharp however fast the pen moved */
const STEP = 6;

function distanceToSegment(p: InkPoint, a: InkPoint, b: InkPoint): number {
  const vx = b[0] - a[0];
  const vy = b[1] - a[1];
  const len = vx * vx + vy * vy;
  const t = len === 0 ? 0 : Math.min(1, Math.max(0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / len));
  return Math.hypot(p[0] - a[0] - vx * t, p[1] - a[1] - vy * t);
}

/** Adds points so that no two are further apart than `STEP`. */
function fillGaps(line: InkStroke): InkPoint[] {
  const out: InkPoint[] = [line[0]];
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1], line[i]];
    const parts = Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / STEP);
    for (let k = 1; k <= parts; k++) out.push([a[0] + ((b[0] - a[0]) * k) / parts, a[1] + ((b[1] - a[1]) * k) / parts]);
  }
  return out;
}

/** Ramer-Douglas-Peucker without recursion: a signature can have thousands of points in one stroke. */
function thinOut(line: InkStroke, tolerance: number): InkPoint[] {
  const keep = new Set([0, line.length - 1]);
  const stack: Array<[number, number]> = [[0, line.length - 1]];
  while (stack.length > 0) {
    const [from, to] = stack.pop()!;
    let far = -1;
    let farDist = tolerance;
    for (let i = from + 1; i < to; i++) {
      const dist = distanceToSegment(line[i], line[from], line[to]);
      if (dist > farDist) {
        far = i;
        farDist = dist;
      }
    }
    if (far > 0) {
      keep.add(far);
      stack.push([from, far], [far, to]);
    }
  }
  return line.filter((_, i) => keep.has(i));
}

/**
 * A finished stroke in whole units inside `width` × `height`: the tremor of the hand and of the
 * digitizer is smoothed, start and end stay where they are. A tap becomes a dot.
 */
export function finishStroke(raw: InkStroke, width: number, height: number): InkStroke {
  const clamped = raw.map(([x, y]): InkPoint => [
    Math.min(width, Math.max(0, x)),
    Math.min(height, Math.max(0, y)),
  ]);
  let line = clamped.filter((p, i) => i === 0 || p[0] !== clamped[i - 1][0] || p[1] !== clamped[i - 1][1]);
  const [x0, y0] = line[0];
  if (line.every(([x, y]) => Math.hypot(x - x0, y - y0) < DOT)) {
    const x = Math.round(Math.min(x0, width - DOT));
    return [
      [x, Math.round(y0)],
      [x + DOT, Math.round(y0)],
    ];
  }
  line = fillGaps(line);
  for (let pass = 0; pass < SMOOTHING_PASSES; pass++) {
    line = line.map((p, i): InkPoint => {
      if (i === 0 || i === line.length - 1) return p;
      const [a, b] = [line[i - 1], line[i + 1]];
      return [(a[0] + 2 * p[0] + b[0]) / 4, (a[1] + 2 * p[1] + b[1]) / 4];
    });
  }
  return thinOut(line, 1.5).map(([x, y]): InkPoint => [Math.round(x), Math.round(y)]);
}

export const toSvgPath = (stroke: InkStroke): string =>
  stroke.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join('');

export const flatten = (strokes: readonly InkStroke[]): number[][] => strokes.map((s) => s.flat());

export const unflatten = (flat: number[][]): InkStroke[] =>
  flat.map((s) => {
    const pts: InkPoint[] = [];
    for (let i = 0; i + 1 < s.length; i += 2) pts.push([s[i], s[i + 1]]);
    return pts;
  });
