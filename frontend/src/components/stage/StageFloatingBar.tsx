import React from 'react';
import { Hand, Layers, SquareDashedMousePointer, TextSelect } from 'lucide-react';
import { resolvePageRuleForIndex } from '../../api/types';
import { selectTemplatePageIndex, useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { StageExportMenu } from './StageExportMenu';
import { StageMenu } from './StageMenu';

const INK_SWATCHES = [
  { color: '#1B365D', label: '蓝黑钢笔' },
  { color: '#181B20', label: '碳素黑' },
  { color: '#1D4ED8', label: '纯蓝圆珠笔' },
  { color: '#B91C1C', label: '朱红批注' },
];

export const StageFloatingBar: React.FC = () => {
  const showTravel = useViewportStore((s) => s.showTravel);
  const showBbox = useViewportStore((s) => s.showBbox);
  const showUnderlay = useViewportStore((s) => s.showUnderlay);
  const showRegions = useViewportStore((s) => s.showRegions);
  const showMissingGlyphs = useViewportStore((s) => s.showMissingGlyphs);
  const stageTool = useViewportStore((s) => s.stageTool);
  const inkColor = useViewportStore((s) => s.inkColor);
  const toggleTravel = useViewportStore((s) => s.toggleTravel);
  const toggleBbox = useViewportStore((s) => s.toggleBbox);
  const toggleUnderlay = useViewportStore((s) => s.toggleUnderlay);
  const toggleRegions = useViewportStore((s) => s.toggleRegions);
  const toggleMissingGlyphs = useViewportStore((s) => s.toggleMissingGlyphs);
  const setStageTool = useViewportStore((s) => s.setStageTool);
  const setShowRegions = useViewportStore((s) => s.setShowRegions);
  const setInkColor = useViewportStore((s) => s.setInkColor);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);

  const layout = useDocumentLayoutStore((s) => s.layout);
  const config = useDocumentLayoutStore((s) => s.config);
  const currentPageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const templatePage = useDocumentLayoutStore(selectTemplatePageIndex);

  const currentPageSummary = layout?.pages[currentPageIndex];
  const resolvedRule = resolvePageRuleForIndex(config.page_rules, templatePage);
  const activeRuleLabel = currentPageSummary?.applied_rule_label || resolvedRule?.label || '';

  const layers = [
    { label: '书写外框', hint: 'B', on: showBbox, toggle: toggleBbox },
    { label: '底稿', hint: 'U', on: showUnderlay, toggle: toggleUnderlay },
    { label: '空移轨迹', hint: 'T', on: showTravel, toggle: toggleTravel },
    { label: '书写区域', hint: '', on: showRegions, toggle: toggleRegions },
    { label: '缺字标记', hint: '', on: showMissingGlyphs, toggle: toggleMissingGlyphs },
  ];
  const ruleTone =
    config.page_rules.strategy === 'first_and_rest' && templatePage > 0 ? 'tone-b' : 'tone-a';

  return (
    <div className="stage-toolbar">
      <button
        type="button"
        className={`tool-toggle ${stageTool === 'pan' ? 'on' : ''}`}
        aria-pressed={stageTool === 'pan'}
        onClick={() => setStageTool('pan')}
        title="拖动画布，点选区域微调 (V)"
      >
        <Hand size={15} />
        <span className="tool-label">拖动</span>
      </button>
      <button
        type="button"
        className={`tool-toggle ${stageTool === 'select' ? 'on' : ''}`}
        aria-pressed={stageTool === 'select'}
        onClick={() => setStageTool(stageTool === 'select' ? 'pan' : 'select')}
        title="框选几行或一块，只写这部分 (M)"
      >
        <TextSelect size={15} />
        <span className="tool-label">选内容</span>
      </button>
      <button
        type="button"
        className={`tool-toggle ${stageTool === 'draw_region' ? 'on' : ''}`}
        aria-pressed={stageTool === 'draw_region'}
        onClick={() => {
          setShowRegions(true);
          setStageTool(stageTool === 'draw_region' ? 'pan' : 'draw_region');
        }}
        title="在纸上拖出一个书写区域 (R)"
      >
        <SquareDashedMousePointer size={15} />
        <span className="tool-label">画区域</span>
      </button>

      <div className="divider-v" />

      <StageMenu
        label="显示内容"
        title="选择画布上显示的内容和墨色"
        trigger={
          <>
            <Layers size={15} />
            <span className="tool-label">显示</span>
            <span className="ink-chip" style={{ background: inkColor }} />
          </>
        }
      >
        {() => (
          <>
            {layers.map((l) => (
              <label key={l.label} className="layer-row">
                <input type="checkbox" checked={l.on} onChange={l.toggle} />
                <span>{l.label}</span>
                {l.hint && <kbd>{l.hint}</kbd>}
              </label>
            ))}
            <div className="ink-row">
              <span>预览墨色</span>
              <div className="ink-swatches">
                {INK_SWATCHES.map((sw) => (
                  <button
                    key={sw.color}
                    type="button"
                    className={`ink-dot ${inkColor === sw.color ? 'active' : ''}`}
                    style={{ background: sw.color }}
                    title={sw.label}
                    aria-label={`预览墨水：${sw.label}`}
                    aria-pressed={inkColor === sw.color}
                    onClick={() => setInkColor(sw.color)}
                  />
                ))}
              </div>
            </div>
          </>
        )}
      </StageMenu>

      {config.page_rules.strategy !== 'uniform' && activeRuleLabel && (
        <button
          type="button"
          className={`rule-badge ${ruleTone}`}
          onClick={() => setLeftTab('paper')}
          title={`当前页使用的分页规则：${activeRuleLabel}（点击修改）`}
        >
          <span>{activeRuleLabel}</span>
        </button>
      )}

      <div className="divider-v" />

      <StageExportMenu />
    </div>
  );
};
