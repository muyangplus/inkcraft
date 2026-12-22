// Rules of vertical paper, mirroring backend `inkcraft.layout.vertical_text.column_rule_segments`.

export interface RuleArea {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export type RuleSegment = [number, number, number, number];

/** Column rules counted from the right edge, plus the top and bottom edge (`lines`) or cell rows (`grid`). */
export function verticalRuleSegments(
  { x0, y0, x1, y1 }: RuleArea,
  style: 'lines' | 'grid',
  pitchMm: number,
  cellMm: number | null,
): RuleSegment[] {
  const pitch = Math.max(2, pitchMm);
  if (x1 - x0 < pitch - 0.05) return [];
  const cols = Math.floor((x1 - x0 + 0.05) / pitch);
  const left = Math.max(x0, x1 - cols * pitch);
  let rows = [y0, y1];
  if (style === 'grid') {
    const cell = Math.max(2, cellMm ?? pitch);
    const count = Math.floor((y1 - y0 + 0.05) / cell);
    rows = Array.from({ length: count + 1 }, (_, k) => Math.min(y1, y0 + k * cell));
  }
  const bottom = rows[rows.length - 1];
  const segments: RuleSegment[] = [];
  for (let k = 0; k <= cols; k += 1) {
    const x = Math.max(x0, x1 - k * pitch);
    segments.push([x, y0, x, bottom]);
  }
  for (const y of rows) segments.push([x1, y, left, y]);
  return segments;
}
