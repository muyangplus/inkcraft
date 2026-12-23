import React, { useMemo } from 'react';
import { AlertTriangle, ArrowRight } from 'lucide-react';
import type { MissingGlyphBox } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { DocumentSourceCard } from '../layout/DocumentSourceCard';
import { LayoutModeCard } from '../layout/LayoutModeCard';
import { OverlayRegistrationSection } from '../layout/OverlayRegistrationSection';

export const StepDocumentPanel: React.FC = () => {
  const mode = useDocumentLayoutStore((s) => s.config.mode);
  const layout = useDocumentLayoutStore((s) => s.layout);
  const focusMissingGlyph = useDocumentLayoutStore((s) => s.focusMissingGlyph);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const openModal = useViewportStore((s) => s.openModal);
  const openSupplement = useViewportStore((s) => s.openSupplement);

  const missingSummary = useMemo(() => {
    const all: MissingGlyphBox[] = [];
    for (const p of layout?.pages ?? []) {
      if (p.missing_glyphs?.length) {
        all.push(...p.missing_glyphs);
      }
    }
    const pages = new Set(all.map((m) => m.page_index));
    return { all, count: all.length, pageCount: pages.size };
  }, [layout]);

  return (
    <div className="panel-scroll">
      <DocumentSourceCard />
      <LayoutModeCard />

      {mode === 'overlay' && <OverlayRegistrationSection />}

      {missingSummary.count > 0 && (
        <div className="section-card">
          <div className="section-head">
            <span className="section-head-title" style={{ color: 'var(--fallback-text)' }}>
              <AlertTriangle size={13} />
              {missingSummary.pageCount} 页里有 {missingSummary.count} 处缺字
            </span>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => void focusMissingGlyph(missingSummary.all[0])}
            >
              查看第一处
            </button>
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.45 }}>
            当前笔迹没有收录这些字，画布上用红色虚线框标出，书写时会留空。可以补进字库，也可以换一种笔迹。
          </div>
          <div className="row-gap" style={{ gap: 5, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-xs btn-soft" onClick={() => openModal('font-autofill')}>
              自动补字
            </button>
            <button type="button" className="btn btn-xs" onClick={() => openSupplement()}>
              补写
            </button>
            <button type="button" className="btn btn-xs" onClick={() => setLeftTab('writer')}>
              换笔迹
            </button>
          </div>
        </div>
      )}

      <div className="step-next-bar">
        <button
          type="button"
          className="btn step-next"
          onClick={() => setLeftTab('paper')}
        >
          <span>下一步：纸张与排版</span>
          <ArrowRight size={13} />
        </button>
      </div>
    </div>
  );
};
