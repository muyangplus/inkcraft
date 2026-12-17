import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import type { LayoutConfig } from '../../../api/types';
import { NumericInput } from './NumericInput';

export interface UnderlayCalibrationSectionProps {
  page: LayoutConfig['page'];
  onPatchPage: (patch: Partial<LayoutConfig['page']>) => void;
}

export const UnderlayCalibrationSection: React.FC<UnderlayCalibrationSectionProps> = ({
  page,
  onPatchPage,
}) => {
  const [open, setOpen] = useState(false);

  const hasUnderlayAdjust =
    page.underlay_fit !== 'fill' ||
    page.underlay_width_mm !== null ||
    page.underlay_height_mm !== null ||
    page.underlay_offset_x_mm !== 0 ||
    page.underlay_offset_y_mm !== 0;

  return (
    <>
      <button
        type="button"
        className="collapsible-toggle"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="row-gap" style={{ gap: 5 }}>
          <span>底稿物理偏移校准（高级）</span>
          {hasUnderlayAdjust && (
            <strong style={{ color: 'var(--accent-primary)' }}>· 已调整</strong>
          )}
        </span>
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
      </button>

      {open && (
        <div
          style={{
            padding: '8px',
            borderRadius: 8,
            background: 'var(--bg-subtle)',
            border: '1px solid var(--border-subtle)',
            display: 'flex',
            flexDirection: 'column',
            gap: 7,
          }}
        >
          <div className="row-between" style={{ gap: 6 }}>
            <div className="mini-field" style={{ flex: 1 }}>
              <span>底稿适应纸面方式</span>
              <select
                value={page.underlay_fit}
                onChange={(e) => {
                  const fit = e.target.value as 'fill' | 'contain' | 'custom';
                  onPatchPage({
                    underlay_fit: fit,
                    underlay_width_mm: fit === 'custom' ? page.underlay_width_mm ?? page.width_mm : null,
                    underlay_height_mm: fit === 'custom' ? page.underlay_height_mm ?? page.height_mm : null,
                  });
                }}
              >
                <option value="fill">铺满纸面（默认，严格同步）</option>
                <option value="contain">等比居中适应</option>
                <option value="custom">自定义物理宽高</option>
              </select>
            </div>
            {hasUnderlayAdjust && (
              <button
                type="button"
                className="btn btn-xs"
                style={{ alignSelf: 'flex-end' }}
                onClick={() =>
                  onPatchPage({
                    underlay_fit: 'fill',
                    underlay_width_mm: null,
                    underlay_height_mm: null,
                    underlay_offset_x_mm: 0,
                    underlay_offset_y_mm: 0,
                  })
                }
              >
                恢复铺满
              </button>
            )}
          </div>

          <div className={page.underlay_fit === 'custom' ? 'grid-4' : 'grid-2'}>
            {page.underlay_fit === 'custom' && (
              <>
                <div className="mini-field">
                  <span>底稿宽 (mm)</span>
                  <NumericInput
                    className="mono"
                    allowEmpty
                    min={20}
                    max={1000}
                    decimals={1}
                    placeholder={`${Math.round(page.width_mm)}`}
                    value={page.underlay_width_mm}
                    onCommit={(val) => onPatchPage({ underlay_width_mm: val })}
                  />
                </div>
                <div className="mini-field">
                  <span>底稿高 (mm)</span>
                  <NumericInput
                    className="mono"
                    allowEmpty
                    min={20}
                    max={1000}
                    decimals={1}
                    placeholder={`${Math.round(page.height_mm)}`}
                    value={page.underlay_height_mm}
                    onCommit={(val) => onPatchPage({ underlay_height_mm: val })}
                  />
                </div>
              </>
            )}
            <div className="mini-field">
              <span>底稿 X 偏移 (mm)</span>
              <NumericInput
                className="mono"
                min={-200}
                max={200}
                decimals={1}
                value={page.underlay_offset_x_mm}
                onCommit={(val) => onPatchPage({ underlay_offset_x_mm: val ?? 0 })}
              />
            </div>
            <div className="mini-field">
              <span>底稿 Y 偏移 (mm)</span>
              <NumericInput
                className="mono"
                min={-200}
                max={200}
                decimals={1}
                value={page.underlay_offset_y_mm}
                onCommit={(val) => onPatchPage({ underlay_offset_y_mm: val ?? 0 })}
              />
            </div>
          </div>
        </div>
      )}
    </>
  );
};
