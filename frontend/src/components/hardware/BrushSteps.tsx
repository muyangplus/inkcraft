import React, { useEffect, useState } from 'react';
import { PenLine, Save } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { BrushConfig } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { ConfirmButton } from '../common/ConfirmButton';
import { numberOrNull } from './CalibrationModal';
import type { CalibrationTabProps } from './NibOffsetSteps';

type Depth = 'start_lift_mm' | 'end_lift_mm' | 'turn_press_mm' | 'ramp_mm';

const ROW_LABEL = ['弱', '中', '强'];
const RAMP_RANGE = [0.3, 10] as const;

/** Pen height changes at the start, the end and the turns of a stroke, for soft nibs on a Z axis. */
export const BrushSteps: React.FC<CalibrationTabProps> = ({ state, profile, canDraw, canSave, run }) => {
  const travel = useDocumentLayoutStore((s) => s.config.optimize.travel);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const adoptProfile = useMachineStore((s) => s.adoptProfile);
  const pushToast = useViewportStore((s) => s.pushToast);

  const brush = profile.pen.brush;
  const [draft, setDraft] = useState<Record<Depth, string>>(() => textOf(brush));
  const [picked, setPicked] = useState<number | null>(null);
  const rows = state.drawn_brush_trial;
  const rowsKey = JSON.stringify(rows);

  useEffect(() => setDraft(textOf(brush)), [brush]);
  useEffect(() => setPicked(null), [rowsKey]);

  const range = state.brush_range;
  if (!range) {
    return (
      <section className="calibration-step">
        <h3>2. 这台写字机不能写出笔锋</h3>
        <p>
          笔锋靠书写时改变落笔深度实现，只有步进 Z 笔控能做到。舵机和激光机型只有抬、落两个位置，笔画仍按原来的方式书写。
        </p>
      </section>
    );
  }

  const fields: Array<{ key: Depth; label: string; hint: string; min: number; max: number }> = [
    { key: 'start_lift_mm', label: '起笔提起', hint: '越大，起笔越细', min: 0, max: range.lift_max_mm },
    { key: 'end_lift_mm', label: '收笔提起', hint: '越大，收笔越尖', min: 0, max: range.lift_max_mm },
    { key: 'turn_press_mm', label: '转折加深', hint: '越大，转折越粗', min: 0, max: range.press_max_mm },
    { key: 'ramp_mm', label: '过渡长度', hint: '粗细变化的距离', min: RAMP_RANGE[0], max: RAMP_RANGE[1] },
  ];
  const values = fields.map(({ key, min, max }) => {
    const value = numberOrNull(draft[key]);
    return value !== null && value >= min && value <= max ? value : null;
  });
  const valid = values.every((v) => v !== null);
  const wanted = {
    enabled: true,
    ...Object.fromEntries(fields.map((f, i) => [f.key, values[i] ?? 0])),
  } as BrushConfig;

  const save = (next: BrushConfig, message: string) =>
    run(async () => {
      const res = await restClient.updateProfile(profile.profile_id, {
        ...profile,
        pen: { ...profile.pen, brush: next },
      });
      adoptProfile(res.profile);
      pushToast(message, 'success');
    });

  return (
    <>
      <section className="calibration-step">
        <h3>2. 设定轻重并试写</h3>
        <p>
          起笔、收笔时笔尖比落笔高度（Z {profile.pen.z_down_mm}）提起一些，转折时再压下一些。需要软头笔或毛笔，硬头笔看不出变化。
        </p>
        <div className="grid-2">
          {fields.map((f, i) => (
            <label key={f.key} className="ctrl-row">
              <span className="ctrl-label">
                {f.label} (mm)
                <span>
                  {f.hint}，{f.min}–{f.max}
                </span>
              </span>
              <input
                type="number"
                className="mono"
                min={f.min}
                max={f.max}
                step={0.05}
                aria-invalid={values[i] === null}
                value={draft[f.key]}
                onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))}
              />
            </label>
          ))}
        </div>
        <p>试写会画三行：弱、中、强，深度分别为上面数值的 0.5、1、1.5 倍。压得太重时请按急停。</p>
        <ConfirmButton
          className="btn"
          disabled={!canDraw || !valid}
          confirmLabel="写字机会落笔试写，再点一次开始"
          onConfirm={() =>
            void run(async () => {
              await restClient.drawBrushTrial(wanted);
            })
          }
        >
          <PenLine size={13} /> {rows ? '重新试写' : '开始试写'}
        </ConfirmButton>
      </section>

      <section className="calibration-step">
        <h3>3. 选一行，开启笔锋</h3>
        {rows ? (
          <>
            <div className="seg-group seg-fill" role="group" aria-label="试写行">
              {rows.map((row, i) => (
                <button
                  key={i}
                  type="button"
                  className={`seg-btn ${picked === i ? 'active' : ''}`}
                  aria-pressed={picked === i}
                  onClick={() => setPicked(i)}
                >
                  {i + 1} {ROW_LABEL[i]} · {row.start_lift_mm} / {row.end_lift_mm} / {row.turn_press_mm}
                </button>
              ))}
            </div>
            <p>数字依次为起笔提起、收笔提起、转折加深。</p>
            <ConfirmButton
              className="btn btn-primary"
              disabled={!canSave || picked === null}
              confirmLabel="再点一次，保存并开启笔锋"
              onConfirm={() =>
                picked !== null &&
                void run(async () => {
                  const res = await restClient.applyBrushTrial(picked);
                  adoptProfile(res.profile);
                  pushToast('笔锋已开启，并保存到当前档案', 'success');
                })
              }
            >
              <Save size={13} /> {picked === null ? '先选一行' : `采用第 ${picked + 1} 行`}
            </ConfirmButton>
          </>
        ) : (
          <p>试写完成后在这里选择。</p>
        )}
        <div className="row-between">
          <span className={brush.enabled ? 'calibration-ok' : ''} role="status">
            {brush.enabled ? '笔锋已开启，书写文字和公式时生效' : '笔锋未开启'}
          </span>
          {brush.enabled ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={!canSave}
              onClick={() => void save({ ...brush, enabled: false }, '笔锋已关闭')}
            >
              关闭笔锋
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-sm"
              disabled={!canSave || !valid}
              onClick={() => void save(wanted, '笔锋已开启，并保存到当前档案')}
            >
              不试写，直接开启
            </button>
          )}
        </div>
        {travel === 'min_time' && (
          <div className="calibration-note">
            现在的笔画顺序是「最短书写时间」，会把首尾相近的笔画连成一笔，连接处不出笔锋。
            <button
              type="button"
              className="link-btn"
              onClick={() =>
                updateConfig((c) => ({ ...c, optimize: { ...c.optimize, travel: 'greedy_2opt' } }), true)
              }
            >
              改为保留笔顺
            </button>
          </div>
        )}
        <p>画布预览不显示粗细变化，表格线、图表和格线不受影响。</p>
      </section>
    </>
  );
};

function textOf(brush: BrushConfig): Record<Depth, string> {
  return {
    start_lift_mm: String(brush.start_lift_mm),
    end_lift_mm: String(brush.end_lift_mm),
    turn_press_mm: String(brush.turn_press_mm),
    ramp_mm: String(brush.ramp_mm),
  };
}
