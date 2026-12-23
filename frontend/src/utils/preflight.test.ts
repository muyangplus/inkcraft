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
    duplex: false,
    aligned: false,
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

  it('looks at the fronts and the backs when both sides are written', () => {
    const pages = [page(0), page(1, { bbox: [10, 10, 230, 280] }), page(2, { bbox: [10, 10, 230, 280] })];
    const [issue] = check(pages, { duplex: true });
    expect(issue).toMatchObject({ id: 'out-of-bounds', blocking: true, pageIndex: 1 });
    expect(issue.text).toContain('第 2、3 页');
  });

  it('does not write both sides with the alignment of the fronts', () => {
    const pages = [page(0), page(1)];
    expect(check(pages, { duplex: true, aligned: true })).toMatchObject([{ id: 'duplex-aligned', blocking: true }]);
    expect(check(pages, { aligned: true })).toEqual([]);
  });

  it('says when a name list in use is not on the canvas, without insisting on it', () => {
    expect(check([page(0)], { listName: '名单.csv' })).toMatchObject([{ id: 'list-left-out', blocking: false }]);
    const batch = { records: [{ first_page: 0, page_count: 1 }], template_pages: [0] };
    expect(check([page(0)], { listName: '名单.csv', layout: { pages: [page(0)], batch } })).toEqual([]);
  });

  it('does not write two records of a name list on one sheet', () => {
    const batch = {
      records: [{ first_page: 0, page_count: 1 }, { first_page: 1, page_count: 1 }],
      template_pages: [0, 0],
    };
    const layout = { pages: [page(0), page(1)], batch };
    expect(check([page(0), page(1)], { layout, duplex: true })).toMatchObject([{ id: 'duplex-batch', blocking: true }]);
    expect(check([page(0), page(1)], { layout })).toEqual([]);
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
