import React, { useMemo } from 'react';
import { Check, RotateCcw, SunMoon } from 'lucide-react';
import { useViewportStore, type ThemePreference } from '../../stores/useViewportStore';
import {
  PALETTE_PRESETS,
  presetSeed,
  resolvePalette,
  type PaletteId,
  type PaletteSeed,
} from '../../theme/palette';

const OPTIONS: Array<{ id: ThemePreference; label: string }> = [
  { id: 'system', label: '跟随系统' },
  { id: 'light', label: '浅色' },
  { id: 'dark', label: '深色' },
];

const COLOR_FIELDS: Array<{ key: keyof PaletteSeed; label: string }> = [
  { key: 'accent', label: '主色' },
  { key: 'surface', label: '界面底色' },
  { key: 'stage', label: '画布底色' },
];

export const AppearanceCard: React.FC = () => {
  const preference = useViewportStore((s) => s.themePreference);
  const setPreference = useViewportStore((s) => s.setThemePreference);
  const theme = useViewportStore((s) => s.theme);
  const paletteId = useViewportStore((s) => s.paletteId);
  const basePreset = useViewportStore((s) => s.basePreset);
  const savedCustom = useViewportStore((s) => s.customSeed);
  const setPalette = useViewportStore((s) => s.setPalette);
  const setCustomColor = useViewportStore((s) => s.setCustomColor);
  const resetCustomPalette = useViewportStore((s) => s.resetCustomPalette);

  const customSeed = savedCustom ?? presetSeed(basePreset);
  const baseLabel = PALETTE_PRESETS.find((p) => p.id === basePreset)?.label;

  // Swatches show the colours as they will look in the current theme
  const swatches = useMemo(() => {
    const choices: Array<{ id: PaletteId; label: string; seed: PaletteSeed }> = [
      ...PALETTE_PRESETS,
      { id: 'custom', label: '自定义', seed: customSeed },
    ];
    return choices.map(({ id, label, seed }) => ({ id, label, css: resolvePalette(seed, theme).css }));
  }, [customSeed, theme]);

  return (
    <div className="about-switch-card appearance-card">
      <div className="appearance-row">
        <div className="row-gap" style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
          <SunMoon size={16} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
          外观
        </div>
        <div className="seg-group" role="group" aria-label="深浅色">
          {OPTIONS.map((o) => (
            <button
              key={o.id}
              type="button"
              className={`seg-btn ${preference === o.id ? 'active' : ''}`}
              aria-pressed={preference === o.id}
              onClick={() => setPreference(o.id)}
            >
              {o.label}
            </button>
          ))}
        </div>
      </div>

      <div className="palette-grid" role="group" aria-label="配色">
        {swatches.map(({ id, label, css }) => (
          <button
            key={id}
            type="button"
            className={`palette-swatch ${paletteId === id ? 'active' : ''}`}
            aria-pressed={paletteId === id}
            onClick={() => setPalette(id)}
          >
            <span className="palette-preview" style={{ background: css['--bg-stage'] }}>
              <span style={{ background: css['--bg-shell'] }} />
              <span style={{ background: css['--primary-bg'] }} />
            </span>
            <span className="palette-name">
              {paletteId === id && <Check size={12} strokeWidth={3} />}
              {label}
            </span>
          </button>
        ))}
      </div>

      {paletteId === 'custom' && (
        <div className="palette-custom">
          <div className="appearance-row">
            {COLOR_FIELDS.map(({ key, label }) => (
              <label key={key} className="palette-field">
                <input
                  type="color"
                  value={customSeed[key].toLowerCase()}
                  onChange={(e) => setCustomColor(key, e.target.value)}
                />
                {label}
              </label>
            ))}
            <button type="button" className="btn btn-sm" onClick={resetCustomPalette}>
              <RotateCcw size={13} /> 恢复为「{baseLabel}」
            </button>
          </div>
          <p>颜色过浅或过深时会自动微调，保证文字清晰；主色接近红色时会避开急停按钮的颜色。</p>
        </div>
      )}
    </div>
  );
};
