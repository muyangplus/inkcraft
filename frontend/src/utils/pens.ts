import type { JobPen, LayoutDetail, MachineProfile, RecoverableJob } from '../api/types';
import type { DecodedPagePaths } from '../canvas/f32PathDecoder';

/** Pens a composed layout was made with; empty when it is written with a single pen. */
export function layoutPens(layout: LayoutDetail | null): JobPen[] {
  // Layouts composed by older versions have no `ink`.
  const ink = layout?.config.ink as LayoutDetail['config']['ink'] | undefined;
  if (!ink?.enabled) return [];
  return ink.pens.map((p, index) => ({
    index,
    pen_id: p.pen_id,
    name: penName(p.name, index),
    color: p.color,
  }));
}

export function penName(name: string, index: number): string {
  return name.trim() || `笔 ${index + 1}`;
}

/** Whether the nib offsets of `profile` move any of `pens` against another. */
export function hasNibOffsets(profile: MachineProfile, pens: Array<{ pen_id: string }>): boolean {
  const at = (id: string) => profile.pen_offsets_mm?.[id] ?? { x: 0, y: 0 };
  return pens.some((p) => at(p.pen_id).x !== at(pens[0].pen_id).x || at(p.pen_id).y !== at(pens[0].pen_id).y);
}

/** Pens of one page, or of the selected part of it, in the order they are used. */
export function pagePenOrder(
  layout: LayoutDetail | null,
  pageIndex: number,
  selected?: DecodedPagePaths | null,
): JobPen[] {
  const pens = layoutPens(layout);
  if (selected) {
    return Array.from(selected.strokePens)
      .filter((pen, i, all) => i === 0 || pen !== all[i - 1])
      .flatMap((pen) => pens[pen] ?? []);
  }
  const runs = layout?.pages[pageIndex]?.pen_runs ?? [];
  return runs.flatMap((r) => pens[r.pen] ?? []);
}

/** The pen that draws `strokeIndex` of the page an interrupted job stopped on. */
export function penAtStroke(job: RecoverableJob, strokeIndex: number): JobPen | null {
  let pen: JobPen | null = null;
  for (const run of job.pen_runs ?? []) {
    if (run.first_stroke <= strokeIndex) pen = run.pen;
  }
  return pen;
}
