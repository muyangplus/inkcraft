import React, { useEffect, useState } from 'react';
import { Crosshair, Grid3x3, Save } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { CalibrationState, MachineProfile } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { penName } from '../../utils/pens';
import { ConfirmButton } from '../common/ConfirmButton';
import { PenTag } from '../common/PenTag';
import { numberOrNull } from './CalibrationModal';

export interface CalibrationTabProps {
  state: CalibrationState;
  profile: MachineProfile;
  canDraw: boolean;
  canSave: boolean;
  /** Runs an action with the buttons blocked, reports its failure, and refreshes `state`. */
  run: (action: () => Promise<void>) => Promise<void>;
}

const MAX_OFFSET_MM = 10;

type Readings = Record<string, { x: string; y: string }>;

function readingOf(text: string): number | null {
  const value = numberOrNull(text);
  return value !== null && Math.abs(value) <= MAX_OFFSET_MM ? value : null;
}

/** Each pen draws a cross onto a scale of the first pen; the readings move it back when writing. */
export const NibOffsetSteps: React.FC<CalibrationTabProps> = ({ state, profile, canDraw, canSave, run }) => {
  const ink = useDocumentLayoutStore((s) => s.config.ink);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);
  const adoptProfile = useMachineStore((s) => s.adoptProfile);

  const pens = ink?.enabled ? ink.pens.map((p, i) => ({ ...p, name: penName(p.name, i) })) : [];
  const [reference, ...others] = pens;
  const penKey = pens.map((p) => p.pen_id).join('|');
  const stored = profile.pen_offsets_mm;

  const [readings, setReadings] = useState<Readings>({});
  useEffect(() => {
    // Stored values may have been measured against another pen than the first of this layout
    const base = stored?.[penKey.split('|')[0]];
    const next: Readings = {};
    for (const id of penKey.split('|').slice(1)) {
      const at = base ? stored?.[id] : undefined;
      next[id] = {
        x: at && base ? String(Number((at.x - base.x).toFixed(3))) : '',
        y: at && base ? String(Number((at.y - base.y).toFixed(3))) : '',
      };
    }
    setReadings(next);
  }, [penKey, stored]);

  if (others.length === 0) {
    return (
      <section className="calibration-step">
        <h3>2. 先准备两支以上的笔</h3>
        <p>只用一支笔时不需要补偿。请先在「笔迹」中开启多色笔，并设好要用的笔。</p>
        <button
          type="button"
          className="btn"
          onClick={() => {
            openModal(null);
            setLeftTab('writer');
          }}
        >
          去设置多色笔
        </button>
      </section>
    );
  }

  const scales = state.drawn_nib_scales;
  const drawn = scales && scales.pen_ids.join('|') === penKey ? scales : null;
  const filled = others.filter((p) => readings[p.pen_id]?.x.trim() || readings[p.pen_id]?.y.trim());
  const offsets = filled.map((p) => {
    const r = readings[p.pen_id];
    return [p.pen_id, { x: readingOf(r.x || '0'), y: readingOf(r.y || '0') }] as const;
  });
  const valid = offsets.length > 0 && offsets.every(([, o]) => o.x !== null && o.y !== null);

  const cross = (penId: string, check: boolean) =>
    run(async () => {
      await restClient.drawNibCross(penId, check);
    });

  return (
    <>
      <section className="calibration-step">
        <h3>2. 画刻度</h3>
        <p>
          装上 <PenTag pen={reference} />{' '}
          {'笔。它会给其他每支笔各画两个带毫米刻度的十字：上面一行用来测量，下面一行用来核对。' +
            '画完后不要移动纸，也不要重新设 0 点。'}
        </p>
        <ConfirmButton
          className="btn"
          disabled={!canDraw}
          confirmLabel="写字机会落笔画刻度，再点一次开始"
          onConfirm={() =>
            void run(async () => {
              await restClient.drawNibScales(pens.map((p) => p.pen_id));
            })
          }
        >
          <Grid3x3 size={13} /> {drawn ? '重新画刻度' : '画刻度'}
        </ConfirmButton>
      </section>

      <section className="calibration-step">
        <h3>3. 逐支换笔画十字，填入偏差</h3>
        <p>
          {'换笔后先用上面的「抬笔」「落笔」确认高度，再画十字。看它的竖线、横线落在刻度的第几毫米，每小格 1 mm：' +
            '偏右、偏下填正数，偏左、偏上填负数。'}
        </p>
        <table className="calibration-table nib-table">
          <thead>
            <tr>
              <th>笔</th>
              <th>画十字</th>
              <th>左右 (mm)</th>
              <th>上下 (mm)</th>
            </tr>
          </thead>
          <tbody>
            {others.map((pen, i) => (
              <tr key={pen.pen_id}>
                <td>
                  <span className="mono">{i + 2}</span> <PenTag pen={pen} />
                </td>
                <td>
                  <ConfirmButton
                    className="btn btn-sm"
                    disabled={!canDraw || !drawn}
                    confirmLabel="已装好，开始"
                    onConfirm={() => void cross(pen.pen_id, false)}
                  >
                    <Crosshair size={12} /> {drawn?.crossed.includes(pen.pen_id) ? '再画一次' : '画十字'}
                  </ConfirmButton>
                </td>
                {(['x', 'y'] as const).map((axis) => (
                  <td key={axis}>
                    <input
                      type="number"
                      className="mono"
                      min={-MAX_OFFSET_MM}
                      max={MAX_OFFSET_MM}
                      step={0.1}
                      placeholder="0"
                      aria-label={`${pen.name}笔${axis === 'x' ? '左右' : '上下'}偏差`}
                      value={readings[pen.pen_id]?.[axis] ?? ''}
                      onChange={(e) => {
                        const value = e.target.value;
                        setReadings((r) => ({
                          ...r,
                          [pen.pen_id]: { ...(r[pen.pen_id] ?? { x: '', y: '' }), [axis]: value },
                        }));
                      }}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {offsets.length > 0 && !valid && (
          <p className="calibration-warn">偏差需在 ±{MAX_OFFSET_MM} mm 之内。</p>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canSave || !valid}
          onClick={() =>
            void run(async () => {
              const res = await restClient.saveNibOffsets({
                reference_pen_id: reference.pen_id,
                offsets: Object.fromEntries(offsets.map(([id, o]) => [id, { x: o.x ?? 0, y: o.y ?? 0 }])),
              });
              adoptProfile(res.profile);
              pushToast('笔尖偏移已保存到当前档案，多色笔书写时自动补偿', 'success');
            })
          }
        >
          <Save size={13} /> 保存偏差
        </button>
      </section>

      <section className="calibration-step">
        <h3>4. 核对</h3>
        <p>保存后再画一次，十字应正好落在下面一行刻度的中心。还差多少，就在原来的数值上加多少，再保存一次。</p>
        <div className="nib-checks">
          {others.map((pen) => (
            <ConfirmButton
              key={pen.pen_id}
              className="btn btn-sm"
              disabled={!canDraw || !drawn || !stored?.[pen.pen_id]}
              confirmLabel="已装好，开始"
              onConfirm={() => void cross(pen.pen_id, true)}
            >
              <Crosshair size={12} /> 核对「{pen.name}」
            </ConfirmButton>
          ))}
        </div>
        <p>补偿以设 0 点时装的笔为准：开始书写前，请装上控制条提示的第一支笔，用它设 0 点。</p>
      </section>
    </>
  );
};
