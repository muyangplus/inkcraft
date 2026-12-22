import React from 'react';
import { Sparkles } from 'lucide-react';
import type { ResolvedAreaTypography } from '../../../api/types';
import { NumericInput } from './NumericInput';

const QUICK_LINES_PRESETS = [15, 18, 20, 22, 25, 30];

export interface WritingAreaAutoSectionProps {
  writableW: number;
  writableH: number;
  isVertical: boolean;
  linesPerPage: number | null;
  charsPerLine: number | null;
  autoFontSize: boolean;
  autoFontRatio: number;
  resolved: ResolvedAreaTypography;
  onSetLinesPerPage: (val: number | null) => void;
  onSetCharsPerLine: (val: number | null) => void;
  onToggleAutoFont: (enabled: boolean) => void;
  onChangeAutoFontRatio: (ratio: number) => void;
}

export const WritingAreaAutoSection: React.FC<WritingAreaAutoSectionProps> = ({
  writableW,
  writableH,
  isVertical,
  linesPerPage,
  charsPerLine,
  autoFontSize,
  autoFontRatio,
  resolved,
  onSetLinesPerPage,
  onSetCharsPerLine,
  onToggleAutoFont,
  onChangeAutoFontRatio,
}) => {
  const line = isVertical ? '列' : '行';
  const pitchLabel = isVertical ? '列距' : '行高';
  const hasAutoAreaMode = linesPerPage !== null || charsPerLine !== null;

  return (
    <div
      style={{
        padding: '8px',
        borderRadius: 9,
        background: 'var(--bg-subtle)',
        border: '1px solid var(--border-subtle)',
        display: 'flex',
        flexDirection: 'column',
        gap: 7,
      }}
    >
      <div className="row-between" style={{ fontSize: 12, fontWeight: 600 }}>
        <span className="row-gap" style={{ gap: 5 }}>
          <Sparkles size={12} style={{ color: 'var(--accent-primary)' }} />
          按书写区自动计算 ({writableW.toFixed(0)} × {writableH.toFixed(0)} mm)
        </span>
        {!hasAutoAreaMode && (
          <button
            type="button"
            className="btn btn-xs btn-soft"
            onClick={() => onSetLinesPerPage(resolved.estimated_lines)}
            title={`按当前书写区可排估算${line}数锁定自动${line}距`}
          >
            锁定 {resolved.estimated_lines} {line}
          </button>
        )}
      </div>

      <div className="grid-2">
        <div className="mini-field">
          <span>每页{line}数（自动{pitchLabel}）</span>
          <div className="row-gap" style={{ gap: 4 }}>
            <NumericInput
              className="mono"
              allowEmpty
              min={1}
              max={120}
              decimals={0}
              placeholder={`约 ${resolved.estimated_lines} ${line}`}
              value={linesPerPage}
              style={{ flex: 1 }}
              onCommit={onSetLinesPerPage}
            />
            {linesPerPage !== null && (
              <button
                type="button"
                className="btn btn-xs"
                onClick={() => onSetLinesPerPage(null)}
                title={`取消按每页${line}数锁定`}
              >
                ×
              </button>
            )}
          </div>
        </div>

        <div className="mini-field">
          <span>每{line}字数（自动字距）</span>
          <div className="row-gap" style={{ gap: 4 }}>
            <NumericInput
              className="mono"
              allowEmpty
              min={1}
              max={200}
              decimals={0}
              placeholder={`约 ${resolved.estimated_chars_per_line} 字`}
              value={charsPerLine}
              style={{ flex: 1 }}
              onCommit={onSetCharsPerLine}
            />
            {charsPerLine !== null && (
              <button
                type="button"
                className="btn btn-xs"
                onClick={() => onSetCharsPerLine(null)}
                title={`取消按每${line}字数锁定`}
              >
                ×
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="filter-pills">
        {QUICK_LINES_PRESETS.map((n) => (
          <button
            key={n}
            type="button"
            className={`filter-pill mono ${linesPerPage === n ? 'active' : ''}`}
            onClick={() => onSetLinesPerPage(linesPerPage === n ? null : n)}
          >
            {n}{line}/页
          </button>
        ))}
      </div>

      {hasAutoAreaMode && (
        <>
          <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            <span>按书写区自动匹配字号</span>
            <label className="switch">
              <input
                type="checkbox"
                checked={autoFontSize}
                onChange={(e) => onToggleAutoFont(e.target.checked)}
              />
              <span className="switch-slider" />
            </label>
          </div>

          {autoFontSize && (
            <div className="ctrl-row" style={{ gap: 2 }}>
              <div className="ctrl-label">
                <span>{isVertical ? '字宽占列距比例' : '字高占行高比例'}</span>
                <span className="ctrl-val mono">{Math.round(autoFontRatio * 100)}%</span>
              </div>
              <input
                type="range"
                min={0.45}
                max={0.92}
                step={0.02}
                value={autoFontRatio}
                onChange={(e) => onChangeAutoFontRatio(Number(e.target.value))}
              />
            </div>
          )}
        </>
      )}

      <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
        实算结果：{pitchLabel}{' '}
        <strong className="mono">{resolved.line_pitch_mm.toFixed(2)} mm</strong> · 字号{' '}
        <strong className="mono">{resolved.font_size_mm.toFixed(1)} mm</strong> · 约{' '}
        <strong className="mono">
          {resolved.estimated_lines} {line} × {resolved.estimated_chars_per_line} 字/{line}
        </strong>
      </div>
    </div>
  );
};
