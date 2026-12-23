import type { BatchInfo, SheetChange } from '../api/types';

// Mirrors backend/inkcraft/grbl/duplex.py, which decides the real order and explains it.

/** Page indices are 0-based: page 1 is a front, page 2 its back. */
export const isBackPage = (pageIndex: number): boolean => pageIndex % 2 === 1;

export function duplexOrder(pageIndices: number[]): number[] {
  const pages = [...pageIndices].sort((a, b) => a - b);
  return [...pages.filter((p) => !isBackPage(p)), ...pages.filter(isBackPage)];
}

/** Same rule as `two_sided_sheets_match` on the server: both sides of a sheet belong to one record. */
export function twoSidedSheetsMatch(batch: BatchInfo | null | undefined, pageIndices: number[]): boolean {
  if (!batch) return true;
  const template = batch.template_pages;
  const startsRecord = (page: number) => batch.records.some((r) => r.first_page === page);
  return pageIndices.every(
    (p) =>
      isBackPage(template[p]) === isBackPage(p) &&
      (!isBackPage(p) || (template[p - 1] === template[p] - 1 && !startsRecord(p))),
  );
}

function pageList(pages: number[]): string {
  const numbers = pages.map((p) => p + 1);
  return numbers.length <= 4
    ? numbers.join('、')
    : `${numbers[0]}、${numbers[1]} … ${numbers[numbers.length - 1]}`;
}

export function duplexSummary(order: number[]): string {
  const fronts = order.filter((p) => !isBackPage(p));
  const backs = order.filter(isBackPage);
  return `先写正面第 ${pageList(fronts)} 页，翻面后写第 ${pageList(backs)} 页`;
}

export interface PaperChangeText {
  title: string;
  steps: string[];
  note: string | null;
  confirm: string;
}

const FRAME_STEP = '可先点击下方“试跑外框”确认纸没有放歪，再继续书写。';

export function paperChangeText(
  completedPage: number,
  nextPage: number,
  sheet: SheetChange | null,
  {
    penName,
    aligned = false,
  }: {
    /** Set when the pen has to be changed together with the sheet. */
    penName?: string;
    /** Printed sheets placed by two marks; never the case for duplex jobs. */
    aligned?: boolean;
  } = {},
): PaperChangeText {
  const done = completedPage + 1;
  const next = nextPage + 1;
  const newSheet = penName ? `已换好纸和「${penName}」笔` : '我已换好新纸';
  if (!sheet) {
    return {
      title: `第 ${done} 页已书写完成 — 请更换空白新纸`,
      steps: [
        `取出已书写完成的第 ${done} 页纸张；`,
        `放好第 ${next} ${aligned ? '页的纸，位置要和上一张完全一样；' : '页空白新纸并对齐压紧边角；'}`,
        '可先点击下方“试跑外框”确认新纸未放歪，再继续书写。',
      ],
      note: null,
      confirm: `${newSheet}，开始第 ${next} 页`,
    };
  }
  if (sheet.side === 'front') {
    return {
      title: `第 ${done} 页（正面）已写完 — 请更换空白新纸`,
      steps: [
        `取出第 ${done} 页，字朝上叠放，后写的放在先写的上面；`,
        `放好第 ${next} 页空白新纸并对齐压紧边角；`,
        FRAME_STEP,
      ],
      note: null,
      confirm: `${newSheet}，开始第 ${next} 页`,
    };
  }

  const front = (sheet.sheet_page_index ?? nextPage - 1) + 1;
  const withPen = penName ? `并换好「${penName}」笔` : '';
  if (!sheet.flip) {
    return {
      title: `第 ${done} 页（背面）已写完 — 请放下一张`,
      steps: [
        `取出第 ${done} 页，放到一边；`,
        `${sheet.on_top ? '从整叠最上面取下一张，应是' : '找出'}第 ${front} 页那张纸，空白面朝上放好，压紧边角；`,
        FRAME_STEP,
      ],
      note: null,
      confirm: `已放好第 ${front} 页那张纸${withPen}，开始第 ${next} 页`,
    };
  }
  return {
    title: '正面全部写完 — 请把整叠纸翻面',
    steps: [
      `取出第 ${done} 页，字朝上叠到写好的纸上面；`,
      '把整叠纸左右翻面（像翻书一样），纸的上边仍在原来那一侧；',
      `${sheet.on_top ? '取最上面一张，应是' : '找出'}第 ${front} 页那张纸，空白面朝上放好，压紧边角。它的背面写第 ${next} 页；`,
      FRAME_STEP,
    ],
    note: sheet.blank_backs.length
      ? `第 ${pageList(sheet.blank_backs)} 页的背面没有内容，这${sheet.blank_backs.length > 1 ? '几' : ''}张纸不用再放。`
      : null,
    confirm: `已翻面放好${withPen}，开始第 ${next} 页`,
  };
}

/** The step of the recovery card that says which sheet to load before a page not yet begun. */
export function recoverySheetText(sheet: SheetChange | null): string {
  if (!sheet || sheet.side === 'front') return '放好新纸';
  const front = (sheet.sheet_page_index ?? 0) + 1;
  return sheet.flip
    ? `正面已全部写完：把整叠纸左右翻面，取第 ${front} 页那张纸，空白面朝上放好`
    : `取第 ${front} 页那张纸，空白面朝上放好`;
}
