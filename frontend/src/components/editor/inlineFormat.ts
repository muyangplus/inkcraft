import type { DocInline } from '../../api/types';

// The editable text's emphasis markup. Mirrors backend/inkcraft/docparse/inline_format.py:
// **bold**, *italic*, <u>underline</u>, <em>着重号</em>, <ruby>行<rt>háng</rt></ruby>, \* and \<.

export type TextInline = Extract<DocInline, { t: 'text' }>;
type StyleName = 'bold' | 'italic' | 'underline' | 'dots';
type Style = Record<StyleName, boolean>;
export type EmphasisKind = Exclude<StyleName, 'italic'>;

const PLAIN: Style = { bold: false, italic: false, underline: false, dots: false };
const MATH_RE = /\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g;

// Private-use characters stand in for formulas and escaped characters while the markup is parsed.
const MATH_BASE = 0xf0000;
const ESCAPED: Record<string, string> = { '*': '\u{ffff0}', '<': '\u{ffff1}' };
const TAGS: Record<string, StyleName> = { u: 'underline', em: 'dots', b: 'bold', strong: 'bold', i: 'italic' };

// A star next to a Latin letter or digit is more likely a multiplication sign than markup.
const stars = (count: number, group: string) =>
  `(?<![A-Za-z0-9*])\\*{${count}}(?=[^\\s*])(?<${group}>.+?)(?<=[^\\s*])\\*{${count}}(?![A-Za-z0-9*])`;
const MARKUP = [
  '<ruby>(?<ruby>[^<]*)<rt>(?<rt>[^<]*)</rt></ruby>',
  '<(?<tag>u|em|b|strong|i)>(?<body>.*?)</\\k<tag>>',
  stars(3, 'both'),
  stars(2, 'bold'),
  stars(1, 'italic'),
].join('|');

export function textInline(text: string, extra: Partial<TextInline> = {}): TextInline {
  return { t: 'text', text, ...PLAIN, pinyin: null, ...extra };
}

const sameStyle = (a: TextInline, b: TextInline) =>
  a.bold === b.bold && a.italic === b.italic && a.underline === b.underline && a.dots === b.dots;

function mergeText(inlines: DocInline[]): DocInline[] {
  const out: DocInline[] = [];
  for (const inl of inlines) {
    if (inl.t === 'text') {
      if (!inl.text) continue;
      const last = out[out.length - 1];
      if (last?.t === 'text' && !last.pinyin && !inl.pinyin && sameStyle(last, inl)) {
        out[out.length - 1] = { ...last, text: last.text + inl.text };
        continue;
      }
    }
    out.push(inl);
  }
  return out;
}

/** Split one line of editable text into formulas and styled text. */
export function parseInlineFormatting(line: string): DocInline[] {
  const math: DocInline[] = [];
  let raw = '';
  let pos = 0;
  const addText = (text: string) => {
    raw += text.replace(/\\([*<])/g, (_, ch: string) => ESCAPED[ch]);
  };
  for (const m of line.matchAll(MATH_RE)) {
    addText(line.slice(pos, m.index));
    const latex = (m[1] ?? m[2] ?? '').trim();
    if (latex) {
      raw += String.fromCodePoint(MATH_BASE + math.length);
      math.push({ t: 'math', latex });
    }
    pos = m.index + m[0].length;
  }
  addText(line.slice(pos));

  const out: DocInline[] = [];
  const emit = (text: string, style: Style, pinyin: string | null = null) => {
    let run = '';
    const flush = () => {
      if (run) out.push(textInline(run, { ...style, pinyin }));
      run = '';
    };
    for (const ch of text) {
      const formula = math[(ch.codePointAt(0) ?? 0) - MATH_BASE];
      if (formula) {
        flush();
        out.push(formula);
      } else if (ch === ESCAPED['*']) run += '*';
      else if (ch === ESCAPED['<']) run += '<';
      else run += ch;
    }
    flush();
  };
  const walk = (text: string, style: Style) => {
    let at = 0;
    for (const m of text.matchAll(new RegExp(MARKUP, 'gsu'))) {
      const g = m.groups ?? {};
      emit(text.slice(at, m.index), style);
      at = m.index + m[0].length;
      if (g.ruby !== undefined) emit(g.ruby, style, g.rt.trim().replace(/\s+/g, ' ') || null);
      else if (g.tag !== undefined) walk(g.body, { ...style, [TAGS[g.tag]]: true });
      else if (g.both !== undefined) walk(g.both, { ...style, bold: true, italic: true });
      else if (g.bold !== undefined) walk(g.bold, { ...style, bold: true });
      else walk(g.italic, { ...style, italic: true });
    }
    emit(text.slice(at), style);
  };
  walk(raw, PLAIN);
  return mergeText(out);
}

function wrap(inl: TextInline, tags: boolean): string {
  let text = tags ? inl.text.replace(/[*<]/g, '\\$&') : inl.text;
  if (inl.pinyin) text = `<ruby>${text}<rt>${inl.pinyin}</rt></ruby>`;
  if (inl.dots) text = `<em>${text}</em>`;
  if (inl.underline) text = `<u>${text}</u>`;
  if (tags) {
    if (inl.italic) text = `<i>${text}</i>`;
    if (inl.bold) text = `<b>${text}</b>`;
  } else if (inl.bold || inl.italic) {
    const mark = '*'.repeat((inl.bold ? 2 : 0) + (inl.italic ? 1 : 0));
    text = `${mark}${text}${mark}`;
  }
  return text;
}

function sameInlines(a: DocInline[], b: DocInline[]): boolean {
  return (
    a.length === b.length &&
    a.every((x, i) => {
      const y = b[i];
      if (x.t === 'text' && y.t === 'text') {
        return x.text === y.text && sameStyle(x, y) && (x.pinyin || null) === (y.pinyin || null);
      }
      return x.t === y.t && (x.t !== 'math' || y.t !== 'math' || x.latex === y.latex);
    })
  );
}

/** Inverse of `parseInlineFormatting`: plain stars where they read back the same, otherwise tags. */
export function formatInlines(inlines: DocInline[]): string {
  const wanted = mergeText(
    inlines.map((i) => (i.t === 'text' && !i.text.trim() ? { ...i, bold: false, italic: false } : i)),
  );
  const write = (tags: boolean) =>
    wanted
      .map((i) => (i.t === 'math' ? `$${i.latex}$` : i.t === 'text' ? wrap(i, tags) : ''))
      .join('');
  const text = write(false);
  return sameInlines(parseInlineFormatting(text), wanted) ? text : write(true);
}

const TAG_OF: Record<EmphasisKind, string> = { bold: 'b', underline: 'u', dots: 'em' };

/** Put emphasis around the selected text, or take it away when it is already there. */
export function toggleEmphasis(
  text: string,
  start: number,
  end: number,
  kind: EmphasisKind,
): { text: string; start: number; end: number } {
  const open = `<${TAG_OF[kind]}>`;
  const close = `</${TAG_OF[kind]}>`;
  const pairs: Array<[string, string]> = kind === 'bold' ? [['**', '**'], [open, close]] : [[open, close]];

  while (start < end && /\s/.test(text[start])) start += 1;
  while (end > start && /\s/.test(text[end - 1])) end -= 1;
  if (start === end) return { text, start, end };
  for (const [a, b] of pairs) {
    const inner = text.slice(start, end);
    if (inner.length > a.length + b.length && inner.startsWith(a) && inner.endsWith(b)) {
      const bare = inner.slice(a.length, inner.length - b.length);
      return { text: text.slice(0, start) + bare + text.slice(end), start, end: start + bare.length };
    }
    if (text.slice(0, start).endsWith(a) && text.startsWith(b, end)) {
      return {
        text: text.slice(0, start - a.length) + inner + text.slice(end + b.length),
        start: start - a.length,
        end: end - a.length,
      };
    }
  }

  // Markup ends with its line, and has to follow the marks of a heading or a caption.
  const wrapped = text.slice(start, end).split('\n').map((line, i) => {
    const lead = (i > 0 || start === 0 || text[start - 1] === '\n') ? /^\s*(?:#{1,3}\s+|>\s*)?/.exec(line)![0] : '';
    const body = line.slice(lead.length).trimEnd();
    if (!body) return line;
    const before = i === 0 && !lead ? (text[start - 1] ?? '') : '';
    const after = end < text.length && !text.slice(start, end).includes('\n') ? text[end] : '';
    const starsWork = kind === 'bold' && !/[A-Za-z0-9*]/.test(before + after) && !body.includes('*');
    return starsWork ? `${lead}**${body}**` : `${lead}${open}${body}${close}`;
  }).join('\n');
  return { text: text.slice(0, start) + wrapped + text.slice(end), start, end: start + wrapped.length };
}
