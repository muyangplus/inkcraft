import React from 'react';
import { SunMoon } from 'lucide-react';
import { useViewportStore, type ThemePreference } from '../../stores/useViewportStore';

const OPTIONS: Array<{ id: ThemePreference; label: string }> = [
  { id: 'system', label: '跟随系统' },
  { id: 'light', label: '浅色' },
  { id: 'dark', label: '深色' },
];

export const AppearanceCard: React.FC = () => {
  const preference = useViewportStore((s) => s.themePreference);
  const setPreference = useViewportStore((s) => s.setThemePreference);

  return (
    <div className="about-switch-card">
      <div className="row-gap" style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
        <SunMoon size={16} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
        外观
      </div>
      <div className="seg-group" role="group" aria-label="外观">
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
  );
};
