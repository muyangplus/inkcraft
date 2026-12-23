import React, { useMemo, useState } from 'react';
import { BookmarkPlus, Check, RotateCcw, Sparkles, Trash2 } from 'lucide-react';
import type { PresetCategory } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { ConfirmButton } from '../../common/ConfirmButton';

type FilterKey = 'all' | PresetCategory | 'custom';

const FILTER_TABS: Array<{ key: FilterKey; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'letter', label: '信笺/抬头' },
  { key: 'homework', label: '作业/稿纸' },
  { key: 'notes', label: '笔记' },
  { key: 'overlay', label: '套打' },
  { key: 'draft', label: '快写' },
  { key: 'custom', label: '我的' },
];

// Practical paper styles, offered outside demo mode too.
const LETTER_PRESET_IDS = new Set(['letter_vertical', 'letter_horizontal']);

export const PresetGalleryCard: React.FC = () => {
  const [filterCat, setFilterCat] = useState<FilterKey>('all');
  const [savingPreset, setSavingPreset] = useState(false);
  const [newPresetName, setNewPresetName] = useState('');

  const config = useDocumentLayoutStore((s) => s.config);
  const presets = useDocumentLayoutStore((s) => s.presets);
  const customPresets = useDocumentLayoutStore((s) => s.customPresets);
  const applyPreset = useDocumentLayoutStore((s) => s.applyPreset);
  const saveCustomPreset = useDocumentLayoutStore((s) => s.saveCustomPreset);
  const deleteCustomPreset = useDocumentLayoutStore((s) => s.deleteCustomPreset);
  const resetConfig = useDocumentLayoutStore((s) => s.resetConfig);

  const appMode = useViewportStore((s) => s.appMode);

  const visibleBuiltinPresets = useMemo(() => {
    if (appMode !== 'demo') return presets.filter((p) => LETTER_PRESET_IDS.has(p.preset_id));
    if (filterCat === 'custom') return [];
    if (filterCat === 'all') return presets;
    return presets.filter((p) => p.category === filterCat);
  }, [presets, filterCat, appMode]);

  const visibleCustomPresets = useMemo(() => {
    if (appMode !== 'demo' || filterCat === 'all' || filterCat === 'custom') return customPresets;
    return [];
  }, [customPresets, filterCat, appMode]);

  const handleSavePresetSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPresetName.trim()) return;
    saveCustomPreset(newPresetName.trim());
    setNewPresetName('');
    setSavingPreset(false);
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Sparkles size={13} style={{ color: 'var(--accent-primary)' }} />
          {appMode === 'demo' ? '内置与自定义参数预设' : `信笺与我的模板 (${customPresets.length})`}
        </span>
        <button
          className="btn btn-xs btn-soft"
          onClick={() => setSavingPreset((v) => !v)}
          title="将当前底稿尺寸、区域字段与书写参数保存为个人模板"
        >
          <BookmarkPlus size={11} /> 保存当前
        </button>
      </div>

      {savingPreset && (
        <form
          onSubmit={handleSavePresetSubmit}
          style={{
            display: 'flex',
            gap: 6,
            padding: 8,
            borderRadius: 9,
            background: 'var(--accent-soft)',
            border: '1px solid var(--rule-a-border)',
          }}
        >
          <input
            type="text"
            autoFocus
            value={newPresetName}
            onChange={(e) => setNewPresetName(e.target.value)}
            placeholder="输入模板名称（如：课程实验报告）"
            style={{ flex: 1, padding: '5px 8px' }}
          />
          <button type="submit" className="btn btn-xs btn-primary" disabled={!newPresetName.trim()}>
            保存
          </button>
        </form>
      )}

      {appMode === 'demo' && (
        <div className="filter-pills">
          {FILTER_TABS.map((t) => (
            <button
              key={t.key}
              className={`filter-pill ${filterCat === t.key ? 'active' : ''}`}
              onClick={() => setFilterCat(t.key)}
            >
              {t.label}
              {t.key === 'custom' && customPresets.length > 0 ? ` (${customPresets.length})` : ''}
            </button>
          ))}
        </div>
      )}

      {visibleCustomPresets.length > 0 || visibleBuiltinPresets.length > 0 || appMode === 'demo' ? (
        <div className="preset-list">
          {visibleCustomPresets.map((cp) => {
            const isActive = config.preset_id === cp.preset_id;
            return (
              <div
                key={cp.preset_id}
                className={`preset-card ${isActive ? 'active' : ''}`}
                role="button"
                tabIndex={0}
                onClick={() => applyPreset(cp.config, cp.name)}
                onKeyDown={(e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === 'Enter' || e.key === ' ') applyPreset(cp.config, cp.name);
                }}
              >
                <div className="preset-card-title">
                  <span>★ {cp.name}</span>
                  <div className="row-gap" style={{ gap: 4 }}>
                    {isActive && <Check size={13} style={{ color: 'var(--accent-primary)' }} />}
                    <span onClick={(e) => e.stopPropagation()}>
                      <ConfirmButton
                        className="btn btn-xs"
                        title="删除该模板，需点击两次"
                        confirmLabel="确认删除"
                        onConfirm={() => deleteCustomPreset(cp.preset_id)}
                      >
                        <Trash2 size={11} />
                      </ConfirmButton>
                    </span>
                  </div>
                </div>
                <div className="preset-card-desc">{cp.description}</div>
              </div>
            );
          })}

          {visibleBuiltinPresets.map((p) => {
            const isActive = config.preset_id === p.preset_id;
            return (
              <button
                key={p.preset_id}
                type="button"
                className={`preset-card ${isActive ? 'active' : ''}`}
                onClick={() => applyPreset(p.config, p.name)}
              >
                <div className="preset-card-title">
                  <span>{p.name}</span>
                  {isActive && <Check size={13} style={{ color: 'var(--accent-primary)', flexShrink: 0 }} />}
                </div>
                <div className="preset-card-desc">{p.description}</div>
                <div className="preset-tags">
                  {p.tags.map((tag) => (
                    <span key={tag} className="preset-tag">
                      {tag}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}

          {visibleBuiltinPresets.length === 0 && visibleCustomPresets.length === 0 && appMode === 'demo' && (
            <div style={{ fontSize: 12, color: 'var(--text-muted)', padding: '10px 4px', textAlign: 'center' }}>
              {filterCat === 'custom'
                ? '暂无自定义模板，点击右上角「保存当前」即可保存。'
                : '正在加载内置演示预设…'}
            </div>
          )}
        </div>
      ) : (
        <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
          配置好自定义区域或参数后，可点击「保存当前」沉淀个人模板。
        </div>
      )}

      <div className="row-between">
        <span className="section-subtitle">版面设置会自动保留到下次打开。</span>
        <ConfirmButton
          className="btn btn-xs"
          title="把纸张、字号、书写区域和精调全部恢复默认，需点击两次；文稿和模板不受影响"
          confirmLabel="确认恢复"
          onConfirm={() => void resetConfig()}
        >
          <RotateCcw size={11} /> 恢复默认
        </ConfirmButton>
      </div>
    </div>
  );
};
