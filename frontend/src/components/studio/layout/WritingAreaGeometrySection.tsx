import React from 'react';
import type { LayoutConfig } from '../../../api/types';
import { NumericInput } from './NumericInput';

export interface WritingAreaGeometrySectionProps {
  page: LayoutConfig['page'];
  writableW: number;
  writableH: number;
  wsX: number;
  wsY: number;
  onCommitWidth: (val: number | null) => void;
  onCommitHeight: (val: number | null) => void;
  onCommitOriginX: (val: number | null) => void;
  onCommitOriginY: (val: number | null) => void;
  onFitPaperToArea: () => void;
  onCenterArea: () => void;
  onMatchWorkspace: () => void;
}

export const WritingAreaGeometrySection: React.FC<WritingAreaGeometrySectionProps> = ({
  page,
  writableW,
  writableH,
  wsX,
  wsY,
  onCommitWidth,
  onCommitHeight,
  onCommitOriginX,
  onCommitOriginY,
  onFitPaperToArea,
  onCenterArea,
  onMatchWorkspace,
}) => {
  const exceedsWorkspace =
    page.margins_mm.left + writableW > wsX + 0.5 ||
    page.margins_mm.top + writableH > wsY + 0.5;

  return (
    <>
      <div className="grid-2">
        <div className="mini-field">
          <span>书写区宽 W (mm)</span>
          <NumericInput
            className="mono"
            min={10}
            max={1000}
            decimals={1}
            value={writableW}
            onCommit={onCommitWidth}
          />
        </div>
        <div className="mini-field">
          <span>书写区高 H (mm)</span>
          <NumericInput
            className="mono"
            min={10}
            max={1000}
            decimals={1}
            value={writableH}
            onCommit={onCommitHeight}
          />
        </div>
      </div>

      <div className="grid-2">
        <div className="mini-field">
          <span>书写起点 X / 左距 (mm)</span>
          <NumericInput
            className="mono"
            min={0}
            max={500}
            decimals={1}
            value={page.margins_mm.left}
            onCommit={onCommitOriginX}
          />
        </div>
        <div className="mini-field">
          <span>书写起点 Y / 上距 (mm)</span>
          <NumericInput
            className="mono"
            min={0}
            max={500}
            decimals={1}
            value={page.margins_mm.top}
            onCommit={onCommitOriginY}
          />
        </div>
      </div>

      <div className="filter-pills">
        <button
          type="button"
          className="filter-pill"
          onClick={onFitPaperToArea}
          title="将整页尺寸直接设为当前书写区大小（四向边距归零），笔尖对准书写区左上角置零即写"
        >
          以书写区为整页 (0边距)
        </button>
        <button
          type="button"
          className="filter-pill"
          onClick={onCenterArea}
          title="保持当前书写区宽高不变，在纸张内上下左右居中"
        >
          纸内居中
        </button>
        <button
          type="button"
          className="filter-pill"
          onClick={onMatchWorkspace}
          title={`按当前机台行程 (${wsX}×${wsY} mm) 匹配书写范围`}
        >
          匹配机台 ({Math.round(wsX)}×{Math.round(wsY)})
        </button>
      </div>

      <div
        style={{
          fontSize: 11,
          color: exceedsWorkspace ? 'var(--accent-warn, #d97706)' : 'var(--text-muted)',
          background: 'var(--bg-subtle)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 7,
          padding: '5px 8px',
          lineHeight: 1.45,
        }}
      >
        书写区 <strong className="mono">{writableW.toFixed(1)} × {writableH.toFixed(1)} mm</strong>
        （起点{' '}
        <span className="mono">
          {page.margins_mm.left.toFixed(1)}, {page.margins_mm.top.toFixed(1)}
        </span>{' '}
        · 纸面{' '}
        <span className="mono">
          {page.width_mm.toFixed(0)}×{page.height_mm.toFixed(0)}
        </span>
        ）
        {exceedsWorkspace && ` · 超出机台行程 ${wsX}×${wsY} mm`}
      </div>
    </>
  );
};
