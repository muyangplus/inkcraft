import React, { useEffect } from 'react';
import { Crosshair, MapPin, Target } from 'lucide-react';
import type { AlignmentState, Vec2 } from '../../api/types';
import { isRecorded, useAlignmentStore, type MarkIndex } from '../../stores/useAlignmentStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { ConfirmButton } from '../common/ConfirmButton';
import { JogArrows, JogStepChips } from './JogArrows';

type AlignmentResult = NonNullable<AlignmentState['result']>;

const MARKS: MarkIndex[] = [0, 1];

function describeTurn(deg: number): string {
  if (Math.abs(deg) < 0.05) return '没有放歪';
  return `${deg > 0 ? '顺时针' : '逆时针'}歪了 ${Math.abs(deg).toFixed(1)}°`;
}

const ResultNumbers: React.FC<{ result: AlignmentResult }> = ({ result }) => (
  <>
    <div>
      纸张{describeTurn(result.turned_deg)}；两点相距 {result.page_distance_mm.toFixed(1)} mm，实测{' '}
      {result.measured_distance_mm.toFixed(1)} mm，每个点最多差{' '}
      <strong>{result.residual_mm.toFixed(2)} mm</strong>。
    </div>
    {result.needs_size_calibration && (
      <div className="calibration-warn">
        两个距离相差超过 0.5%。先做「校准」里的尺寸校准再对位，会更准。
      </div>
    )}
  </>
);

/** Locates a printed form by two marks, so that fields land in its boxes even if it lies askew. */
export const AlignmentCard: React.FC = () => {
  const { open, points, pickIndex, state, busy } = useAlignmentStore();
  const { setOpen, startPicking, record, confirm, clear } = useAlignmentStore.getState();

  const machineState = useMachineStore((s) => s.machineState);
  const workZero = useMachineStore((s) => s.workZero);
  const aligned = useMachineStore((s) => s.aligned);
  const { zeroXY, moveTo, setPen } = useMachineStore.getState();
  const picking = useViewportStore((s) => s.stageTool === 'pick_mark');

  const idle = machineState === 'IDLE' && !busy;
  const zeroSet = workZero === 'set';
  const active = aligned ? (state?.active ?? null) : null;
  const complete = MARKS.every((i) => isRecorded(state, i, points[i]));

  return (
    <div className="section-card" role="region" aria-label="套打对位">
      <div className="section-head">
        <span>套打对位</span>
        <button
          type="button"
          className="btn btn-xs"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? '收起' : aligned ? '重新对位' : '两点对位'}
        </button>
      </div>

      {active && (
        <div className="alignment-active">
          <strong>已对位</strong>
          <ResultNumbers result={active} />
          <div>多页连写时，每张纸都要放在同一位置。重新设 0 点、急停或断开后需要重新对位。</div>
        </div>
      )}
      {!open && !aligned && (
        <div className="section-subtitle">
          往印好的表格上填字时，用纸上的两个点找准位置，纸放歪一点也能对上。
        </div>
      )}

      {open && !zeroSet && (
        <div className="calibration-note">
          先把笔尖移到纸角，再设 0 点。
          <button
            type="button"
            className="btn btn-sm"
            disabled={!idle}
            onClick={() => void zeroXY()}
          >
            <Target size={12} /> 设为 0 点
          </button>
        </div>
      )}

      {open && (
        <>
          <div className="section-subtitle">
            选两个好认的点，比如表格的左上角和右下角，离得越远越准（至少 40 mm）。
            每个点都先在画布上点选，再把笔尖移到纸上的同一点，然后记录。
          </div>

          {MARKS.map((i) => (
            <MarkRow
              key={i}
              index={i}
              point={points[i]}
              recorded={isRecorded(state, i, points[i])}
              picking={picking && pickIndex === i}
              canMove={idle && zeroSet}
              onPick={() => startPicking(i)}
              onApproach={(p) => void moveTo(p.x, p.y, undefined, 'page')}
              onRecord={() => void record(i)}
            />
          ))}

          <div className="jog-layout">
            <JogArrows />
            <div className="alignment-jog-side">
              <JogStepChips />
              <div className="grid-2">
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!idle}
                  onClick={() => void setPen('up')}
                >
                  抬笔
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!idle}
                  onClick={() => void setPen('down')}
                >
                  落笔
                </button>
              </div>
            </div>
          </div>

          {complete && state?.error && (
            <div className="calibration-note" role="alert">
              {state.error}
            </div>
          )}
          {complete && state?.result && (
            <div className="alignment-active" role="status">
              <ResultNumbers result={state.result} />
              <ConfirmButton
                className="btn btn-primary"
                disabled={!idle}
                confirmLabel="再点一次启用"
                onConfirm={() => void confirm()}
              >
                使用这次对位
              </ConfirmButton>
            </div>
          )}
          {!aligned && state && state.marks.length > 0 && (
            <button type="button" className="btn btn-sm" disabled={!idle} onClick={() => void clear()}>
              清除已记录的点
            </button>
          )}
        </>
      )}
    </div>
  );
};

const MarkRow: React.FC<{
  index: MarkIndex;
  point: Vec2 | null;
  recorded: boolean;
  picking: boolean;
  canMove: boolean;
  onPick: () => void;
  onApproach: (point: Vec2) => void;
  onRecord: () => void;
}> = ({ index, point, recorded, picking, canMove, onPick, onApproach, onRecord }) => (
  <div className="alignment-mark">
    <div className="row-between">
      <strong className="alignment-mark-name">第 {index + 1} 点</strong>
      <span className={recorded ? 'calibration-ok' : 'section-subtitle'} role="status">
        {point ? `X ${point.x.toFixed(1)} · Y ${point.y.toFixed(1)} mm` : '还没有选'}
        {recorded && ' ✓'}
      </span>
    </div>
    <div className="alignment-mark-actions">
      <button
        type="button"
        className={`btn btn-sm ${picking ? 'is-on' : ''}`}
        aria-pressed={picking}
        title="在画布的纸面上点一下这个点"
        onClick={onPick}
      >
        <Crosshair size={12} /> {point ? '重选' : '点选'}
      </button>
      <button
        type="button"
        className="btn btn-sm"
        disabled={!point || !canMove}
        title="抬笔移到这个点的大概位置，再用方向键微调"
        onClick={() => point && onApproach(point)}
      >
        移到附近
      </button>
      <button
        type="button"
        className={`btn btn-sm ${point && !recorded ? 'btn-primary' : ''}`}
        disabled={!point || !canMove}
        title="笔尖已经对准纸上的这个点，记下位置并抬笔"
        onClick={onRecord}
      >
        <MapPin size={12} /> {recorded ? '重记' : '记录'}
      </button>
    </div>
  </div>
);

/** Shown in every view while an alignment is in force; also keeps the alignment store up to date. */
export const AlignmentBadge: React.FC = () => {
  const aligned = useMachineStore((s) => s.aligned);
  const marks = useMachineStore((s) => s.alignmentMarks);
  const machineState = useMachineStore((s) => s.machineState);
  const wsConnected = useMachineStore((s) => s.wsConnected);
  const busy = useAlignmentStore((s) => s.busy);
  const { refresh, clear } = useAlignmentStore.getState();

  useEffect(() => {
    if (wsConnected) void refresh();
  }, [aligned, marks, wsConnected, refresh]);

  if (!aligned) return null;
  return (
    <span
      className="align-tag"
      role="status"
      title="正在按纸上的两个点定位；每张纸都要放在同一位置"
    >
      已对位
      <ConfirmButton
        className="link-btn"
        disabled={machineState !== 'IDLE' || busy}
        title={machineState === 'IDLE' ? '清除对位，恢复按 0 点定位' : '写字机空闲时才能清除'}
        confirmLabel="再点一次"
        onConfirm={() => void clear()}
      >
        清除
      </ConfirmButton>
    </span>
  );
};
