import React, { useState } from 'react';
import { ChevronRight, SlidersHorizontal } from 'lucide-react';
import {
  effectiveAutoFontRatio,
  isVerticalText,
  resolveDirectedTypography,
  resolvePageRuleForIndex,
} from '../../../api/types';
import { selectTemplatePageIndex, useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../../stores/useMachineStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { NumericInput } from './NumericInput';
import {
  applyOrientation,
  applyPaperSizePreset,
  applyWritingAreaHeight,
  applyWritingAreaOrigin,
  applyWritingAreaWidth,
  centerWritingAreaInPaper,
  fitPaperToWritingArea,
  matchPageToWorkspace,
  syncOrientation,
} from './pageGeometryActions';
import { PaperMarginSection } from './PaperMarginSection';
import { UnderlayCalibrationSection } from './UnderlayCalibrationSection';
import { WritingAreaGeometrySection } from './WritingAreaGeometrySection';

export const PaperGeometryCard: React.FC = () => {
  const [geomMode, setGeomMode] = useState<'area' | 'paper'>('area');

  const config = useDocumentLayoutStore((s) => s.config);
  const currentPageIndex = useDocumentLayoutStore(selectTemplatePageIndex);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const clearPageRuleOverrides = useDocumentLayoutStore((s) => s.clearPageRuleOverrides);
  const profiles = useMachineStore((s) => s.profiles);
  const activeProfileId = useMachineStore((s) => s.activeProfileId);
  const activeProfile = profiles.find((p) => p.profile_id === activeProfileId) ?? profiles[0] ?? null;
  const appMode = useViewportStore((s) => s.appMode);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);

  const activeRule = resolvePageRuleForIndex(config.page_rules, currentPageIndex);
  const isCustomStrategy = config.page_rules.strategy !== 'uniform';
  const hasMarginsOverride = Boolean(isCustomStrategy && activeRule?.margins_mm);

  const writableW = Math.max(
    10,
    Number((config.page.width_mm - config.page.margins_mm.left - config.page.margins_mm.right).toFixed(1)),
  );
  const writableH = Math.max(
    10,
    Number((config.page.height_mm - config.page.margins_mm.top - config.page.margins_mm.bottom).toFixed(1)),
  );
  const effLpp =
    (isCustomStrategy && activeRule?.lines_per_page !== null && activeRule?.lines_per_page !== undefined
      ? activeRule.lines_per_page
      : config.text.lines_per_page) ?? null;

  const resolvedPreview = resolveDirectedTypography(config.text.writing_direction, {
    areaW: writableW,
    areaH: writableH,
    fontSizeMm: config.text.font_size_mm,
    lineSpacing: config.text.line_spacing,
    lineSpacingMm: config.text.line_spacing_mm,
    charSpacing: config.text.char_spacing,
    charScaleX: config.text.char_scale_x,
    charScaleY: config.text.char_scale_y,
    ruledStyle: config.text.ruled.style,
    ruledPitchMm: config.text.ruled.pitch_mm,
    linesPerPage: effLpp,
    charsPerLine: config.text.chars_per_line,
    autoFontSize: config.text.auto_font_size,
    autoFontRatio: effectiveAutoFontRatio(config),
  });

  const wsX = activeProfile?.workspace_mm.x ?? 210;
  const wsY = activeProfile?.workspace_mm.y ?? 297;
  const ruledLockedByLines = effLpp !== null && config.text.ruled.style !== 'none';

  const isVertical = isVerticalText(config);

  const patchPage = (fn: (page: typeof config.page) => typeof config.page, immediate = true) =>
    updateConfig((p) => ({ ...p, preset_id: null, page: fn(p.page) }), immediate);

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <SlidersHorizontal size={13} style={{ color: 'var(--accent-primary)' }} />
          尺寸 (mm)
        </span>
        {(config.page.size !== 'A4' ||
          Math.abs(config.page.width_mm - 210) > 0.2 ||
          Math.abs(config.page.height_mm - 297) > 0.2) && (
          <button
            type="button"
            className="btn btn-xs"
            onClick={() =>
              patchPage((pg) => ({
                ...pg,
                size: 'A4',
                width_mm: 210,
                height_mm: 297,
                orientation: 'portrait',
                margins_mm: { top: 22, right: 20, bottom: 22, left: 20 },
                underlay_fit: 'fill',
                underlay_width_mm: null,
                underlay_height_mm: null,
                underlay_offset_x_mm: 0,
                underlay_offset_y_mm: 0,
              }))
            }
            title="恢复空白标准 A4 (210×297 mm)"
          >
            恢复 A4
          </button>
        )}
      </div>

      <div className="seg-group seg-fill" role="group" aria-label="尺寸设定方式">
        <button
          type="button"
          aria-pressed={geomMode === 'area'}
          className={`seg-btn ${geomMode === 'area' ? 'active' : ''}`}
          onClick={() => setGeomMode('area')}
        >
          按书写区域
        </button>
        <button
          type="button"
          aria-pressed={geomMode === 'paper'}
          className={`seg-btn ${geomMode === 'paper' ? 'active' : ''}`}
          onClick={() => setGeomMode('paper')}
        >
          按纸张边距
        </button>
      </div>

      {geomMode === 'area' ? (
        <WritingAreaGeometrySection
          page={config.page}
          writableW={writableW}
          writableH={writableH}
          wsX={wsX}
          wsY={wsY}
          onCommitWidth={(val) => val !== null && patchPage((pg) => applyWritingAreaWidth(pg, val))}
          onCommitHeight={(val) => val !== null && patchPage((pg) => applyWritingAreaHeight(pg, val))}
          onCommitOriginX={(val) => val !== null && patchPage((pg) => applyWritingAreaOrigin(pg, 'x', val))}
          onCommitOriginY={(val) => val !== null && patchPage((pg) => applyWritingAreaOrigin(pg, 'y', val))}
          onFitPaperToArea={() => patchPage(fitPaperToWritingArea)}
          onCenterArea={() => patchPage(centerWritingAreaInPaper)}
          onMatchWorkspace={() => patchPage((pg) => matchPageToWorkspace(pg, wsX, wsY))}
        />
      ) : (
        <PaperMarginSection
          page={config.page}
          appMode={appMode}
          writableW={writableW}
          writableH={writableH}
          onPaperSize={(size) => patchPage((pg) => applyPaperSizePreset(pg, size))}
          onOrientation={(ori) => patchPage((pg) => applyOrientation(pg, ori))}
          onCommitPageDim={(dim, val) => {
            if (val === null) return;
            patchPage((pg) => {
              const nw = dim === 'width_mm' ? val : pg.width_mm;
              const nh = dim === 'height_mm' ? val : pg.height_mm;
              return { ...pg, size: 'custom', [dim]: val, orientation: syncOrientation(nw, nh) };
            }, false);
          }}
          onCommitMargin={(side, val) => {
            if (val === null) return;
            patchPage((pg) => ({ ...pg, margins_mm: { ...pg.margins_mm, [side]: val } }), false);
          }}
          onCommitAreaWidth={(val) => val !== null && patchPage((pg) => applyWritingAreaWidth(pg, val))}
          onCommitAreaHeight={(val) => val !== null && patchPage((pg) => applyWritingAreaHeight(pg, val))}
        />
      )}

      {hasMarginsOverride && (
        <div className="sync-hint-banner">
          <span>第 {currentPageIndex + 1} 页应用了分规则独立边距。</span>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => clearPageRuleOverrides(currentPageIndex)}
          >
            恢复全局边距
          </button>
        </div>
      )}

      <div className="grid-2">
        <div className="mini-field">
          <span>信纸基线吸附</span>
          <select
            value={config.text.ruled.style}
            onChange={(e) =>
              updateConfig(
                (p) => ({
                  ...p,
                  preset_id: null,
                  text: {
                    ...p.text,
                    ruled: { ...p.text.ruled, style: e.target.value as 'none' | 'lines' | 'grid' },
                  },
                }),
                true,
              )
            }
          >
            <option value="none">{isVertical ? '纯白自由列距' : '纯白自由行距'}</option>
            <option value="lines">{isVertical ? '竖向界栏对齐' : '横线贴线对齐'}</option>
            <option value="grid">方格逐字对齐</option>
          </select>
        </div>
        <div className="mini-field">
          <span>
            {ruledLockedByLines
              ? `格线间距 (自动 ${resolvedPreview.ruled_pitch_mm.toFixed(2)} mm)`
              : '格线间距 (mm)'}
          </span>
          <NumericInput
            className="mono"
            min={5}
            max={25}
            decimals={1}
            disabled={ruledLockedByLines}
            value={ruledLockedByLines ? Number(resolvedPreview.ruled_pitch_mm.toFixed(2)) : config.text.ruled.pitch_mm}
            onCommit={(val) => {
              if (val === null) return;
              updateConfig((p) => ({
                ...p,
                preset_id: null,
                text: { ...p.text, ruled: { ...p.text.ruled, pitch_mm: val } },
              }));
            }}
          />
        </div>
      </div>

      <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
        <span>让写字机把格线也画出来</span>
        <label className="switch">
          <input
            type="checkbox"
            checked={config.text.ruled.draw}
            onChange={(e) =>
              updateConfig(
                (p) => ({
                  ...p,
                  preset_id: null,
                  text: { ...p.text, ruled: { ...p.text.ruled, draw: e.target.checked } },
                }),
                true,
              )
            }
          />
          <span className="switch-slider" />
        </label>
      </div>

      <UnderlayCalibrationSection
        page={config.page}
        onPatchPage={(patch) => updateConfig((p) => ({ ...p, page: { ...p.page, ...patch } }))}
      />

      <button
        type="button"
        className="collapsible-toggle"
        onClick={() => setLeftTab('form')}
      >
        <span>去「填表」画多个书写区域</span>
        <ChevronRight size={14} />
      </button>
    </div>
  );
};
