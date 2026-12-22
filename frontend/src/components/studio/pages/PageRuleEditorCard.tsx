import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronUp, Trash2, Wand2 } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import {
  resolveDirectedTypography,
  type BackgroundTemplate,
  type HwFontMeta,
  type MarginsMM,
  type PageRuleOverride,
  type RuledConfig,
} from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { PageRuleOverridesSection } from './PageRuleOverridesSection';

export interface RuleEditorCardProps {
  badge: string;
  tone: 'a' | 'b' | 'neutral';
  rule: PageRuleOverride;
  pageWidthMm?: number;
  pageHeightMm?: number;
  globalMargins: MarginsMM;
  globalFontSize: number;
  globalLineSpacing: number;
  globalLineSpacingMm?: number | null;
  globalLinesPerPage?: number | null;
  globalCharsPerLine?: number | null;
  globalAutoFontSize?: boolean;
  globalParagraphSpacingMm?: number;
  globalRuled: RuledConfig;
  backgrounds: BackgroundTemplate[];
  writers: HwFontMeta[];
  selectorKey?: string;
  isUniform?: boolean;
  onChangeSelector?: (nextKey: string) => void;
  onDelete?: () => void;
  onChange: (next: PageRuleOverride, immediate?: boolean) => void;
}

export const PageRuleEditorCard: React.FC<RuleEditorCardProps> = ({
  badge,
  tone,
  rule,
  pageWidthMm = 210,
  pageHeightMm = 297,
  globalMargins,
  globalFontSize,
  globalLineSpacing,
  globalLineSpacingMm = null,
  globalLinesPerPage = null,
  globalCharsPerLine = null,
  globalAutoFontSize = false,
  globalParagraphSpacingMm = 3.0,
  globalRuled,
  backgrounds,
  writers,
  selectorKey,
  isUniform = false,
  onChangeSelector,
  onDelete,
  onChange,
}) => {
  const writingDirection = useDocumentLayoutStore((s) => s.config.text.writing_direction);
  const [expanded, setExpanded] = useState(false);
  const [draftSelector, setDraftSelector] = useState(selectorKey ?? '');

  useEffect(() => {
    setDraftSelector(selectorKey ?? '');
  }, [selectorKey]);

  const selectedBg = backgrounds.find((b) => b.background_id === rule.background_id) ?? null;
  const effMargins = rule.margins_mm ?? globalMargins;
  const ruleWritableW = Math.max(10, Number((pageWidthMm - effMargins.left - effMargins.right).toFixed(1)));
  const ruleWritableH = Math.max(10, Number((pageHeightMm - effMargins.top - effMargins.bottom).toFixed(1)));
  const effLpp = rule.lines_per_page ?? globalLinesPerPage;
  const effCpl = rule.chars_per_line ?? globalCharsPerLine;
  const effAutoFont = rule.auto_font_size ?? globalAutoFontSize;

  const ruleResolved = resolveDirectedTypography(writingDirection, {
    areaW: ruleWritableW,
    areaH: ruleWritableH,
    fontSizeMm: rule.font_size_mm ?? globalFontSize,
    lineSpacing: rule.line_spacing ?? globalLineSpacing,
    lineSpacingMm: rule.line_spacing_mm ?? globalLineSpacingMm,
    charSpacing: 0.05,
    ruledStyle: (rule.ruled ?? globalRuled).style,
    ruledPitchMm: (rule.ruled ?? globalRuled).pitch_mm,
    linesPerPage: effLpp,
    charsPerLine: effCpl,
    autoFontSize: effAutoFont,
  });

  const applyRecommendedMargins = () => {
    if (!selectedBg) return;
    const nextRuled: RuledConfig | null = selectedBg.recommended_ruled_pitch_mm
      ? {
          style: selectedBg.background_id.includes('grid') ? 'grid' : 'lines',
          pitch_mm: selectedBg.recommended_ruled_pitch_mm,
          draw: false,
        }
      : rule.ruled;
    onChange(
      { ...rule, margins_mm: { ...selectedBg.recommended_margins_mm }, ruled: nextRuled },
      true,
    );
    setExpanded(true);
  };

  const hasOverrides = Boolean(
    rule.margins_mm ||
      rule.font_size_mm ||
      rule.line_spacing ||
      rule.line_spacing_mm ||
      rule.lines_per_page !== null ||
      rule.chars_per_line !== null ||
      rule.paragraph_spacing_mm !== null ||
      rule.ruled,
  );

  return (
    <div className={`rule-card ${tone === 'a' ? 'tone-a' : tone === 'b' ? 'tone-b' : ''}`}>
      <div className="row-between">
        <span className={`rule-badge ${tone === 'a' ? 'tone-a' : tone === 'b' ? 'tone-b' : 'tone-neutral'}`}>
          {badge}
        </span>

        <div className="row-gap" style={{ gap: 5 }}>
          {selectorKey !== undefined && onChangeSelector && (
            <input
              type="text"
              className="mono"
              value={draftSelector}
              onChange={(e) => setDraftSelector(e.target.value)}
              onBlur={() => {
                const trimmed = draftSelector.trim();
                if (trimmed && trimmed !== selectorKey) {
                  onChangeSelector(trimmed);
                } else {
                  setDraftSelector(selectorKey);
                }
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  (e.target as HTMLInputElement).blur();
                }
              }}
              placeholder="如 1 / 2-4 / 3+"
              title="1-based 页码选择器：支持单页(1)、区间(2-4)、起始(3+) 或 default"
              style={{ width: 76, padding: '2px 6px', fontSize: 12, fontWeight: 700 }}
            />
          )}
          {onDelete && (
            <button className="nudge-btn" title="删除该页规则" onClick={onDelete}>
              <Trash2 size={11} />
            </button>
          )}
        </div>
      </div>

      <div style={{ display: 'flex', gap: 9, alignItems: 'center' }}>
        <div className="rule-bg-preview" title={selectedBg ? selectedBg.name : '纯白无底稿'}>
          {selectedBg ? (
            <img src={restClient.getBackgroundImageUrl(selectedBg.background_id)} alt={selectedBg.name} />
          ) : (
            <span>无</span>
          )}
        </div>

        <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
          <input
            type="text"
            value={rule.label}
            onChange={(e) => onChange({ ...rule, label: e.target.value }, false)}
            placeholder="方案名称（如：首页方案 A）"
            style={{ padding: '4px 8px', fontSize: 12, fontWeight: 600 }}
          />
          <select
            value={rule.background_id ?? ''}
            onChange={(e) => {
              const bgId = e.target.value || null;
              useViewportStore.getState().setShowUnderlay(true);
              onChange({ ...rule, background_id: bgId }, true);
            }}
            style={{ padding: '4px 8px', fontSize: 12 }}
          >
            <option value="">空白标准纸张（无背景底稿）</option>
            {backgrounds.map((b) => (
              <option key={b.background_id} value={b.background_id}>
                {b.kind === 'uploaded' ? '[自传] ' : '[内置] '}
                {b.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {rule.background_id && (
        <div className="ctrl-row">
          <div className="ctrl-label">
            <span>底稿显示浓度</span>
            <div className="row-gap" style={{ gap: 6 }}>
              <span className="ctrl-val mono">{Math.round(rule.background_opacity * 100)}%</span>
              {selectedBg && !isUniform && (
                <button
                  type="button"
                  className="btn btn-xs btn-soft"
                  onClick={applyRecommendedMargins}
                  title={`自动填入推荐边距 (上${selectedBg.recommended_margins_mm.top} 左${selectedBg.recommended_margins_mm.left}mm)`}
                >
                  <Wand2 size={10} /> 套用底稿推荐边距
                </button>
              )}
            </div>
          </div>
          <input
            type="range"
            min={0}
            max={100}
            step={2}
            value={Math.round(rule.background_opacity * 100)}
            onChange={(e) =>
              onChange({ ...rule, background_opacity: Number(e.target.value) / 100 }, false)
            }
          />
        </div>
      )}

      <div className="mini-field">
        <span>本规则专属笔迹 (.hwfont)</span>
        <select
          value={rule.writer_id ?? ''}
          onChange={(e) => onChange({ ...rule, writer_id: e.target.value || null }, true)}
          style={{ padding: '4px 8px', fontSize: 12 }}
        >
          <option value="">跟随全局当前笔迹</option>
          {writers.map((w) => (
            <option key={w.writer_id} value={w.writer_id}>
              {w.writer_name}
              {w.writer_alias ? ` · ${w.writer_alias}` : ''}
            </option>
          ))}
        </select>
      </div>

      {isUniform ? (
        <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.4 }}>
          统一模式下所有页沿用上方全局纸张尺寸与行段距设置；点选下方底稿会自动同步尺寸与边距。
        </div>
      ) : (
        <button
          type="button"
          className="collapsible-toggle"
          onClick={() => setExpanded((v) => !v)}
        >
          <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            边距 / 行数 / 字号 / 格线覆写
            {hasOverrides && (
              <strong style={{ color: 'var(--accent-primary)', marginLeft: 5 }}>
                · {rule.margins_mm ? `${ruleWritableW.toFixed(0)}×${ruleWritableH.toFixed(0)}mm` : '已覆写'}
                {rule.lines_per_page !== null ? ` / ${rule.lines_per_page}行` : ''}
                {rule.chars_per_line !== null ? ` / ${rule.chars_per_line}字` : ''}
                {rule.line_spacing_mm && rule.lines_per_page === null ? ` / 行${rule.line_spacing_mm}mm` : ''}
                {rule.ruled && rule.ruled.style !== 'none' ? ` / 格${ruleResolved.ruled_pitch_mm.toFixed(1)}mm` : ''}
              </strong>
            )}
          </span>
          {expanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
        </button>
      )}

      {!isUniform && expanded && (
        <PageRuleOverridesSection
          rule={rule}
          pageWidthMm={pageWidthMm}
          pageHeightMm={pageHeightMm}
          ruleWritableW={ruleWritableW}
          ruleWritableH={ruleWritableH}
          ruleResolved={ruleResolved}
          globalMargins={globalMargins}
          globalFontSize={globalFontSize}
          globalLineSpacing={globalLineSpacing}
          globalLineSpacingMm={globalLineSpacingMm}
          globalLinesPerPage={globalLinesPerPage}
          globalCharsPerLine={globalCharsPerLine}
          globalAutoFontSize={globalAutoFontSize}
          globalParagraphSpacingMm={globalParagraphSpacingMm}
          globalRuled={globalRuled}
          onChange={onChange}
        />
      )}
    </div>
  );
};
