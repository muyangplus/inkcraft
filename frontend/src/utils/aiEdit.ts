/** Where a generated text goes in the manuscript. Pure functions on the Markdown source. */

export interface TextRange {
  start: number;
  end: number;
}

/** What the text was generated for: the source at that moment and the part that was sent. */
export interface AiTarget extends TextRange {
  docId: string | null;
  source: string;
}

/** Longest text before the cursor that is sent for a continuation. */
export const CONTINUE_CONTEXT_CHARS = 4000;

/**
 * The same part of the text after the manuscript was edited in the meantime. Null if the edit
 * touched that part, because then there is no telling what should be replaced.
 */
export function relocate(target: AiTarget, current: string): TextRange | null {
  const { source, start, end } = target;
  if (current === source) return { start, end };
  const shorter = Math.min(source.length, current.length);
  let prefix = 0;
  while (prefix < shorter && source[prefix] === current[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < shorter - prefix &&
    source[source.length - 1 - suffix] === current[current.length - 1 - suffix]
  ) {
    suffix += 1;
  }
  if (end <= prefix) return { start, end };
  if (start >= source.length - suffix) {
    const shift = current.length - source.length;
    return { start: start + shift, end: end + shift };
  }
  return null;
}

/** Replace the range; white space around the old text stays, so paragraphs do not run together. */
export function replaceRange(source: string, range: TextRange, result: string): string {
  const old = source.slice(range.start, range.end);
  const lead = old.trim() ? old.slice(0, old.length - old.trimStart().length) : '';
  const tail = old.trim() ? old.slice(old.trimEnd().length) : '';
  return source.slice(0, range.start) + lead + result.trim() + tail + source.slice(range.end);
}

/** Insert as paragraphs of its own, after the paragraph that contains `at`. */
export function insertParagraphs(source: string, at: number, result: string): string {
  const paragraphStart = source.lastIndexOf('\n\n', at - 1);
  const isAtStart = !source.slice(paragraphStart < 0 ? 0 : paragraphStart, at).trim();
  const paragraphEnd = source.indexOf('\n\n', at);
  const point = isAtStart ? at : paragraphEnd < 0 ? source.length : paragraphEnd;
  const before = source.slice(0, point).trimEnd();
  const after = source.slice(point).trimStart();
  return [before, result.trim(), after].filter(Boolean).join('\n\n') + (after ? '' : '\n');
}

/** Insert exactly at `at`, so a sentence can be carried on. */
export function continueAt(source: string, at: number, result: string): string {
  const joinsLine = at > 0 && source[at - 1] !== '\n';
  const text = (joinsLine ? result : result.trimStart()).trimEnd();
  const after = source.slice(at);
  const gap = text.includes('\n') && after && !after.startsWith('\n') ? '\n\n' : '';
  return source.slice(0, at) + text + gap + after;
}

/** First heading or line, for the name of a new manuscript. */
export function titleOf(text: string): string {
  const line = text.split('\n').find((l) => l.trim()) ?? '';
  return line.replace(/^[#\s]+/, '').replace(/[$*|]/g, '').trim().slice(0, 30) || 'AI 起草的文稿';
}
