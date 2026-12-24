import type { DocumentVersion, DocumentVersionDiffPart } from '../api/types';

export const VERSION_ACTION_LABEL: Record<DocumentVersion['action'], string> = {
  original: '最初的内容',
  markdown: '修改 Markdown',
  blocks: '编辑文稿',
  object: '修改一处内容',
  image_style: '更改插图样式',
  pinyin: '修改拼音',
  formula: '重新识别公式',
  restore: '恢复旧版本',
  unrecorded: '未记录的修改',
};

export interface DiffRow {
  kind: DocumentVersionDiffPart['kind'] | 'skipped';
  text: string;
}

const CONTEXT = 1;

/** Drops blank lines, and unchanged text except next to a change. */
export function condenseDiff(parts: DocumentVersionDiffPart[]): DiffRow[] {
  const rows: DiffRow[] = [];
  parts.forEach((part, i) => {
    const lines = part.text.split('\n').filter((line) => line.trim());
    if (part.kind !== 'same') {
      rows.push(...lines.map((text) => ({ kind: part.kind, text })));
      return;
    }
    const head = i === 0 ? 0 : CONTEXT;
    const tail = i === parts.length - 1 ? 0 : CONTEXT;
    const hidden = lines.length - head - tail;
    // Naming the gap takes a line as well
    if (hidden < 2) {
      rows.push(...lines.map((text) => ({ kind: 'same' as const, text })));
      return;
    }
    rows.push(...lines.slice(0, head).map((text) => ({ kind: 'same' as const, text })));
    rows.push({ kind: 'skipped', text: `相同的 ${hidden} 段` });
    rows.push(...lines.slice(lines.length - tail).map((text) => ({ kind: 'same' as const, text })));
  });
  return rows;
}
