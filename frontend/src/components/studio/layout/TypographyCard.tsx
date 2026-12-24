import React, { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import {
  effectiveAutoFontRatio,
  isVerticalText,
  resolveDirectedTypography,
  resolvePageRuleForIndex,
} from '../../../api/types';
import { selectTemplatePageIndex, useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { NumericInput } from './NumericInput';
import { WritingAreaAutoSection } from './WritingAreaAutoSection';
import { WritingDirectionField } from './WritingDirectionField';

export const TypographyCard: React.FC = () => {
  const [stretchOpen, setStretchOpen] = useState(false);

  const config = useDocumentLayoutStore((s) => s.config);
  const currentPageIndex = useDocumentLayoutStore(selectTemplatePageIndex);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const clearPageRuleOverrides = useDocumentLayoutStore((s) => s.clearPageRuleOverrides);

  const activeRule = resolvePageRuleForIndex(config.page_rules, currentPageIndex);
  const isCustomStrategy = config.page_rules.strategy !== 'uniform';
  const effMargins = isCustomStrategy && activeRule?.margins_mm ? activeRule.margins_mm : config.page.margins_mm;
  const effRuled = isCustomStrategy && activeRule?.ruled ? activeRule.ruled : config.text.ruled;
  const hasRuleAreaOverride = Boolean(
    isCustomStrategy &&
      (activeRule?.lines_per_page !== null || activeRule?.chars_per_line !== null),
  );
  const effLinesPerPage =
    isCustomStrategy && activeRule?.lines_per_page !== null && activeRule?.lines_per_page !== undefined
      ? activeRule.lines_per_page
      : config.text.lines_per_page;
  const effCharsPerLine =
    isCustomStrategy && activeRule?.chars_per_line !== null && activeRule?.chars_per_line !== undefined
      ? activeRule.chars_per_line
      : config.text.chars_per_line;
  const effAutoFont =
    isCustomStrategy && activeRule?.auto_font_size !== null && activeRule?.auto_font_size !== undefined
      ? activeRule.auto_font_size
      : config.text.auto_font_size;

  const writableW = Math.max(
    10,
    Number((config.page.width_mm - effMargins.left - effMargins.right).toFixed(1)),
  );
  const writableH = Math.max(
    10,
    Number((config.page.height_mm - effMargins.top - effMargins.bottom).toFixed(1)),
  );

  const resolved = resolveDirectedTypography(config.text.writing_direction, {
    areaW: writableW,
    areaH: writableH,
    fontSizeMm: config.text.font_size_mm,
    lineSpacing: config.text.line_spacing,
    lineSpacingMm: config.text.line_spacing_mm,
    charSpacing: config.text.char_spacing,
    charScaleX: config.text.char_scale_x,
    charScaleY: config.text.char_scale_y,
    ruledStyle: effRuled.style,
    ruledPitchMm: effRuled.pitch_mm,
    linesPerPage: effLinesPerPage,
    charsPerLine: effCharsPerLine,
    autoFontSize: effAutoFont,
    autoFontRatio: effectiveAutoFontRatio(config),
  });

  const isVertical = isVerticalText(config);
  const line = isVertical ? '列' : '行';
  const effPitch = resolved.line_pitch_mm;
  const hasAutoAreaMode = config.text.lines_per_page !== null || config.text.chars_per_line !== null;
  const lineSpacingLockedByArea = config.text.lines_per_page !== null;
  const fontLockedByArea = hasAutoAreaMode && config.text.auto_font_size;
  const charSpacingLockedByArea = config.text.chars_per_line !== null;
  const hasStretch =
    Math.abs(config.text.char_scale_x - 1) > 1e-3 ||
    Math.abs(config.text.char_scale_y - 1) > 1e-3;

  const setLinesPerPage = (val: number | null) => {
    const clean = val === null ? null : Math.max(1, Math.min(120, Math.round(val)));
    updateConfig(
      (p) => {
        const wasNone = p.text.lines_per_page === null && p.text.chars_per_line === null;
        return {
          ...p,
          preset_id: null,
          text: {
            ...p.text,
            lines_per_page: clean,
            auto_font_size: clean !== null && wasNone ? true : p.text.auto_font_size,
          },
        };
      },
      true,
    );
  };

  const setCharsPerLine = (val: number | null) => {
    const clean = val === null ? null : Math.max(1, Math.min(200, Math.round(val)));
    updateConfig(
      (p) => {
        const wasNone = p.text.lines_per_page === null && p.text.chars_per_line === null;
        return {
          ...p,
          preset_id: null,
          text: {
            ...p.text,
            chars_per_line: clean,
            auto_font_size: clean !== null && wasNone ? true : p.text.auto_font_size,
          },
        };
      },
      true,
    );
  };

  const releaseAllAutoToManual = () => {
    updateConfig(
      (p) => ({
        ...p,
        preset_id: null,
        text: {
          ...p.text,
          font_size_mm: Number(resolved.font_size_mm.toFixed(1)),
          line_spacing_mm: Number(resolved.line_pitch_mm.toFixed(2)),
          char_spacing: Number(resolved.char_spacing.toFixed(2)),
          lines_per_page: null,
          chars_per_line: null,
          auto_font_size: false,
        },
      }),
      true,
    );
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>字号与{line}距</span>
        {hasAutoAreaMode && (
          <button
            type="button"
            className="btn btn-xs"
            onClick={releaseAllAutoToManual}
            title="保留当前自动算出的字号、行高与字距并切回手动微调"
          >
            转为手动
          </button>
        )}
      </div>

      <WritingDirectionField />

      <WritingAreaAutoSection
        isVertical={isVertical}
        writableW={writableW}
        writableH={writableH}
        linesPerPage={config.text.lines_per_page}
        charsPerLine={config.text.chars_per_line}
        autoFontSize={config.text.auto_font_size}
        autoFontRatio={config.text.auto_font_ratio}
        resolved={resolved}
        onSetLinesPerPage={setLinesPerPage}
        onSetCharsPerLine={setCharsPerLine}
        onToggleAutoFont={(checked) =>
          updateConfig(
            (p) => ({
              ...p,
              preset_id: null,
              text: {
                ...p.text,
                auto_font_size: checked,
                font_size_mm: checked ? p.text.font_size_mm : Number(resolved.font_size_mm.toFixed(1)),
              },
            }),
            true,
          )
        }
        onChangeAutoFontRatio={(ratio) =>
          updateConfig((p) => ({
            ...p,
            preset_id: null,
            text: { ...p.text, auto_font_ratio: ratio },
          }))
        }
      />

      {hasRuleAreaOverride && (
        <div className="sync-hint-banner">
          <span>
            第 {currentPageIndex + 1} 页应用了分页独立行数/字数覆写
            {activeRule?.lines_per_page ? ` (${activeRule.lines_per_page} 行)` : ''}。
          </span>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => clearPageRuleOverrides(currentPageIndex)}
          >
            恢复全局
          </button>
        </div>
      )}

      <div className="ctrl-row">
        <div className="ctrl-label">
          <span>
            基础字号 (mm)
            {fontLockedByArea ? ` · 自动 ${resolved.font_size_mm.toFixed(1)} mm` : ''}
          </span>
          <NumericInput
            className="mono"
            min={1.5}
            max={40}
            decimals={1}
            disabled={fontLockedByArea}
            value={fontLockedByArea ? Number(resolved.font_size_mm.toFixed(1)) : config.text.font_size_mm}
            style={{ width: 64, padding: '2px 6px', fontSize: 12 }}
            onCommit={(val) => {
              if (val === null) return;
              updateConfig((p) => ({ ...p, preset_id: null, text: { ...p.text, font_size_mm: val } }));
            }}
          />
        </div>
        <input
          type="range"
          min={2.0}
          max={20.0}
          step={0.2}
          disabled={fontLockedByArea}
          value={Math.min(20, Math.max(2, fontLockedByArea ? resolved.font_size_mm : config.text.font_size_mm))}
          onChange={(e) =>
            updateConfig((p) => ({
              ...p,
              preset_id: null,
              text: { ...p.text, font_size_mm: Number(e.target.value) },
            }))
          }
        />
      </div>

      <div className="ctrl-row">
        <div className="ctrl-label">
          <span>
            {line}距倍率 (实际{isVertical ? '列距' : '行高'} {effPitch.toFixed(2)} mm
            {lineSpacingLockedByArea ? ` · 由每页 ${config.text.lines_per_page} ${line}锁定` : ' · 含小数/负紧缩'})
          </span>
          <NumericInput
            className="mono"
            min={-2.0}
            max={8.0}
            decimals={2}
            disabled={lineSpacingLockedByArea || config.text.line_spacing_mm !== null}
            value={config.text.line_spacing}
            style={{ width: 68, padding: '2px 6px', fontSize: 12 }}
            onCommit={(val) => {
              if (val === null) return;
              updateConfig((p) => ({ ...p, preset_id: null, text: { ...p.text, line_spacing: val } }));
            }}
          />
        </div>
        <input
          type="range"
          min={-0.5}
          max={4.0}
          step={0.05}
          disabled={lineSpacingLockedByArea || config.text.line_spacing_mm !== null}
          value={Math.min(4.0, Math.max(-0.5, config.text.line_spacing))}
          onChange={(e) =>
            updateConfig((p) => ({
              ...p,
              preset_id: null,
              text: { ...p.text, line_spacing: Number(e.target.value) },
            }))
          }
        />
      </div>

      <div className="ctrl-row">
        <div className="ctrl-label">
          <span>
            自由{line}间距 (mm
            {lineSpacingLockedByArea ? ` · 按${line}数自动` : ' · 正值定高/负值紧缩'})
          </span>
          <div className="row-gap" style={{ gap: 4 }}>
            <NumericInput
              className="mono"
              allowEmpty
              min={-20}
              max={80}
              decimals={2}
              disabled={lineSpacingLockedByArea}
              placeholder="按倍率"
              value={lineSpacingLockedByArea ? Number(effPitch.toFixed(2)) : config.text.line_spacing_mm}
              style={{ width: 68, padding: '2px 6px', fontSize: 12 }}
              onCommit={(val) =>
                updateConfig((p) => ({ ...p, preset_id: null, text: { ...p.text, line_spacing_mm: val } }), true)
              }
            />
            {!lineSpacingLockedByArea && config.text.line_spacing_mm !== null && (
              <button
                type="button"
                className="btn btn-xs"
                onClick={() =>
                  updateConfig((p) => ({ ...p, preset_id: null, text: { ...p.text, line_spacing_mm: null } }), true)
                }
                title={`恢复使用${line}距倍率`}
              >
                ×
              </button>
            )}
          </div>
        </div>
        <input
          type="range"
          min={-8.0}
          max={28.0}
          step={0.25}
          disabled={lineSpacingLockedByArea}
          value={Math.min(28.0, Math.max(-8.0, lineSpacingLockedByArea ? effPitch : config.text.line_spacing_mm ?? effPitch))}
          onChange={(e) =>
            updateConfig((p) => ({
              ...p,
              preset_id: null,
              text: { ...p.text, line_spacing_mm: Number(e.target.value) },
            }))
          }
        />
      </div>

      <div className="ctrl-row">
        <div className="ctrl-label">
          <span>段落间距 (mm · 含小数/负值紧缩)</span>
          <NumericInput
            className="mono"
            min={-20}
            max={80}
            decimals={2}
            value={config.text.paragraph_spacing_mm}
            style={{ width: 68, padding: '2px 6px', fontSize: 12 }}
            onCommit={(val) => {
              if (val === null) return;
              updateConfig(
                (p) => ({ ...p, preset_id: null, text: { ...p.text, paragraph_spacing_mm: val } }),
                true,
              );
            }}
          />
        </div>
        <input
          type="range"
          min={-8}
          max={30}
          step={0.25}
          value={Math.min(30, Math.max(-8, config.text.paragraph_spacing_mm))}
          onChange={(e) =>
            updateConfig((p) => ({
              ...p,
              preset_id: null,
              text: { ...p.text, paragraph_spacing_mm: Number(e.target.value) },
            }))
          }
        />
      </div>

      <div className="ctrl-row">
        <div className="ctrl-label">
          <span>
            字距微调 ({(charSpacingLockedByArea ? resolved.char_spacing : config.text.char_spacing).toFixed(2)}
            {charSpacingLockedByArea ? ` · 按每${line} ${config.text.chars_per_line} 字自动` : ''})
          </span>
          <span className="ctrl-val mono">
            {(charSpacingLockedByArea ? resolved.char_spacing : config.text.char_spacing).toFixed(2)}
          </span>
        </div>
        <input
          type="range"
          min={-0.15}
          max={0.5}
          step={0.02}
          disabled={charSpacingLockedByArea}
          value={Math.min(0.5, Math.max(-0.15, charSpacingLockedByArea ? resolved.char_spacing : config.text.char_spacing))}
          onChange={(e) =>
            updateConfig((p) => ({
              ...p,
              preset_id: null,
              text: { ...p.text, char_spacing: Number(e.target.value) },
            }))
          }
        />
      </div>

      {effRuled.style !== 'none' && (
        <div className="sync-hint-banner">
          <span>
            当前处于{effRuled.style === 'grid' ? '方格' : isVertical ? '界栏' : '横线'}贴线 ({resolved.ruled_pitch_mm.toFixed(2)} mm)：{line}距低于{' '}
            {resolved.ruled_pitch_mm.toFixed(2)} mm 会自动吸线。
          </span>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => {
              updateConfig(
                (p) => ({
                  ...p,
                  preset_id: null,
                  text: { ...p.text, ruled: { ...p.text.ruled, style: 'none' } },
                }),
                true,
              );
              if (isCustomStrategy) clearPageRuleOverrides(currentPageIndex);
            }}
          >
            切为自由{line}距
          </button>
        </div>
      )}

      <div className="grid-2">
        <div className="mini-field">
          <span>段落对齐</span>
          <select
            value={config.text.align}
            onChange={(e) =>
              updateConfig(
                (p) => ({
                  ...p,
                  preset_id: null,
                  text: { ...p.text, align: e.target.value as 'left' | 'justify' | 'center' | 'right' },
                }),
                true,
              )
            }
          >
            <option value="justify">两端对齐</option>
            <option value="left">{isVertical ? '顶端对齐' : '左对齐'}</option>
            <option value="center">居中对齐</option>
            <option value="right">{isVertical ? '底端对齐' : '右对齐'}</option>
          </select>
        </div>
        <div className="mini-field">
          <span>首行缩进 (字)</span>
          <NumericInput
            className="mono"
            min={0}
            max={8}
            decimals={1}
            value={config.text.first_line_indent_chars}
            onCommit={(val) => {
              if (val === null) return;
              updateConfig((p) => ({
                ...p,
                preset_id: null,
                text: { ...p.text, first_line_indent_chars: val },
              }));
            }}
          />
        </div>
      </div>

      <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)', padding: '2px 0' }}>
        <span
          style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
          title="开启后，若表头（表名）后面的表格在当前页放不下需要换页，则自动将表头一并放到下一页"
        >
          表名与表格同页
        </span>
        <label className="switch" title="默认开启：表头后紧跟表格且跨页时，自动把表头一并换到下一页">
          <input
            type="checkbox"
            checked={config.table.keep_caption_with_table}
            onChange={(e) =>
              updateConfig(
                (p) => ({ ...p, preset_id: null, table: { ...p.table, keep_caption_with_table: e.target.checked } }),
                true,
              )
            }
          />
          <span className="switch-slider" />
        </label>
      </div>

      <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)', padding: '2px 0' }}>
        <span
          style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
          title="开启后，插图/图表与其图名（无论图名在上方还是下方）自动保持在同一页"
        >
          图名与插图同页
        </span>
        <label className="switch" title="默认开启：图名与插图跨页时，自动换页使图与图名位于同一页">
          <input
            type="checkbox"
            checked={config.chart.keep_caption_with_figure}
            onChange={(e) =>
              updateConfig(
                (p) => ({ ...p, preset_id: null, chart: { ...p.chart, keep_caption_with_figure: e.target.checked } }),
                true,
              )
            }
          />
          <span className="switch-slider" />
        </label>
      </div>

      <button
        type="button"
        className="collapsible-toggle"
        onClick={() => setStretchOpen((v) => !v)}
      >
        <span className="row-gap" style={{ gap: 5 }}>
          <span>高级字形宽高拉伸</span>
          {hasStretch && (
            <strong style={{ color: 'var(--accent-primary)' }}>
              · {Math.round(config.text.char_scale_x * 100)}% × {Math.round(config.text.char_scale_y * 100)}%
            </strong>
          )}
        </span>
        <ChevronRight size={12} className={`chevron ${stretchOpen ? 'is-open' : ''}`} />
      </button>

      {stretchOpen && (
        <div className="grid-2">
          <div className="mini-field">
            <span>单字宽度 ({Math.round(config.text.char_scale_x * 100)}%)</span>
            <input
              type="range"
              min={0.5}
              max={2.0}
              step={0.05}
              value={config.text.char_scale_x}
              onChange={(e) =>
                updateConfig((p) => ({
                  ...p,
                  preset_id: null,
                  text: { ...p.text, char_scale_x: Number(e.target.value) },
                }))
              }
            />
          </div>
          <div className="mini-field">
            <span>单字高度 ({Math.round(config.text.char_scale_y * 100)}%)</span>
            <input
              type="range"
              min={0.5}
              max={2.0}
              step={0.05}
              value={config.text.char_scale_y}
              onChange={(e) =>
                updateConfig((p) => ({
                  ...p,
                  preset_id: null,
                  text: { ...p.text, char_scale_y: Number(e.target.value) },
                }))
              }
            />
          </div>
        </div>
      )}
    </div>
  );
};
