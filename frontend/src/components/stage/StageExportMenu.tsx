import React, { useState } from 'react';
import { Download } from 'lucide-react';
import { restClient } from '../../api/restClient';
import { remakeCleanedLayout } from '../../stores/cleanedLayout';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { downloadBlob } from '../../utils/download';
import { StageMenu } from './StageMenu';

export const StageExportMenu: React.FC = () => {
  const layout = useDocumentLayoutStore((s) => s.layout);
  const [exporting, setExporting] = useState(false);

  return (
    <StageMenu
      label="导出"
      title="把排版结果导出为 PDF、SVG 或 G-code"
      align="end"
      disabled={!layout}
      trigger={
        <>
          <Download size={15} />
          <span className="tool-label">{exporting ? '导出中…' : '导出'}</span>
        </>
      }
    >
      {(close) => <ExportOptions exporting={exporting} setExporting={setExporting} close={close} />}
    </StageMenu>
  );
};

interface ExportOptionsProps {
  exporting: boolean;
  setExporting: (exporting: boolean) => void;
  close: () => void;
}

/** Mounted each time the menu opens, so the underlay option starts from what the canvas shows. */
const ExportOptions: React.FC<ExportOptionsProps> = ({ exporting, setExporting, close }) => {
  const layout = useDocumentLayoutStore((s) => s.layout);
  const pageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const inkColor = useViewportStore((s) => s.inkColor);
  const pushToast = useViewportStore((s) => s.pushToast);
  const [withUnderlay, setWithUnderlay] = useState(useViewportStore.getState().showUnderlay);
  if (!layout) return null;

  const run = async (label: string, work: () => Promise<string>) => {
    setExporting(true);
    try {
      pushToast(await work(), 'success');
      close();
    } catch (err) {
      if (remakeCleanedLayout(err, layout.layout_id)) return;
      pushToast(`导出 ${label} 失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setExporting(false);
    }
  };

  /** Without `page`, exports the whole layout. */
  const exportVector = (format: 'pdf' | 'svg', page?: number) =>
    run(format.toUpperCase(), async () => {
      const { blob, filename } = await restClient.exportLayout(layout.layout_id, {
        format,
        page_index: page,
        ink: inkColor,
        underlay: withUnderlay,
      });
      downloadBlob(blob, filename);
      const pages = page === undefined ? layout.pages : [layout.pages[page]];
      // Other fallback policies draw a substitute glyph or a box
      const blanks = pages
        .flatMap((p) => p?.missing_glyphs ?? [])
        .filter((m) => m.policy === 'blank' || m.policy === 'skip').length;
      return `已导出 ${filename}${blanks > 0 ? `；有 ${blanks} 处缺字，导出中为空白` : ''}`;
    });

  const exportGcode = () =>
    run('G-code', async () => {
      const gcode = await restClient.getPageGcode(layout.layout_id, pageIndex);
      downloadBlob(
        new Blob([gcode], { type: 'text/plain;charset=utf-8' }),
        `${layout.layout_id}_page_${pageIndex + 1}.gcode`,
      );
      return `已导出第 ${pageIndex + 1} 页 G-code`;
    });

  const pageCount = layout.pages.length;
  const items = [
    {
      label: pageCount > 1 ? `PDF · 全部 ${pageCount} 页` : 'PDF',
      onSelect: () => exportVector('pdf'),
    },
    ...(pageCount > 1
      ? [{ label: 'PDF · 当前页', onSelect: () => exportVector('pdf', pageIndex) }]
      : []),
    { label: 'SVG · 当前页', onSelect: () => exportVector('svg', pageIndex) },
    { label: 'G-code · 当前页', onSelect: exportGcode },
  ];

  return (
    <>
      {items.map((item) => (
        <button
          key={item.label}
          type="button"
          className="menu-row"
          disabled={exporting}
          onClick={() => void item.onSelect()}
        >
          {item.label}
        </button>
      ))}
      <div className="menu-option">
        <label className="layer-row" title="只影响 PDF 和 SVG">
          <input
            type="checkbox"
            checked={withUnderlay}
            disabled={exporting}
            onChange={(e) => setWithUnderlay(e.target.checked)}
          />
          <span>包含底稿</span>
        </label>
      </div>
      {exporting && (
        <div className="menu-status" role="status">
          导出中…
        </div>
      )}
    </>
  );
};
