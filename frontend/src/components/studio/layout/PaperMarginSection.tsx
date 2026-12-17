import React from 'react';
import type { LayoutConfig } from '../../../api/types';
import { NumericInput } from './NumericInput';

export interface PaperMarginSectionProps {
  page: LayoutConfig['page'];
  appMode: string;
  writableW: number;
  writableH: number;
  onPaperSize: (size: 'A4' | 'B5' | 'A5' | 'Letter' | 'custom') => void;
  onOrientation: (orientation: 'portrait' | 'landscape') => void;
  onCommitPageDim: (dim: 'width_mm' | 'height_mm', val: number | null) => void;
  onCommitMargin: (side: 'top' | 'bottom' | 'left' | 'right', val: number | null) => void;
  onCommitAreaWidth: (val: number | null) => void;
  onCommitAreaHeight: (val: number | null) => void;
}

export const PaperMarginSection: React.FC<PaperMarginSectionProps> = ({
  page,
  appMode,
  writableW,
  writableH,
  onPaperSize,
  onOrientation,
  onCommitPageDim,
  onCommitMargin,
  onCommitAreaWidth,
  onCommitAreaHeight,
}) => {
  const marginLabels = { top: '上边距', bottom: '下边距', left: '左边距', right: '右边距' } as const;

  return (
    <>
      <div className="grid-2">
        <div className="mini-field">
          <span>纸张规格（同步画布与底稿）</span>
          <select
            value={page.size}
            onChange={(e) =>
              onPaperSize(e.target.value as 'A4' | 'B5' | 'A5' | 'Letter' | 'custom')
            }
          >
            <option value="A4">空白标准 A4 (210×297)</option>
            {appMode === 'demo' && (
              <>
                <option value="B5">B5 (176×250)</option>
                <option value="A5">A5 (148×210)</option>
                <option value="Letter">Letter (216×279)</option>
              </>
            )}
            <option value="custom">自定义纸张尺寸</option>
          </select>
        </div>
        <div className="mini-field">
          <span>纸张方向</span>
          <select
            value={page.orientation}
            onChange={(e) => onOrientation(e.target.value as 'portrait' | 'landscape')}
          >
            <option value="portrait">纵向 Portrait</option>
            <option value="landscape">横向 Landscape</option>
          </select>
        </div>
      </div>

      <div className="grid-2">
        <div className="mini-field">
          <span>纸张宽 (mm)</span>
          <NumericInput
            className="mono"
            min={20}
            max={1000}
            decimals={1}
            value={page.width_mm}
            onCommit={(val) => onCommitPageDim('width_mm', val)}
          />
        </div>
        <div className="mini-field">
          <span>纸张高 (mm)</span>
          <NumericInput
            className="mono"
            min={20}
            max={1000}
            decimals={1}
            value={page.height_mm}
            onCommit={(val) => onCommitPageDim('height_mm', val)}
          />
        </div>
      </div>

      <div className="grid-4">
        {(['top', 'bottom', 'left', 'right'] as const).map((side) => (
          <div key={side} className="mini-field">
            <span>{marginLabels[side]}</span>
            <NumericInput
              className="mono"
              min={0}
              max={300}
              decimals={1}
              value={page.margins_mm[side]}
              onCommit={(val) => onCommitMargin(side, val)}
            />
          </div>
        ))}
      </div>

      <div className="grid-2">
        <div className="mini-field">
          <span>书写区宽 (mm)</span>
          <NumericInput
            className="mono"
            min={10}
            max={1000}
            decimals={1}
            value={writableW}
            onCommit={onCommitAreaWidth}
          />
        </div>
        <div className="mini-field">
          <span>书写区高 (mm)</span>
          <NumericInput
            className="mono"
            min={10}
            max={1000}
            decimals={1}
            value={writableH}
            onCommit={onCommitAreaHeight}
          />
        </div>
      </div>
    </>
  );
};
