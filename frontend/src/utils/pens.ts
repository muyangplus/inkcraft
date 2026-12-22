import type { JobPen, LayoutDetail, RecoverableJob } from '../api/types';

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

/** Pens of one page in the order they are used. */
export function pagePenOrder(layout: LayoutDetail | null, pageIndex: number): JobPen[] {
  const pens = layoutPens(layout);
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
