import React from 'react';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';

const DIRECTIONS = [
  { id: 'horizontal', label: '横排' },
  { id: 'vertical', label: '竖排' },
] as const;

export const WritingDirectionField: React.FC = () => {
  const direction = useDocumentLayoutStore((s) => s.config.text.writing_direction);
  const mode = useDocumentLayoutStore((s) => s.config.mode);
  const travel = useDocumentLayoutStore((s) => s.config.optimize.travel);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const isOverlay = mode === 'overlay';

  return (
    <>
      <div className="seg-group seg-fill" role="group" aria-label="书写方向">
        {DIRECTIONS.map((d) => (
          <button
            key={d.id}
            type="button"
            className={`seg-btn ${direction === d.id ? 'active' : ''}`}
            aria-pressed={direction === d.id}
            disabled={isOverlay}
            title={isOverlay ? '原稿套打写在原文件的位置上，不能改变书写方向' : undefined}
            onClick={() =>
              updateConfig(
                (p) => ({ ...p, preset_id: null, text: { ...p.text, writing_direction: d.id } }),
                true,
              )
            }
          >
            {d.label}
          </button>
        ))}
      </div>

      {direction === 'vertical' && !isOverlay && (
        <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
          从上到下、从右到左书写。公式和较长的英文、数字顺时针旋转 90 度；表格与插图保持横向，放在页面上方；单独填写的书写区域仍为横排。
        </div>
      )}

      {direction === 'vertical' && !isOverlay && travel === 'min_time' && (
        <div className="sync-hint-banner">
          <span>当前按「最短书写时间」安排笔画，落笔不按阅读顺序。</span>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() =>
              updateConfig((p) => ({ ...p, optimize: { ...p.optimize, travel: 'greedy_2opt' } }), true)
            }
          >
            改为按顺序书写
          </button>
        </div>
      )}
    </>
  );
};
