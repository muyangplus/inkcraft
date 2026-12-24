import type { LayoutDetail, WorkZero } from '../api/types';
import { twoSidedSheetsMatch } from './duplex';

export type StartIssueId =
  | 'duplex-aligned'
  | 'duplex-batch'
  | 'list-left-out'
  | 'out-of-bounds'
  | 'missing-glyphs'
  | 'no-zero';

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
  /** Write both sides of each sheet. */
  duplex: boolean;
  aligned: boolean;
  /** The name list in use, which a changed setting takes off the canvas until it is filled in again. */
  listName?: string;
  /** Outline of the strokes to write when it is not the whole page. */
  selectionBbox?: readonly number[];
}): StartIssue[] {
  const { layout, pageIndices, workspace, workZero, autoZero, duplex, aligned, listName, selectionBbox } = input;
  const pages = pageIndices.flatMap((i) => layout.pages[i] ?? []);
  const issues: StartIssue[] = [];

  // Two marks place the side they were measured on; turned over, they no longer fit.
  if (duplex && aligned) {
    issues.push({
      id: 'duplex-aligned',
      blocking: true,
      text: '双面不能沿用正面的套打对位，请清除对位或取消双面',
    });
  }
  if (duplex && !twoSidedSheetsMatch(layout.batch, pageIndices)) {
    issues.push({
      id: 'duplex-batch',
      blocking: true,
      text: '名单中有的份不是正反两面成对，双面会写混，请取消双面',
    });
  }

  if (listName && !layout.batch) {
    issues.push({
      id: 'list-left-out',
      blocking: false,
      text: `版面有改动，名单「${listName}」没有填入，现在只会写模板`,
    });
  }

  const outside = pages
    .filter((p) => isOutsideWorkspace(selectionBbox ?? p.bbox, workspace))
    .map((p) => p.page_index);
  if (outside.length > 0) {
    issues.push({
      id: 'out-of-bounds',
      blocking: true,
      text: `第 ${pageList(outside)}页的内容超出写字机幅面 ${workspace.x}×${workspace.y} mm`,
      pageIndex: outside[0],
    });
  }

  // Other fallback policies write a substitute. A selection was made by looking at what is there.
  const blanks = (selectionBbox ? [] : pages).flatMap((p) =>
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

  if (workZero === 'unknown' && selectionBbox) {
    issues.push({
      id: 'no-zero',
      blocking: false,
      text: '补写要对准纸上原来的字：请放好原来的纸，把笔尖移到当时的 0 点，再设为 0 点',
    });
  } else if (workZero === 'unknown' && !autoZero) {
    issues.push({
      id: 'no-zero',
      blocking: false,
      text: '还没有设 0 点，写字机会把上电或复位时的笔尖位置当作 0 点',
    });
  }
  return issues;
}
