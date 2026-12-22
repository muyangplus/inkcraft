import type { ReleaseNotesEntry } from '../api/types';

export type NoteKind = 'feature' | 'change' | 'fix' | 'security' | 'notice' | 'other';

export interface NoteGroup {
  title: string | null;
  kind: NoteKind;
  markdown: string;
  /** Number of list items; shown for changes, not for notices. */
  count: number;
}

const KINDS: Array<[RegExp, NoteKind]> = [
  [/新增|新功能|feature|added/i, 'feature'],
  [/修复|fix/i, 'fix'],
  [/安全|security/i, 'security'],
  [/已知问题|验证范围|安装|升级|注意|known issues/i, 'notice'],
  [/变更|改进|优化|性能|change|improve|performance/i, 'change'],
];

/** Split notes at their headings, so that each kind of change can be marked and counted. */
export function groupNotes(markdown: string): NoteGroup[] {
  const groups: NoteGroup[] = [];
  let title: string | null = null;
  let lines: string[] = [];
  const flush = () => {
    const text = lines.join('\n').trim();
    if (text || title) {
      const heading = title;
      groups.push({
        title,
        kind: (heading && KINDS.find(([pattern]) => pattern.test(heading))?.[1]) || 'other',
        markdown: text,
        count: lines.filter((line) => /^(?:[-*+]|\d+\.)\s/.test(line)).length,
      });
    }
    lines = [];
  };
  for (const line of markdown.split('\n')) {
    const heading = /^#{1,6}\s+(.*)$/.exec(line.trim());
    if (heading) {
      flush();
      title = heading[1];
    } else lines.push(line);
  }
  flush();
  return groups;
}

export const KIND_LABEL: Record<Exclude<NoteKind, 'other' | 'notice'>, string> = {
  feature: '新增',
  change: '变更',
  fix: '修复',
  security: '安全',
};

/** How many changes of each kind the releases hold together. */
export function countKinds(releases: ReleaseNotesEntry[]): Array<{ kind: keyof typeof KIND_LABEL; count: number }> {
  const all = releases.flatMap((r) => groupNotes(r.notes));
  return (Object.keys(KIND_LABEL) as Array<keyof typeof KIND_LABEL>)
    .map((kind) => ({ kind, count: all.filter((g) => g.kind === kind).reduce((n, g) => n + g.count, 0) }))
    .filter(({ count }) => count > 0);
}
