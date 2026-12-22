import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { SheetChange } from '../src/api/types.ts';
import {
  duplexOrder,
  duplexSummary,
  paperChangeText,
  recoverySheetText,
  twoSidedSheetsMatch,
} from '../src/utils/duplex.ts';

const back = (over: Partial<SheetChange> = {}): SheetChange => ({
  side: 'back',
  flip: false,
  sheet_page_index: 0,
  on_top: true,
  blank_backs: [],
  ...over,
});

test('fronts come before backs', () => {
  assert.deepEqual(duplexOrder([0, 1, 2, 3, 4]), [0, 2, 4, 1, 3]);
  assert.equal(duplexSummary([0, 2, 4, 1, 3]), '先写正面第 1、3、5 页，翻面后写第 2、4 页');
  assert.equal(
    duplexSummary(duplexOrder(Array.from({ length: 12 }, (_, i) => i))),
    '先写正面第 1、3 … 11 页，翻面后写第 2、4 … 12 页',
  );
});

test('one-sided jobs keep the wording they had', () => {
  const text = paperChangeText(0, 1, null);
  assert.equal(text.title, '第 1 页已书写完成 — 请更换空白新纸');
  assert.deepEqual(text.steps.slice(0, 2), [
    '取出已书写完成的第 1 页纸张；',
    '放好第 2 页空白新纸并对齐压紧边角；',
  ]);
  assert.equal(text.confirm, '我已换好新纸，开始第 2 页');
});

test('turning over names the sheet, the page and the sheet left over', () => {
  const text = paperChangeText(4, 1, back({ flip: true, blank_backs: [4] }));
  const steps = text.steps.join('');
  assert.match(steps, /左右翻面/);
  assert.match(steps, /最上面一张，应是第 1 页那张纸/);
  assert.match(steps, /背面写第 2 页/);
  assert.equal(text.note, '第 5 页的背面没有内容，这张纸不用再放。');
});

test('a sheet from an earlier job is not claimed to be on top', () => {
  assert.match(paperChangeText(2, 1, back({ flip: true, on_top: false })).steps[2], /找出第 1 页那张纸/);
});

test('recovery says which sheet to load', () => {
  assert.equal(recoverySheetText(null), '放好新纸');
  assert.match(recoverySheetText(back({ flip: true })), /翻面.*第 1 页那张纸/);
  assert.equal(recoverySheetText(back({ sheet_page_index: 2 })), '取第 3 页那张纸，空白面朝上放好');
});

test('a pen due with the sheet is confirmed together with it', () => {
  assert.equal(paperChangeText(0, 1, null, { penName: '红色' }).confirm, '已换好纸和「红色」笔，开始第 2 页');
  assert.equal(paperChangeText(2, 1, back({ flip: true }), { penName: '红色' }).confirm, '已翻面放好并换好「红色」笔，开始第 2 页');
  assert.equal(paperChangeText(1, 3, back({ sheet_page_index: 2 }), { penName: '红色' }).confirm, '已放好第 3 页那张纸并换好「红色」笔，开始第 4 页');
});

test('aligned sheets have to lie exactly like the one before', () => {
  assert.equal(paperChangeText(0, 1, null, { aligned: true }).steps[1], '放好第 2 页的纸，位置要和上一张完全一样；');
});

test('a name list is written on both sides only when each sheet holds one record', () => {
  const batch = (counts: number[], template: number[]) => {
    let first = 0;
    const records = counts.map((page_count) => {
      const record = { first_page: page_count ? first : null, page_count };
      first += page_count;
      return record;
    });
    return { records, template_pages: template } as unknown as Parameters<typeof twoSidedSheetsMatch>[0];
  };
  assert.equal(twoSidedSheetsMatch(batch([2, 0, 2], [0, 1, 0, 1]), [0, 1, 2, 3]), true);
  assert.equal(twoSidedSheetsMatch(batch([1, 1], [0, 0]), [0, 1]), false);
  assert.equal(twoSidedSheetsMatch(batch([2], [0, 2]), [0, 1]), false);
  assert.equal(twoSidedSheetsMatch(null, [0, 1]), true);
});
