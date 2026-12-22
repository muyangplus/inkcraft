import type { JobHistoryItem } from '../api/types';

export const HISTORY_STATUS_LABEL: Record<JobHistoryItem['status'], string> = {
  active: '进行中',
  completed: '已写完',
  aborted: '未写完',
  failed: '未写完',
  interrupted: '未写完',
};

/** 0-based indices as 1-based ranges: [0, 1, 2, 4] becomes "1–3、5". */
export function formatPageList(indices: number[]): string {
  const ranges: Array<[number, number]> = [];
  for (const idx of indices) {
    const last = ranges[ranges.length - 1];
    if (last && idx === last[1] + 1) last[1] = idx;
    else ranges.push([idx, idx]);
  }
  return ranges.map(([a, b]) => (a === b ? `${a + 1}` : `${a + 1}–${b + 1}`)).join('、');
}

export function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分 ${seconds % 60} 秒`;
  return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

export function formatDay(date: Date, today = new Date()): string {
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(today) - startOf(date)) / 86_400_000);
  if (days === 0) return '今天';
  if (days === 1) return '昨天';
  const year = date.getFullYear() === today.getFullYear() ? '' : `${date.getFullYear()} 年 `;
  return `${year}${date.getMonth() + 1} 月 ${date.getDate()} 日`;
}

export function formatClock(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

/** Where an unfinished job got to, e.g. "写完 1 / 3 页，停在第 2 页第 120 / 400 笔". */
export function describeStop(job: JobHistoryItem): string {
  const total = job.page_indices.length;
  const parts = total > 1 ? [`写完 ${job.pages_done} / ${total} 页`] : [];
  const stop = job.stopped_at;
  if (stop && stop.stroke_index > 0) {
    const strokes = stop.stroke_total === null ? '' : ` / ${stop.stroke_total}`;
    parts.push(`停在第 ${stop.page_index + 1} 页第 ${stop.stroke_index + 1}${strokes} 笔`);
  } else if (job.pages_done === 0) {
    parts.push('没有记录到写了多少');
  }
  return parts.join('，');
}
