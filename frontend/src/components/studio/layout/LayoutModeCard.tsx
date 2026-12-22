import React from 'react';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../../stores/useMachineStore';
import { isJobLockedState } from '../../../utils/machineLabels';

const MODES = [
  { id: 'reflow', title: '智能重排', desc: '按所选纸张重排文字' },
  { id: 'overlay', title: '原稿套打', desc: '写在原文件的位置上，适合填表' },
] as const;

export const LayoutModeCard: React.FC = () => {
  const mode = useDocumentLayoutStore((s) => s.config.mode);
  const setMode = useDocumentLayoutStore((s) => s.setMode);
  const locked = useMachineStore((s) => isJobLockedState(s.machineState));

  return (
    <div className="section-card">
      <div className="section-head">
        <span>排版方式</span>
      </div>
      <div className="mode-grid" role="group" aria-label="排版方式">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            className={`strategy-btn ${mode === m.id ? 'active' : ''}`}
            aria-pressed={mode === m.id}
            disabled={locked}
            title={locked ? '书写进行中，结束后才能切换' : undefined}
            onClick={() => setMode(m.id)}
          >
            <span className="strategy-btn-title">{m.title}</span>
            <span className="strategy-btn-sub">{m.desc}</span>
          </button>
        ))}
      </div>
    </div>
  );
};
