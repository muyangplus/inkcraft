import type { DocBlock, DocInline } from '../../../api/types';

const SKIPPED: ReadonlyArray<DocBlock['type']> = ['header', 'footer', 'page_number', 'discarded'];

function textOf(inlines: DocInline[] | undefined): string {
  return (inlines ?? []).map((i) => (i.t === 'text' ? i.text : i.t === 'break' ? '\n' : '')).join('');
}

/** Body text of a document, one paragraph per line. Formulas are left out: they do not fit into cells. */
export function documentText(blocks: DocBlock[]): string {
  return blocks
    .filter((b) => !SKIPPED.includes(b.type))
    .flatMap((b) => [textOf(b.inlines), ...(b.table?.cells ?? []).map((c) => textOf(c.inlines))])
    .filter((line) => line.trim())
    .join('\n');
}
