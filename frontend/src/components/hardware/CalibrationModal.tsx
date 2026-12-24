import React, { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, Grid3x3, RotateCcw, Ruler, Save, Target, X } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { CalibrationState, MachineProfile, PenTrialGrid, StepCorrection } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { machineStateLabel } from '../../utils/machineLabels';
import { ConfirmButton } from '../common/ConfirmButton';
import { BrushSteps } from './BrushSteps';
import { JogArrows, JogStepChips } from './JogArrows';
import { NibOffsetSteps } from './NibOffsetSteps';

const ORIGIN_LABEL = {
  top_left: '左上角',
  top_right: '右上角',
  bottom_left: '左下角',
  bottom_right: '右下角',
} as const;

const SETTING_LABEL = {
  z_down_mm: '落笔高度 (mm)',
  servo_down: '落笔 S 值',
  laser_power: '激光功率 S',
} as const;

const COLUMNS = 'ABCD';

const TABS = [
  ['size', '尺寸校准'],
  ['pen', '落笔试写'],
  ['nib', '笔尖偏移'],
  ['brush', '笔锋'],
] as const;

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export function numberOrNull(text: string): number | null {
  const value = Number(text);
  return text.trim() !== '' && Number.isFinite(value) ? value : null;
}

/** Pen value the profile holds now, in the unit of the trial's rows. */
function penValueOf(profile: MachineProfile, setting: PenTrialGrid['setting']): number | null {
  if (setting === 'z_down_mm') return profile.pen.z_down_mm;
  if (setting === 'laser_power') return profile.pen.laser_power;
  return numberOrNull(/S\s*(\d+(?:\.\d+)?)/i.exec(profile.pen.servo_down)?.[1] ?? '');
}

/** Guides for size, pen pressure and speed, nib offsets, and thick and thin strokes. Each works on its own. */
export const CalibrationModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'calibration');
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);
  const paperW = useDocumentLayoutStore((s) => s.config.page.width_mm) || 210;
  const paperH = useDocumentLayoutStore((s) => s.config.page.height_mm) || 297;
  const machineState = useMachineStore((s) => s.machineState);
  const framingKind = useMachineStore((s) => s.framingKind);
  const workZero = useMachineStore((s) => s.workZero);
  const profile = useMachineStore((s) => s.getActiveProfile());
  const zeroXY = useMachineStore((s) => s.zeroXY);
  const setPen = useMachineStore((s) => s.setPen);
  const adoptProfile = useMachineStore((s) => s.adoptProfile);

  const [tab, setTab] = useState<(typeof TABS)[number][0]>('size');
  const [state, setState] = useState<CalibrationState | null>(null);
  const [levelStep, setLevelStep] = useState('');
  const [busy, setBusy] = useState(false);

  const idle = machineState === 'IDLE';
  const levelStepMm = numberOrNull(levelStep);
  const validStep = levelStepMm !== null && levelStepMm > 0 ? levelStepMm : undefined;

  const refresh = useCallback(async () => {
    try {
      setState(await restClient.getCalibration({ width: paperW, height: paperH }, validStep));
    } catch (err) {
      pushToast(`读取校准信息失败: ${messageOf(err)}`, 'error');
    }
  }, [paperW, paperH, validStep, pushToast]);

  // Drawings become usable once the machine is idle again, and stop being so when it is not
  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, refresh, machineState, workZero, profile]);

  if (!isOpen) return null;

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (err) {
      pushToast(messageOf(err), 'error');
    } finally {
      setBusy(false);
      void refresh();
    }
  };

  const canDraw = idle && workZero === 'set' && !busy;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="校准"
      onClick={() => openModal(null)}
    >
      <div className="modal-box calibration-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Ruler size={15} /> 校准
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          <div className="seg-group seg-fill" role="group" aria-label="校准项目">
            {TABS.map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`seg-btn ${tab === id ? 'active' : ''}`}
                aria-pressed={tab === id}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
          </div>

          {!idle && (
            <div className="calibration-note" role="status">
              {machineState === 'FRAMING'
                ? `${machineStateLabel(machineState, framingKind)}中，请等它画完。需要停下时按急停或 Esc。`
                : `写字机空闲时才能校准（当前：${machineStateLabel(machineState, framingKind)}）。`}
            </div>
          )}

          <section className="calibration-step">
            <h3>1. 放一张废纸，对好零点</h3>
            <p>
              把笔尖移到纸张{ORIGIN_LABEL[profile.origin]}，点「设为 0 点」。图案画在这个角附近，距纸边 10 mm。
            </p>
            <div className="calibration-zero">
              <JogArrows />
              <div className="calibration-zero-side">
                <JogStepChips />
                <div className="grid-2">
                  <button type="button" className="btn btn-sm" disabled={!idle} onClick={() => void setPen('up')}>
                    <ArrowUp size={12} /> 抬笔
                  </button>
                  <button type="button" className="btn btn-sm" disabled={!idle} onClick={() => void setPen('down')}>
                    <ArrowDown size={12} /> 落笔
                  </button>
                </div>
                <button type="button" className="btn btn-sm" disabled={!idle} onClick={() => void zeroXY()}>
                  <Target size={12} /> 设为 0 点
                </button>
                <span className={workZero === 'set' ? 'calibration-ok' : 'calibration-warn'} role="status">
                  {workZero === 'set'
                    ? '0 点已设好'
                    : workZero === 'stale'
                      ? '步数已改变，请重新设 0 点'
                      : '还没有设 0 点'}
                </span>
              </div>
            </div>
          </section>

          {state &&
            (tab === 'size' ? (
              <SizeSteps
                state={state}
                canDraw={canDraw}
                canWrite={idle && !busy}
                onDraw={(horizontal, vertical) =>
                  run(async () => {
                    await restClient.drawSizeLines({
                      horizontal_mm: horizontal,
                      vertical_mm: vertical,
                      paper_width_mm: paperW,
                      paper_height_mm: paperH,
                    });
                  })
                }
                onApply={(measured) =>
                  run(async () => {
                    const res = await restClient.applySteps(measured);
                    adoptProfile(res.profile);
                    pushToast('步数已写入。请重新设 0 点，可再画一次线段验证', 'success');
                  })
                }
                onRestore={() =>
                  run(async () => {
                    const res = await restClient.restoreSteps();
                    adoptProfile(res.profile);
                    pushToast('已恢复校准前的步数，请重新设 0 点', 'success');
                  })
                }
              />
            ) : tab === 'nib' ? (
              <NibOffsetSteps
                state={state}
                profile={profile}
                canDraw={canDraw}
                canSave={!busy && machineState !== 'FRAMING'}
                run={run}
              />
            ) : tab === 'brush' ? (
              <BrushSteps
                state={state}
                profile={profile}
                canDraw={canDraw}
                canSave={!busy && machineState !== 'FRAMING'}
                run={run}
              />
            ) : (
              <PenSteps
                state={state}
                profile={profile}
                levelStep={levelStep}
                setLevelStep={setLevelStep}
                canDraw={canDraw}
                canSave={!busy && machineState !== 'FRAMING'}
                onDraw={() =>
                  run(async () => {
                    await restClient.drawPenTrial(validStep);
                  })
                }
                onApply={(level, feed) =>
                  run(async () => {
                    const res = await restClient.applyPenTrial(level, feed);
                    adoptProfile(res.profile);
                    pushToast('落笔参数和书写速度已保存到当前档案', 'success');
                  })
                }
              />
            ))}
        </div>
      </div>
    </div>
  );
};

interface SizeStepsProps {
  state: CalibrationState;
  canDraw: boolean;
  canWrite: boolean;
  onDraw: (horizontal: number | null, vertical: number | null) => Promise<void>;
  onApply: (measured: { horizontal_mm: number | null; vertical_mm: number | null }) => Promise<void>;
  onRestore: () => Promise<void>;
}

const SizeSteps: React.FC<SizeStepsProps> = ({ state, canDraw, canWrite, onDraw, onApply, onRestore }) => {
  const [lengthH, setLengthH] = useState('');
  const [lengthV, setLengthV] = useState('');
  const [measuredH, setMeasuredH] = useState('');
  const [measuredV, setMeasuredV] = useState('');
  const [corrections, setCorrections] = useState<StepCorrection[]>([]);
  const [problem, setProblem] = useState<string | null>(null);

  const drawn = state.drawn_lines;
  const h = numberOrNull(measuredH);
  const v = numberOrNull(measuredV);
  const known = state.horizontal.steps !== null && state.vertical.steps !== null;
  const previous = Object.entries(state.previous_steps ?? {});
  const drawnKey = drawn ? `${drawn.horizontal_mm}x${drawn.vertical_mm}` : null;

  // Readings belong to the lines they were taken from
  useEffect(() => {
    if (drawnKey === null) {
      setMeasuredH('');
      setMeasuredV('');
    }
  }, [drawnKey]);

  useEffect(() => {
    setCorrections([]);
    setProblem(null);
    if (drawnKey === null || (h === null && v === null)) return;
    let cancelled = false;
    const id = window.setTimeout(() => {
      restClient.previewSteps({ horizontal_mm: h, vertical_mm: v }).then(
        (res) => !cancelled && setCorrections(res.corrections),
        (err: unknown) => !cancelled && setProblem(messageOf(err)),
      );
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(id);
    };
  }, [drawnKey, h, v]);

  const needed = corrections.some((c) => c.needed);

  return (
    <>
      <section className="calibration-step">
        <h3>2. 画两条标准线段</h3>
        <p>线段两端有短刻度，画完后量刻度之间的距离。线越长，量得越准。</p>
        <div className="grid-2">
          <LengthInput
            label="水平线段"
            value={lengthH}
            placeholder={state.horizontal.default_mm}
            max={state.horizontal.max_mm}
            onChange={setLengthH}
          />
          <LengthInput
            label="竖直线段"
            value={lengthV}
            placeholder={state.vertical.default_mm}
            max={state.vertical.max_mm}
            onChange={setLengthV}
          />
        </div>
        <ConfirmButton
          className="btn"
          disabled={!canDraw}
          confirmLabel="写字机会落笔画线，再点一次开始"
          onConfirm={() => void onDraw(numberOrNull(lengthH), numberOrNull(lengthV))}
        >
          <Ruler size={13} /> {drawn ? '重新画线' : '画线'}
        </ConfirmButton>
      </section>

      <section className="calibration-step">
        <h3>3. 填实测长度</h3>
        {!known && (
          <p className="calibration-warn">没有读到固件步数（$100 / $101），不能写入。请重新连接写字机。</p>
        )}
        {drawn ? (
          <div className="grid-2">
            <LengthInput
              label={`水平（应为 ${drawn.horizontal_mm} mm）`}
              value={measuredH}
              onChange={setMeasuredH}
            />
            <LengthInput
              label={`竖直（应为 ${drawn.vertical_mm} mm）`}
              value={measuredV}
              onChange={setMeasuredV}
            />
          </div>
        ) : (
          <p>画完线段后在这里填写。</p>
        )}
        {problem && <p className="calibration-warn">{problem}</p>}
        {corrections.length > 0 && (
          <table className="calibration-table">
            <thead>
              <tr>
                <th>方向</th>
                <th>误差</th>
                <th>旧步数</th>
                <th>新步数</th>
              </tr>
            </thead>
            <tbody className="mono">
              {corrections.map((c) => (
                <tr key={c.direction}>
                  <td>
                    {c.direction === 'horizontal' ? '水平' : '竖直'} {c.key}
                  </td>
                  <td>
                    {c.error_mm > 0 ? '+' : ''}
                    {c.error_mm} mm（{c.error_pct}%）
                  </td>
                  <td>{c.old_steps}</td>
                  <td>{c.needed ? c.new_steps : '无需调整'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {corrections.length > 0 && !needed && <p>误差在尺子的读数误差以内，无需调整。</p>}
        {needed && (
          <>
            <p>步数保存在写字机的控制板里，对所有软件生效。写入后需要重新设 0 点。</p>
            <ConfirmButton
              className="btn btn-primary"
              disabled={!canWrite}
              confirmLabel="再点一次，写入新步数"
              onConfirm={() => void onApply({ horizontal_mm: h, vertical_mm: v })}
            >
              <Save size={13} /> 写入新步数
            </ConfirmButton>
          </>
        )}
        {previous.length > 0 && (
          <div className="row-between">
            <span className="mono">校准前：{previous.map(([k, value]) => `${k}=${value}`).join('，')}</span>
            <ConfirmButton
              className="btn btn-sm"
              disabled={!canWrite}
              confirmLabel="再点一次恢复"
              onConfirm={() => void onRestore()}
            >
              <RotateCcw size={12} /> 恢复旧步数
            </ConfirmButton>
          </div>
        )}
      </section>
    </>
  );
};

interface LengthInputProps {
  label: string;
  value: string;
  placeholder?: number;
  max?: number;
  onChange: (value: string) => void;
}

const LengthInput: React.FC<LengthInputProps> = ({ label, value, placeholder, max, onChange }) => (
  <label className="ctrl-row">
    <span className="ctrl-label">
      {label}
      {max !== undefined && <span>最长 {max} mm</span>}
    </span>
    <input
      type="number"
      className="mono"
      inputMode="decimal"
      min={0}
      max={max}
      step={0.1}
      value={value}
      placeholder={placeholder === undefined ? 'mm' : String(placeholder)}
      onChange={(e) => onChange(e.target.value)}
    />
  </label>
);

interface PenStepsProps {
  state: CalibrationState;
  profile: MachineProfile;
  levelStep: string;
  setLevelStep: (value: string) => void;
  canDraw: boolean;
  canSave: boolean;
  onDraw: () => Promise<void>;
  onApply: (level: number, feed: number) => Promise<void>;
}

const PenSteps: React.FC<PenStepsProps> = ({
  state,
  profile,
  levelStep,
  setLevelStep,
  canDraw,
  canSave,
  onDraw,
  onApply,
}) => {
  const [picked, setPicked] = useState<{ level: number; feed: number } | null>(null);
  const plan = state.pen_plan ?? null;
  const drawn = state.drawn_pen_trial ?? null;
  const drawnKey = drawn ? `${drawn.levels.join()}|${drawn.feeds.join()}` : '';

  useEffect(() => setPicked(null), [drawnKey]);

  return (
    <>
      <section className="calibration-step">
        <h3>2. 画试写网格</h3>
        {plan ? (
          <>
            <p>
              从最轻写到最重，写得太重时可以随时按急停。
              {plan.note
                ? `${plan.note}。`
                : `${SETTING_LABEL[plan.setting]}：${plan.levels.join('、')}。`}
              书写速度：{plan.feeds.join('、')} mm/min。
            </p>
            {!plan.note && (
              <label className="ctrl-row">
                <span className="ctrl-label">
                  每档相差
                  <span>最大 {plan.level_step_max}</span>
                </span>
                <input
                  type="number"
                  className="mono"
                  min={0}
                  max={plan.level_step_max}
                  step={plan.setting === 'z_down_mm' ? 0.05 : 1}
                  value={levelStep}
                  placeholder={String(plan.level_step)}
                  onChange={(e) => setLevelStep(e.target.value)}
                />
              </label>
            )}
          </>
        ) : (
          <p className="calibration-warn">{state.pen_plan_error}</p>
        )}
        <ConfirmButton
          className="btn"
          disabled={!canDraw || !plan}
          confirmLabel="写字机会落笔试写，再点一次开始"
          onConfirm={() => void onDraw()}
        >
          <Grid3x3 size={13} /> {drawn ? '重新试写' : '开始试写'}
        </ConfirmButton>
      </section>

      <section className="calibration-step">
        <h3>3. 选写得最好的一格</h3>
        {drawn ? (
          <>
            <p>对照纸上的编号，选线条连续、没有断墨和抖动的一格。</p>
            <TrialGrid grid={drawn} profile={profile} picked={picked} onPick={setPicked} />
            <ConfirmButton
              className="btn btn-primary"
              disabled={!canSave || !picked}
              confirmLabel="再点一次，保存到当前档案"
              onConfirm={() => picked && void onApply(picked.level, picked.feed)}
            >
              <Save size={13} />
              {picked ? `采用 ${picked.level + 1}${COLUMNS[picked.feed]} 格` : '先选一格'}
            </ConfirmButton>
          </>
        ) : (
          <p>试写完成后在这里选择。</p>
        )}
      </section>
    </>
  );
};

interface TrialGridProps {
  grid: PenTrialGrid;
  profile: MachineProfile;
  picked: { level: number; feed: number } | null;
  onPick: (cell: { level: number; feed: number }) => void;
}

const TrialGrid: React.FC<TrialGridProps> = ({ grid, profile, picked, onPick }) => (
  <table className="calibration-table trial-grid">
    <thead>
      <tr>
        <th>{grid.note ? '速度 (mm/min)' : SETTING_LABEL[grid.setting]}</th>
        {grid.feeds.map((feed, col) => (
          <th key={feed}>
            {COLUMNS[col]} · {feed}
          </th>
        ))}
      </tr>
    </thead>
    <tbody>
      {grid.levels.map((level, row) => (
        <tr key={level}>
          <th className="mono">
            {row + 1}
            {!grid.note && ` · ${level}`}
          </th>
          {grid.feeds.map((feed, col) => {
            const active = picked?.level === row && picked.feed === col;
            const current =
              feed === profile.feed_draw && (!!grid.note || level === penValueOf(profile, grid.setting));
            return (
              <td key={feed}>
                <button
                  type="button"
                  className={`trial-cell ${active ? 'active' : ''}`}
                  aria-pressed={active}
                  aria-label={`第 ${row + 1} 行 ${COLUMNS[col]} 列`}
                  onClick={() => onPick({ level: row, feed: col })}
                >
                  {row + 1}
                  {COLUMNS[col]}
                  {current && <small>现用</small>}
                </button>
              </td>
            );
          })}
        </tr>
      ))}
    </tbody>
  </table>
);
