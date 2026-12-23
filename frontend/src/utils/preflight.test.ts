import { describe, expect, it } from 'vitest';
import type { LayoutDetail } from '../api/types';
import { findStartIssues } from './preflight';

const page = (page_index: number, over: object = {}) => ({
  page_index,
  bbox: [10, 10, 200, 280],
  missing_glyphs: [],
  ...over,
});
const missing = (char: string, policy: string, page_index = 0) => ({ char, policy, page_index });
const check = (pages: object[], over: object = {}) =>
  findStartIssues({
    layout: { pages } as unknown as LayoutDetail,
    pageIndices: pages.map((_, i) => i),
    workspace: { x: 210, y: 297 },
    workZero: 'set',
    autoZero: false,
    ...over,
  });

describe('findStartIssues', () => {
  it('has nothing to say about a page that is ready', () => {
    expect(check([page(0)])).toEqual([]);
  });

  it('blocks on a later page that does not fit, but only when that page is written', () => {
    const pages = [page(0), page(1, { bbox: [10, 10, 230, 280] })];
    expect(check(pages)).toMatchObject([{ id: 'out-of-bounds', blocking: true, pageIndex: 1 }]);
    expect(check(pages, { pageIndices: [0] })).toEqual([]);
  });

  it('counts only characters that stay blank', () => {
    const glyphs = [missing('鑫', 'blank'), missing('鑫', 'skip'), missing('龘', 'builtin_single_line')];
    const [issue] = check([page(0, { missing_glyphs: glyphs })]);
    expect(issue).toMatchObject({ id: 'missing-glyphs', blocking: false });
    expect(issue.text).toContain('2 处');
    expect(issue.text).not.toContain('龘');
  });

  it('asks for a zero point unless the job sets its own', () => {
    expect(check([page(0)], { workZero: 'unknown' })).toMatchObject([{ id: 'no-zero', blocking: false }]);
    expect(check([page(0)], { workZero: 'unknown', autoZero: true })).toEqual([]);
  });
});
