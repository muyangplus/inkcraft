import React from 'react';
import { Palette, Plus, Trash2 } from 'lucide-react';
import type { InkConfig, InkPen } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { penName } from '../../../utils/pens';

const MAX_PENS = 6;

const NEW_PENS: Array<Omit<InkPen, 'pen_id'>> = [
  { name: '黑色', color: '#1A1A1A' },
  { name: '红色', color: '#C62828' },
  { name: '蓝色', color: '#1D4ED8' },
  { name: '绿色', color: '#15803D' },
  { name: '紫色', color: '#7E22CE' },
  { name: '橙色', color: '#C2410C' },
];

type PenRuleKey = Exclude<keyof InkConfig, 'enabled' | 'pens'>;

const PEN_RULES: Array<{ key: PenRuleKey; label: string }> = [
  { key: 'text_pen', label: '正文' },
  { key: 'heading_pen', label: '标题' },
  { key: 'formula_pen', label: '公式' },
  { key: 'table_line_pen', label: '表格线' },
  { key: 'chart_pen', label: '图表插图' },
  { key: 'caption_pen', label: '图注' },
  { key: 'ruled_pen', label: '横格线' },
];

/** 多色笔：选择每类内容用哪支笔，书写时按笔分批，写完一支停下提示换笔。 */
export const InkPensCard: React.FC = () => {
  const ink = useDocumentLayoutStore((s) => s.config.ink);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);

  const update = (patch: Partial<InkConfig>, immediate = true) =>
    updateConfig((p) => ({ ...p, preset_id: null, ink: { ...p.ink, ...patch } }), immediate);

  const updatePen = (penId: string, patch: Partial<InkPen>) =>
    update({ pens: ink.pens.map((p) => (p.pen_id === penId ? { ...p, ...patch } : p)) }, false);

  const addPen = () => {
    const template =
      NEW_PENS.find((t) => !ink.pens.some((p) => p.color.toLowerCase() === t.color.toLowerCase())) ??
      NEW_PENS[0];
    update({ pens: [...ink.pens, { ...template, pen_id: `pen_${Date.now().toString(36)}` }] });
  };

  // Whatever used the pen goes back to the default, instead of keeping an id that no longer exists.
  const removePen = (penId: string) =>
    updateConfig((p) => {
      const rules = Object.fromEntries(
        PEN_RULES.filter(({ key }) => p.ink[key] === penId).map(({ key }) => [key, '']),
      );
      return {
        ...p,
        preset_id: null,
        ink: { ...p.ink, ...rules, pens: p.ink.pens.filter((x) => x.pen_id !== penId) },
        regions: p.regions.map((r) => (r.pen_id === penId ? { ...r, pen_id: null } : r)),
      };
    }, true);

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Palette size={13} style={{ color: 'var(--accent-primary)' }} />
          多色笔
        </span>
        <label className="switch" title="按颜色分批书写">
          <input
            type="checkbox"
            aria-label="启用多色笔"
            checked={ink.enabled}
            onChange={(e) => update({ enabled: e.target.checked })}
          />
          <span className="switch-slider" />
        </label>
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
        每页按笔分批书写，写完一支就停下，等你换好笔再继续。
        {ink.enabled && '换笔后笔尖位置可能有偏差。请先在「写字机 → 校准 → 笔尖偏移」中测量，保存后书写时会自动补偿。'}
      </div>

      {ink.enabled && (
        <>
          {ink.pens.map((p, i) => (
            <div key={p.pen_id} className="pen-row">
              <input
                type="color"
                value={p.color}
                aria-label={`第 ${i + 1} 支笔的颜色`}
                onChange={(e) => updatePen(p.pen_id, { color: e.target.value })}
              />
              <input
                type="text"
                value={p.name}
                maxLength={20}
                placeholder={penName('', i)}
                aria-label={`第 ${i + 1} 支笔的名称`}
                onChange={(e) => updatePen(p.pen_id, { name: e.target.value })}
              />
              <button
                type="button"
                className="btn btn-xs"
                disabled={ink.pens.length <= 1}
                aria-label={`删除「${penName(p.name, i)}」笔`}
                title="删除这支笔"
                onClick={() => removePen(p.pen_id)}
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}
          {ink.pens.length < MAX_PENS && (
            <button type="button" className="btn btn-sm" onClick={addPen}>
              <Plus size={12} /> 添加一支笔
            </button>
          )}

          <div className="grid-2">
            {PEN_RULES.map(({ key, label }) => (
              <label key={key} className="mini-field">
                <span>{label}</span>
                <select
                  value={ink.pens.some((p) => p.pen_id === ink[key]) ? ink[key] : ink.pens[0].pen_id}
                  onChange={(e) => update({ [key]: e.target.value })}
                >
                  {ink.pens.map((p, i) => (
                    <option key={p.pen_id} value={p.pen_id}>
                      {penName(p.name, i)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        </>
      )}
    </div>
  );
};
