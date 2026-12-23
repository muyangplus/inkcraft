import type { LayoutDetail, WorkZero } from '../api/types';

export type StartIssueId = 'out-of-bounds' | 'missing-glyphs' | 'no-zero';

export interface StartIssue {
  id: StartIssueId;
  /** Writing cannot start like this. Otherwise the user may go on anyway. */
  blocking: boolean;
  text: string;
  /** Where to look: the first page with the problem. */
  pageIndex?: number;
}

export function isOutsideWorkspace(
  bbox: readonly number[],
  workspace: { x: number; y: number },
): boolean {
  return (
    bbox[2] > bbox[0] &&
    (bbox[0] < 0 || bbox[1] < 0 || bbox[2] > workspace.x || bbox[3] > workspace.y)
  );
}

function pageList(indices: number[]): string {
  const shown = indices.slice(0, 5).map((i) => i + 1).join('、');
  return indices.length > 5 ? `${shown} 等 ${indices.length} ` : `${shown} `;
}

/** What to settle before ink meets paper, for exactly the pages about to be written. */
export function findStartIssues(input: {
  layout: LayoutDetail;
  pageIndices: number[];
  workspace: { x: number; y: number };
  workZero: WorkZero;
  autoZero: boolean;
}): StartIssue[] {
  const { layout, pageIndices, workspace, workZero, autoZero } = input;
  const pages = pageIndices.flatMap((i) => layout.pages[i] ?? []);
  const issues: StartIssue[] = [];

  const outside = pages.filter((p) => isOutsideWorkspace(p.bbox, workspace)).map((p) => p.page_index);
  if (outside.length > 0) {
    issues.push({
      id: 'out-of-bounds',
      blocking: true,
      text: `第 ${pageList(outside)}页的内容超出写字机幅面 ${workspace.x}×${workspace.y} mm`,
      pageIndex: outside[0],
    });
  }

  // Other fallback policies write a substitute
  const blanks = pages.flatMap((p) =>
    (p.missing_glyphs ?? []).filter((m) => m.policy === 'blank' || m.policy === 'skip'),
  );
  if (blanks.length > 0) {
    const chars = [...new Set(blanks.map((m) => m.char))];
    const sample = chars.slice(0, 6).join('');
    issues.push({
      id: 'missing-glyphs',
      blocking: false,
      text: `有 ${blanks.length} 处缺字不会写出来：${sample}${chars.length > 6 ? ` 等 ${chars.length} 个字` : ''}`,
      pageIndex: blanks[0].page_index,
    });
  }

  if (workZero === 'unknown' && !autoZero) {
    issues.push({
      id: 'no-zero',
      blocking: false,
      text: '还没有设 0 点，写字机会把上电或复位时的笔尖位置当作 0 点',
    });
  }
  return issues;
}
