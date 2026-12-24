import { describe, expect, it } from 'vitest';
import cases from '../../../../tests/golden/inline_format.json';
import type { DocInline } from '../../api/types';
import { formatInlines, parseInlineFormatting, textInline, toggleEmphasis } from './inlineFormat';
import { createBlock, parseTextRunToBlocks, serializeTextRun } from './unifiedDocUtils';

// The backend reads the same cases in tests/unit/test_emphasis.py.
type Spec = { latex: string } | [string, string?, string?];
const CASES = cases as Array<{ text: string; inlines: Spec[] }>;

const toInline = (spec: Spec): DocInline => {
  if (!Array.isArray(spec)) return { t: 'math', latex: spec.latex };
  const flags = Object.fromEntries((spec[1] ?? '').split(' ').filter(Boolean).map((f) => [f, true]));
  return textInline(spec[0], { ...flags, pinyin: spec[2] ?? null });
};

describe('emphasis markup', () => {
  it.each(CASES)('reads $text and writes it back', ({ text, inlines }) => {
    const wanted = inlines.map(toInline);
    expect(parseInlineFormatting(text)).toEqual(wanted);
    expect(parseInlineFormatting(formatInlines(wanted))).toEqual(wanted);
  });

  it('survives an edit of the text around it', () => {
    const block = createBlock({
      block_id: 'a',
      type: 'list_item',
      inlines: [
        textInline('(1) 山', { bold: true }),
        { t: 'break' },
        textInline('水', { underline: true, pinyin: 'shuǐ' }),
      ],
    });
    const [after] = parseTextRunToBlocks(`${serializeTextRun([block])}一日`, [block]);
    expect(after).toMatchObject({ block_id: 'a', type: 'list_item' });
    expect(after.inlines).toEqual([...block.inlines!, textInline('一日')]);
  });
});

describe('the emphasis buttons', () => {
  const press = (text: string, selected: string, kind: Parameters<typeof toggleEmphasis>[3]) => {
    const start = text.indexOf(selected);
    return toggleEmphasis(text, start, start + selected.length, kind);
  };

  it('put marks on, and take them off when pressed again', () => {
    for (const [kind, marked] of [
      ['bold', '山**水**一'],
      ['underline', '山<u>水</u>一'],
      ['dots', '山<em>水</em>一'],
    ] as const) {
      const on = press('山水一', '水', kind);
      expect(on.text).toBe(marked);
      expect(toggleEmphasis(on.text, on.start, on.end, kind).text).toBe('山水一');
      const inside = marked.indexOf('水');
      expect(toggleEmphasis(marked, inside, inside + 1, kind).text).toBe('山水一');
    }
  });

  it('use a tag where stars would not be read as bold', () => {
    const { text } = press('abc', 'b', 'bold');
    expect(text).toBe('a<b>b</b>c');
    expect(parseInlineFormatting(text)[1]).toEqual(textInline('b', { bold: true }));
  });

  it('mark each line on its own and leave the marks of headings alone', () => {
    expect(press('# 山水\n\n一日', '# 山水\n\n一日', 'bold').text).toBe('# **山水**\n\n**一日**');
  });

  it('do nothing without selected text', () => {
    expect(toggleEmphasis('山 水', 1, 2, 'bold').text).toBe('山 水');
  });
});
