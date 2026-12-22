import React from 'react';
import { Maximize, Minus, Plus } from 'lucide-react';
import { useViewportStore } from '../../stores/useViewportStore';

export const StageZoomBar: React.FC<{ cursorRef: React.Ref<HTMLSpanElement> }> = ({ cursorRef }) => {
  const zoom = useViewportStore((s) => s.zoom);
  const zoomBy = useViewportStore((s) => s.zoomBy);
  const requestFit = useViewportStore((s) => s.requestFit);
  const setZoom100 = useViewportStore((s) => s.setZoom100);

  return (
    <div className="stage-zoom-bar mono">
      <span ref={cursorRef} className="cursor-pos">
        X --.- · Y --.- mm
      </span>
      <button type="button" className="icon-btn" onClick={() => zoomBy(0.85)} title="缩小 (-)" aria-label="缩小">
        <Minus size={15} />
      </button>
      <button type="button" className="zoom-value" onClick={setZoom100} title="恢复 100% 实际尺寸 (1)">
        {Math.round(zoom * 100)}%
      </button>
      <button type="button" className="icon-btn" onClick={() => zoomBy(1.18)} title="放大 (+)" aria-label="放大">
        <Plus size={15} />
      </button>
      <button type="button" className="icon-btn" onClick={requestFit} title="适应窗口 (0)" aria-label="适应窗口">
        <Maximize size={15} />
      </button>
    </div>
  );
};
