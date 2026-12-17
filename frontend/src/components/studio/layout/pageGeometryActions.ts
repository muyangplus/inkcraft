// Pure page & writing-area geometry transform helpers for PaperGeometryCard.

import type { LayoutConfig } from '../../../api/types';

type PageCfg = LayoutConfig['page'];

export const PAPER_SIZES: Record<'A4' | 'B5' | 'A5' | 'Letter', { w: number; h: number }> = {
  A4: { w: 210, h: 297 },
  B5: { w: 176, h: 250 },
  A5: { w: 148, h: 210 },
  Letter: { w: 215.9, h: 279.4 },
};

export const syncOrientation = (w: number, h: number): 'portrait' | 'landscape' =>
  w > h ? 'landscape' : 'portrait';

export function applyPaperSizePreset(
  page: PageCfg,
  size: 'A4' | 'B5' | 'A5' | 'Letter' | 'custom',
): PageCfg {
  if (size === 'custom') {
    return { ...page, size };
  }
  const dims = PAPER_SIZES[size];
  const landscape = page.orientation === 'landscape';
  return {
    ...page,
    size,
    width_mm: landscape ? dims.h : dims.w,
    height_mm: landscape ? dims.w : dims.h,
    underlay_width_mm: page.underlay_fit === 'custom' ? page.underlay_width_mm : null,
    underlay_height_mm: page.underlay_fit === 'custom' ? page.underlay_height_mm : null,
  };
}

export function applyOrientation(page: PageCfg, orientation: 'portrait' | 'landscape'): PageCfg {
  if (page.orientation === orientation) return page;
  return { ...page, orientation, width_mm: page.height_mm, height_mm: page.width_mm };
}

export function applyWritingAreaWidth(page: PageCfg, nextWidthMm: number): PageCfg {
  const nextW = Math.max(10, Number(nextWidthMm.toFixed(1)));
  const left = page.margins_mm.left;
  const needPageW = Math.min(1000, Number((left + nextW).toFixed(1)));
  if (needPageW > page.width_mm) {
    return {
      ...page,
      size: 'custom',
      width_mm: needPageW,
      orientation: syncOrientation(needPageW, page.height_mm),
      margins_mm: { ...page.margins_mm, right: 0 },
    };
  }
  return {
    ...page,
    margins_mm: {
      ...page.margins_mm,
      right: Math.max(0, Number((page.width_mm - left - nextW).toFixed(1))),
    },
  };
}

export function applyWritingAreaHeight(page: PageCfg, nextHeightMm: number): PageCfg {
  const nextH = Math.max(10, Number(nextHeightMm.toFixed(1)));
  const top = page.margins_mm.top;
  const needPageH = Math.min(1000, Number((top + nextH).toFixed(1)));
  if (needPageH > page.height_mm) {
    return {
      ...page,
      size: 'custom',
      height_mm: needPageH,
      orientation: syncOrientation(page.width_mm, needPageH),
      margins_mm: { ...page.margins_mm, bottom: 0 },
    };
  }
  return {
    ...page,
    margins_mm: {
      ...page.margins_mm,
      bottom: Math.max(0, Number((page.height_mm - top - nextH).toFixed(1))),
    },
  };
}

export function applyWritingAreaOrigin(page: PageCfg, axis: 'x' | 'y', originMm: number): PageCfg {
  const nextStart = Math.max(0, Number(originMm.toFixed(1)));
  if (axis === 'x') {
    const curW = Math.max(10, page.width_mm - page.margins_mm.left - page.margins_mm.right);
    const needW = Math.min(1000, Number((nextStart + curW).toFixed(1)));
    const expand = needW > page.width_mm;
    const finalW = expand ? needW : page.width_mm;
    return {
      ...page,
      size: expand ? 'custom' : page.size,
      width_mm: finalW,
      orientation: expand ? syncOrientation(finalW, page.height_mm) : page.orientation,
      margins_mm: {
        ...page.margins_mm,
        left: nextStart,
        right: expand ? 0 : Math.max(0, Number((finalW - nextStart - curW).toFixed(1))),
      },
    };
  }
  const curH = Math.max(10, page.height_mm - page.margins_mm.top - page.margins_mm.bottom);
  const needH = Math.min(1000, Number((nextStart + curH).toFixed(1)));
  const expand = needH > page.height_mm;
  const finalH = expand ? needH : page.height_mm;
  return {
    ...page,
    size: expand ? 'custom' : page.size,
    height_mm: finalH,
    orientation: expand ? syncOrientation(page.width_mm, finalH) : page.orientation,
    margins_mm: {
      ...page.margins_mm,
      top: nextStart,
      bottom: expand ? 0 : Math.max(0, Number((finalH - nextStart - curH).toFixed(1))),
    },
  };
}

export function fitPaperToWritingArea(page: PageCfg): PageCfg {
  const curW = Math.max(20, Number((page.width_mm - page.margins_mm.left - page.margins_mm.right).toFixed(1)));
  const curH = Math.max(20, Number((page.height_mm - page.margins_mm.top - page.margins_mm.bottom).toFixed(1)));
  return {
    ...page,
    size: 'custom',
    orientation: syncOrientation(curW, curH),
    width_mm: curW,
    height_mm: curH,
    margins_mm: { top: 0, right: 0, bottom: 0, left: 0 },
  };
}

export function centerWritingAreaInPaper(page: PageCfg): PageCfg {
  const curW = Math.max(10, page.width_mm - page.margins_mm.left - page.margins_mm.right);
  const curH = Math.max(10, page.height_mm - page.margins_mm.top - page.margins_mm.bottom);
  const sideX = Math.max(0, Number(((page.width_mm - curW) * 0.5).toFixed(1)));
  const sideY = Math.max(0, Number(((page.height_mm - curH) * 0.5).toFixed(1)));
  return { ...page, margins_mm: { top: sideY, bottom: sideY, left: sideX, right: sideX } };
}

export function matchPageToWorkspace(page: PageCfg, wsX: number, wsY: number): PageCfg {
  const pad = page.margins_mm.left === 0 && page.margins_mm.top === 0 ? 0 : 10;
  return {
    ...page,
    size: 'custom',
    orientation: syncOrientation(wsX, wsY),
    width_mm: wsX,
    height_mm: wsY,
    margins_mm: { top: pad, left: pad, right: pad, bottom: pad },
  };
}
