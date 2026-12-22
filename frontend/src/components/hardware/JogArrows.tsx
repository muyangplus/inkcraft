import React from 'react';
import {
  ArrowDown,
  ArrowDownLeft,
  ArrowDownRight,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  ArrowUpLeft,
  ArrowUpRight,
} from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';
import { machineStateLabel } from '../../utils/machineLabels';

const STEPS: Array<0.1 | 1 | 10 | 50> = [0.1, 1, 10, 50];

const DIRS = [
  { label: '左上', icon: ArrowUpLeft, dx: -1, dy: -1 },
  { label: '上', icon: ArrowUp, dx: 0, dy: -1 },
  { label: '右上', icon: ArrowUpRight, dx: 1, dy: -1 },
  { label: '左', icon: ArrowLeft, dx: -1, dy: 0 },
  null, // centre cell shows the step size
  { label: '右', icon: ArrowRight, dx: 1, dy: 0 },
  { label: '左下', icon: ArrowDownLeft, dx: -1, dy: 1 },
  { label: '下', icon: ArrowDown, dx: 0, dy: 1 },
  { label: '右下', icon: ArrowDownRight, dx: 1, dy: 1 },
];

/** Direction pad in paper directions, used by the machine panel and the calibration guides. */
export const JogArrows: React.FC = () => {
  const machineState = useMachineStore((s) => s.machineState);
  const framingKind = useMachineStore((s) => s.framingKind);
  const jogStepMm = useMachineStore((s) => s.jogStepMm);
  const jog = useMachineStore((s) => s.jog);
  const canJog = machineState === 'IDLE';

  return (
    <div className="jog-grid">
      {DIRS.map((d) =>
        d === null ? (
          <span key="step" className="jog-step mono">
            {jogStepMm}
            <small>mm</small>
          </span>
        ) : (
          <button
            key={d.label}
            type="button"
            className="jog-btn"
            disabled={!canJog}
            aria-label={`向纸面${d.label}移动`}
            title={
              canJog
                ? `向纸面${d.label}移动 ${jogStepMm} mm`
                : `写字机就绪后才能移动（当前：${machineStateLabel(machineState, framingKind)}）`
            }
            onClick={() => void jog(d.dx * jogStepMm, d.dy * jogStepMm)}
          >
            <d.icon size={17} />
          </button>
        ),
      )}
    </div>
  );
};

export const JogStepChips: React.FC = () => {
  const jogStepMm = useMachineStore((s) => s.jogStepMm);
  const setJogStepMm = useMachineStore((s) => s.setJogStepMm);

  return (
    <>
      <div className="section-subtitle">每次移动 (mm)</div>
      <div className="step-chips">
        {STEPS.map((st) => (
          <button
            key={st}
            type="button"
            className={`step-chip mono ${jogStepMm === st ? 'active' : ''}`}
            onClick={() => setJogStepMm(st)}
          >
            {st}
          </button>
        ))}
      </div>
    </>
  );
};
