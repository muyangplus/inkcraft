import React from 'react';
import { Underline } from 'lucide-react';
import type { LayoutConfig } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';

type EmphasisConfig = LayoutConfig['emphasis'];

const MARKS = [
  { key: 'bold', label: '加粗' },
  { key: 'underline', label: '下划线' },
  { key: 'dots', label: '着重号' },
] as const;

/** 重点标记：选择把文稿里的哪些标记写出来，以及加粗的写法。 */
export const EmphasisCard: React.FC = () => {
  const emphasis = useDocumentLayoutStore((s) => s.config.emphasis);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);

  const update = (patch: Partial<EmphasisConfig>, immediate = true) =>
    updateConfig((p) => ({ ...p, preset_id: null, emphasis: { ...p.emphasis, ...patch } }), immediate);

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Underline size={13} style={{ color: 'var(--accent-primary)' }} />
          重点标记
        </span>
      </div>
      <div className="row-between" role="group" aria-label="要写出的重点标记">
        {MARKS.map(({ key, label }) => (
          <label key={key} className="row-gap" style={{ fontSize: 12, cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={emphasis[key]}
              onChange={(e) => update({ [key]: e.target.checked })}
            />
            {label}
          </label>
        ))}
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
        选中的标记会照文稿写出，来自 Word、Markdown 或编辑文字时添加。加粗是把每一笔错开一点重复写。
      </div>

      {emphasis.bold && (
        <div className="grid-2">
          <label className="mini-field">
            <span>加粗描写遍数</span>
            <select
              value={emphasis.bold_passes}
              onChange={(e) => update({ bold_passes: Number(e.target.value) })}
            >
              {[2, 3, 4].map((n) => (
                <option key={n} value={n}>
                  {n} 遍
                </option>
              ))}
            </select>
          </label>
          <div className="ctrl-row">
            <div className="ctrl-label">
              <span>错开宽度</span>
              <span className="mono">{emphasis.bold_width_mm.toFixed(2)} mm</span>
            </div>
            <input
              type="range"
              min={0.05}
              max={1.5}
              step={0.05}
              value={emphasis.bold_width_mm}
              aria-label="加粗错开宽度（毫米）"
              onChange={(e) => update({ bold_width_mm: Number(e.target.value) }, false)}
            />
          </div>
        </div>
      )}
    </div>
  );
};
