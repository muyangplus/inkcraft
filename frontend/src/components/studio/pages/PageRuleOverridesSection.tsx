import React from 'react';
import {
  isVerticalText,
  type MarginsMM,
  type PageRuleOverride,
  type ResolvedAreaTypography,
  type RuledConfig,
} from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { NumericInput } from '../layout/NumericInput';

export interface PageRuleOverridesSectionProps {
  rule: PageRuleOverride;
  pageWidthMm: number;
  pageHeightMm: number;
  ruleWritableW: number;
  ruleWritableH: number;
  ruleResolved: ResolvedAreaTypography;
  globalMargins: MarginsMM;
  globalFontSize: number;
  globalLineSpacing: number;
  globalLineSpacingMm: number | null;
  globalLinesPerPage: number | null;
  globalCharsPerLine: number | null;
  globalAutoFontSize: boolean;
  globalParagraphSpacingMm: number;
  globalRuled: RuledConfig;
  onChange: (next: PageRuleOverride, immediate?: boolean) => void;
}

export const PageRuleOverridesSection: React.FC<PageRuleOverridesSectionProps> = ({
  rule,
  pageWidthMm,
  pageHeightMm,
  ruleWritableW,
  ruleWritableH,
  ruleResolved,
  globalMargins,
  globalFontSize,
  globalLineSpacing,
  globalLineSpacingMm,
  globalLinesPerPage,
  globalCharsPerLine,
  globalAutoFontSize,
  globalParagraphSpacingMm,
  globalRuled,
  onChange,
}) => {
  const isVertical = useDocumentLayoutStore((s) => isVerticalText(s.config));
  const line = isVertical ? '列' : '行';
  const sideLabels = { top: '上', bottom: '下', left: '左', right: '右' } as const;

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
        paddingTop: 4,
        borderTop: '1px solid var(--border-subtle)',
      }}
    >
      <div className="row-between">
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>
          独立四向边距 / 书写区 (mm)
        </span>
        <label className="row-gap" style={{ fontSize: 12, cursor: 'pointer', color: 'var(--text-muted)' }}>
          <input
            type="checkbox"
            checked={rule.margins_mm !== null}
            onChange={(e) =>
              onChange(
                { ...rule, margins_mm: e.target.checked ? { ...globalMargins } : null },
                true,
              )
            }
          />
          启用独立边距
        </label>
      </div>

      {rule.margins_mm && (
        <>
          <div className="grid-4">
            {(['top', 'bottom', 'left', 'right'] as const).map((side) => (
              <div key={side} className="mini-field">
                <span>{sideLabels[side]}</span>
                <NumericInput
                  className="mono"
                  min={0}
                  max={150}
                  decimals={1}
                  value={rule.margins_mm![side]}
                  onCommit={(val) => {
                    if (val === null) return;
                    onChange({ ...rule, margins_mm: { ...rule.margins_mm!, [side]: val } }, true);
                  }}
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
                max={pageWidthMm}
                decimals={1}
                value={ruleWritableW}
                onCommit={(val) => {
                  if (val === null) return;
                  onChange(
                    {
                      ...rule,
                      margins_mm: {
                        ...rule.margins_mm!,
                        right: Math.max(0, Number((pageWidthMm - rule.margins_mm!.left - val).toFixed(1))),
                      },
                    },
                    true,
                  );
                }}
              />
            </div>
            <div className="mini-field">
              <span>书写区高 (mm)</span>
              <NumericInput
                className="mono"
                min={10}
                max={pageHeightMm}
                decimals={1}
                value={ruleWritableH}
                onCommit={(val) => {
                  if (val === null) return;
                  onChange(
                    {
                      ...rule,
                      margins_mm: {
                        ...rule.margins_mm!,
                        bottom: Math.max(0, Number((pageHeightMm - rule.margins_mm!.top - val).toFixed(1))),
                      },
                    },
                    true,
                  );
                }}
              />
            </div>
          </div>
        </>
      )}

      <div className="grid-2">
        <div className="mini-field">
          <span>每页{line}数覆写 ({globalLinesPerPage ?? '手动'})</span>
          <NumericInput
            className="mono"
            allowEmpty
            min={1}
            max={120}
            decimals={0}
            placeholder="跟随全局"
            value={rule.lines_per_page}
            onCommit={(val) =>
              onChange(
                {
                  ...rule,
                  lines_per_page: val !== null ? Math.max(1, Math.round(val)) : null,
                  auto_font_size:
                    val !== null && rule.auto_font_size === null && !globalAutoFontSize
                      ? true
                      : rule.auto_font_size,
                },
                true,
              )
            }
          />
        </div>
        <div className="mini-field">
          <span>每{line}字数覆写 ({globalCharsPerLine ?? '自动'})</span>
          <NumericInput
            className="mono"
            allowEmpty
            min={1}
            max={200}
            decimals={0}
            placeholder="跟随全局"
            value={rule.chars_per_line}
            onCommit={(val) =>
              onChange(
                { ...rule, chars_per_line: val !== null ? Math.max(1, Math.round(val)) : null },
                true,
              )
            }
          />
        </div>
      </div>

      {(rule.lines_per_page !== null || rule.chars_per_line !== null) && (
        <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          本规则实算 ({ruleWritableW.toFixed(0)}×{ruleWritableH.toFixed(0)} mm)：{line}{isVertical ? '距' : '高'}{' '}
          <strong className="mono">{ruleResolved.line_pitch_mm.toFixed(2)} mm</strong> · 字号{' '}
          <strong className="mono">{ruleResolved.font_size_mm.toFixed(1)} mm</strong>
        </div>
      )}

      <div className="grid-2">
        <div className="mini-field">
          <span>字号覆写 (默认 {globalFontSize.toFixed(1)})</span>
          <NumericInput
            className="mono"
            allowEmpty
            min={1.5}
            max={40}
            decimals={1}
            placeholder="跟随全局"
            value={rule.font_size_mm}
            onCommit={(val) => onChange({ ...rule, font_size_mm: val }, true)}
          />
        </div>
        <div className="mini-field">
          <span>{line}距倍率覆写 ({globalLineSpacing.toFixed(2)})</span>
          <NumericInput
            className="mono"
            allowEmpty
            min={-2.0}
            max={8.0}
            decimals={2}
            placeholder="跟随全局"
            value={rule.line_spacing}
            onCommit={(val) => onChange({ ...rule, line_spacing: val }, true)}
          />
        </div>
      </div>

      <div className="grid-2">
        <div className="mini-field">
          <span>
            自由{line}间距 mm ({globalLineSpacingMm !== null ? globalLineSpacingMm.toFixed(2) : '自动'})
          </span>
          <NumericInput
            className="mono"
            allowEmpty
            min={-20}
            max={80}
            decimals={2}
            placeholder="跟随全局"
            value={rule.line_spacing_mm}
            onCommit={(val) => onChange({ ...rule, line_spacing_mm: val }, true)}
          />
        </div>
        <div className="mini-field">
          <span>段间距覆写 mm (默认 {globalParagraphSpacingMm.toFixed(2)})</span>
          <NumericInput
            className="mono"
            allowEmpty
            min={-20}
            max={80}
            decimals={2}
            placeholder="跟随全局"
            value={rule.paragraph_spacing_mm}
            onCommit={(val) => onChange({ ...rule, paragraph_spacing_mm: val }, true)}
          />
        </div>
      </div>

      <div className="row-between">
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>
          独立贴线格距
        </span>
        <label className="row-gap" style={{ fontSize: 12, cursor: 'pointer', color: 'var(--text-muted)' }}>
          <input
            type="checkbox"
            checked={rule.ruled !== null}
            onChange={(e) =>
              onChange({ ...rule, ruled: e.target.checked ? { ...globalRuled } : null }, true)
            }
          />
          启用独立格线
        </label>
      </div>

      {rule.ruled && (
        <div className="grid-2">
          <div className="mini-field">
            <span>格线模式</span>
            <select
              value={rule.ruled.style}
              onChange={(e) =>
                onChange(
                  {
                    ...rule,
                    ruled: { ...rule.ruled!, style: e.target.value as 'none' | 'lines' | 'grid' },
                  },
                  true,
                )
              }
            >
              <option value="none">无格线</option>
              <option value="lines">{isVertical ? '竖向界栏' : '横线贴线'}</option>
              <option value="grid">方格对齐</option>
            </select>
          </div>
          <div className="mini-field">
            <span>间距 (mm)</span>
            <NumericInput
              className="mono"
              min={5}
              max={25}
              decimals={1}
              value={rule.ruled.pitch_mm}
              onCommit={(val) => {
                if (val === null) return;
                onChange({ ...rule, ruled: { ...rule.ruled!, pitch_mm: val } }, true);
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
};
