import React from 'react';
import { Languages, ListChecks } from 'lucide-react';
import { supportsPinyin, type LayoutConfig } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';

type PinyinConfig = LayoutConfig['pinyin'];

const MODES: Array<{ id: PinyinConfig['mode']; label: string; title: string }> = [
  { id: 'off', label: '不标', title: '不写拼音' },
  { id: 'marked', label: '仅指定的字', title: '只给指定过读音的字标拼音' },
  { id: 'all', label: '全部汉字', title: '给每个汉字标拼音' },
];

/** 拼音标注：汉字上方加拼音，可配四线格。 */
export const PinyinCard: React.FC = () => {
  const pinyin = useDocumentLayoutStore((s) => s.config.pinyin);
  const supported = useDocumentLayoutStore((s) => supportsPinyin(s.config));
  const hasDocument = useDocumentLayoutStore((s) => s.currentDoc !== null);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const openModal = useViewportStore((s) => s.openModal);

  const update = (patch: Partial<PinyinConfig>, immediate = true) =>
    updateConfig((p) => ({ ...p, preset_id: null, pinyin: { ...p.pinyin, ...patch } }), immediate);

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Languages size={13} style={{ color: 'var(--accent-primary)' }} />
          拼音标注
        </span>
        {supported && pinyin.mode !== 'off' && (
          <button
            type="button"
            className="btn btn-xs"
            disabled={!hasDocument}
            title="检查每个字的读音，修改多音字"
            onClick={() => openModal('pinyin')}
          >
            <ListChecks size={11} /> 核对读音
          </button>
        )}
      </div>
      <div className="seg-group seg-fill" role="group" aria-label="拼音标注范围">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            className={`seg-btn ${pinyin.mode === m.id ? 'active' : ''}`}
            aria-pressed={pinyin.mode === m.id}
            disabled={!supported}
            title={m.title}
            onClick={() => update({ mode: m.id })}
          >
            {m.label}
          </button>
        ))}
      </div>
      {!supported && (
        <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>只有横排的智能重排可以标注拼音。</div>
      )}

      {supported && pinyin.mode !== 'off' && (
        <>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
            {pinyin.mode === 'marked' && '在「核对读音」里点选要标拼音的字并指定读音。'}
            正文、标题、列表与图注可以标注；表格、公式和单独填写的书写区域不标。
          </div>
          <div className="ctrl-row">
            <div className="ctrl-label">
              <span>拼音大小（字号的百分比）</span>
              <span className="mono">{Math.round(pinyin.size_ratio * 100)}%</span>
            </div>
            <input
              type="range"
              min={0.4}
              max={1}
              step={0.05}
              value={pinyin.size_ratio}
              aria-label="拼音大小"
              onChange={(e) => update({ size_ratio: Number(e.target.value) }, false)}
            />
          </div>
          <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            <span>画出四线格</span>
            <label className="switch">
              <input
                type="checkbox"
                aria-label="画出四线格"
                checked={pinyin.grid}
                onChange={(e) => update({ grid: e.target.checked })}
              />
              <span className="switch-slider" />
            </label>
          </div>
        </>
      )}
    </div>
  );
};
