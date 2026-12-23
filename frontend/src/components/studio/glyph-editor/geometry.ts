/** Pure operations on the strokes of one glyph. Points are integers in the 0..1000 glyph box. */

export type Pt = readonly [number, number];
export type Stroke = readonly Pt[];
export type Strokes = readonly Stroke[];
export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export const UPM = 1000;
export const MAX_STROKES = 64;
export const MAX_POINTS_PER_STROKE = 120;
export const MAX_POINTS = 450;

export function fromFlat(flat: number[][]): Strokes {
  return flat.map((s) => {
    const pts: Pt[] = [];
    for (let i = 0; i + 1 < s.length; i += 2) pts.push([s[i], s[i + 1]]);
    return pts;
  });
}

export const toFlat = (strokes: Strokes): number[][] => strokes.map((s) => s.flatMap(([x, y]) => [x, y]));

export const countPoints = (strokes: Strokes): number => strokes.reduce((n, s) => n + s.length, 0);

export const sameStrokes = (a: Strokes, b: Strokes): boolean =>
  a === b || JSON.stringify(a) === JSON.stringify(b);

export function boxOf(strokes: Strokes): Box | null {
  const pts = strokes.flat();
  if (pts.length === 0) return null;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

const inside = ([x, y]: Pt): boolean => x >= 0 && y >= 0 && x <= UPM && y <= UPM;

const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));

/** Applies `fn` to the chosen strokes only. Null if a point would leave the glyph box. */
export function mapStrokes(strokes: Strokes, chosen: ReadonlySet<number>, fn: (p: Pt) => Pt): Strokes | null {
  let ok = true;
  const next = strokes.map((s, i) => {
    if (!chosen.has(i)) return s;
    return s.map((p): Pt => {
      const [x, y] = fn(p);
      const q: Pt = [Math.round(x), Math.round(y)];
      ok &&= inside(q);
      return q;
    });
  });
  return ok ? next : null;
}

/** Moves the chosen strokes as far as the glyph box allows, without changing their shape. */
export function moveStrokes(strokes: Strokes, chosen: ReadonlySet<number>, dx: number, dy: number): Strokes {
  const box = boxOf(strokes.filter((_, i) => chosen.has(i)));
  if (!box) return strokes;
  const mx = Math.round(clamp(dx, -box.x0, UPM - box.x1));
  const my = Math.round(clamp(dy, -box.y0, UPM - box.y1));
  if (mx === 0 && my === 0) return strokes;
  return mapStrokes(strokes, chosen, ([x, y]) => [x + mx, y + my]) ?? strokes;
}

export const scaleAround = (cx: number, cy: number, k: number) => ([x, y]: Pt): Pt => [
  cx + (x - cx) * k,
  cy + (y - cy) * k,
];

export const rotateAround = (cx: number, cy: number, rad: number) => ([x, y]: Pt): Pt => {
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  return [cx + (x - cx) * cos - (y - cy) * sin, cy + (x - cx) * sin + (y - cy) * cos];
};

function replaceStroke(strokes: Strokes, index: number, stroke: Stroke): Strokes {
  return strokes.map((s, i) => (i === index ? stroke : s));
}

/**
 * Moves one point; the others of the stroke within `reach` (measured along the stroke) follow
 * smoothly, less the further away they are. Other strokes are not touched.
 */
export function movePoint(
  strokes: Strokes,
  strokeIndex: number,
  pointIndex: number,
  dx: number,
  dy: number,
  reach: number,
): Strokes {
  const s = strokes[strokeIndex];
  const along: number[] = [0];
  for (let i = 1; i < s.length; i++) along.push(along[i - 1] + Math.hypot(s[i][0] - s[i - 1][0], s[i][1] - s[i - 1][1]));
  const next = s.map((p, i): Pt => {
    const d = Math.abs(along[i] - along[pointIndex]);
    const w = i === pointIndex ? 1 : d < reach ? 0.5 * (1 + Math.cos((Math.PI * d) / reach)) : 0;
    if (w === 0) return p;
    return [clamp(Math.round(p[0] + dx * w), 0, UPM), clamp(Math.round(p[1] + dy * w), 0, UPM)];
  });
  return replaceStroke(strokes, strokeIndex, next);
}

/** Adds a point after `segment` at `at`, or in the middle of that segment. */
export function insertPoint(strokes: Strokes, strokeIndex: number, segment: number, at?: Pt): Strokes {
  const s = strokes[strokeIndex];
  const a = s[segment];
  const b = s[segment + 1];
  const p: Pt = at ?? [Math.round((a[0] + b[0]) / 2), Math.round((a[1] + b[1]) / 2)];
  return replaceStroke(strokes, strokeIndex, [...s.slice(0, segment + 1), p, ...s.slice(segment + 1)]);
}

/** Removes a point; a stroke left with a single point goes as a whole. */
export function deletePoint(strokes: Strokes, strokeIndex: number, pointIndex: number): Strokes {
  const s = strokes[strokeIndex].filter((_, i) => i !== pointIndex);
  return s.length < 2 ? deleteStroke(strokes, strokeIndex) : replaceStroke(strokes, strokeIndex, s);
}

export const deleteStroke = (strokes: Strokes, index: number): Strokes => strokes.filter((_, i) => i !== index);

export const reverseStroke = (strokes: Strokes, index: number): Strokes =>
  replaceStroke(strokes, index, [...strokes[index]].reverse());

/** Writes stroke `from` as number `to` instead. */
export function reorderStroke(strokes: Strokes, from: number, to: number): Strokes {
  const next = [...strokes];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}

function nearestOnSegment(p: Pt, a: Pt, b: Pt): { dist: number; at: Pt } {
  const vx = b[0] - a[0];
  const vy = b[1] - a[1];
  const len = vx * vx + vy * vy;
  const t = len === 0 ? 0 : clamp(((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / len, 0, 1);
  const at: Pt = [a[0] + vx * t, a[1] + vy * t];
  return { dist: Math.hypot(p[0] - at[0], p[1] - at[1]), at };
}

export interface StrokeHit {
  stroke: number;
  segment: number;
  at: Pt;
}

/** The stroke nearest to `p`, no further than `within`. */
export function hitStroke(strokes: Strokes, p: Pt, within: number): StrokeHit | null {
  let best: StrokeHit | null = null;
  let bestDist = within;
  strokes.forEach((s, stroke) => {
    for (let segment = 0; segment + 1 < s.length; segment++) {
      const { dist, at } = nearestOnSegment(p, s[segment], s[segment + 1]);
      if (dist < bestDist) {
        bestDist = dist;
        best = { stroke, segment, at: [Math.round(at[0]), Math.round(at[1])] };
      }
    }
  });
  return best;
}

/** Index of the point nearest to `p`, no further than `within`; -1 if there is none. */
export function hitPoint(stroke: Stroke, p: Pt, within: number): number {
  let best = -1;
  let bestDist = within;
  stroke.forEach((q, i) => {
    const d = Math.hypot(p[0] - q[0], p[1] - q[1]);
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  });
  return best;
}

/** Ramer-Douglas-Peucker: drops the points of a freehand line that it does not need. */
export function simplify(line: Stroke, tolerance: number): Stroke {
  if (line.length < 3) return line;
  const a = line[0];
  const b = line[line.length - 1];
  let far = 0;
  let farDist = 0;
  for (let i = 1; i < line.length - 1; i++) {
    const { dist } = nearestOnSegment(line[i], a, b);
    if (dist > farDist) {
      far = i;
      farDist = dist;
    }
  }
  if (farDist <= tolerance) return [a, b];
  return [...simplify(line.slice(0, far + 1), tolerance), ...simplify(line.slice(far), tolerance).slice(1)];
}

/** Scales and centres `strokes` into `box`, keeping their proportions. */
export function fitInto(strokes: Strokes, box: Box): Strokes {
  const from = boxOf(strokes);
  if (!from) return strokes;
  const w = from.x1 - from.x0;
  const h = from.y1 - from.y0;
  const k = Math.min((box.x1 - box.x0) / Math.max(w, 1), (box.y1 - box.y0) / Math.max(h, 1));
  const cx = (box.x0 + box.x1) / 2;
  const cy = (box.y0 + box.y1) / 2;
  return strokes.map((s) =>
    s.map(([x, y]): Pt => [cx + (x - from.x0 - w / 2) * k, cy + (y - from.y0 - h / 2) * k]),
  );
}

export const toPath = (stroke: Stroke): string => stroke.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join('');
