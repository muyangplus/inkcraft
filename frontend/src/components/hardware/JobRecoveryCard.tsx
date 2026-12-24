import React, { useEffect, useState } from 'react';
import { Crosshair, RotateCcw } from 'lucide-react';
import { penAtStroke } from '../../utils/pens';
import { PenTag } from '../common/PenTag';
import { ConfirmButton } from '../common/ConfirmButton';
import { useMachineStore } from '../../stores/useMachineStore';
import { recoverySheetText } from '../../utils/duplex';

/** Continue a job cut short by an E-Stop, alarm, abort, power loss, or restart. */
export const JobRecoveryCard: React.FC = () => {
  const job = useMachineStore((s) => s.recoverableJob);
  const activeJobId = useMachineStore((s) => s.activeJobId);
  const machineState = useMachineStore((s) => s.machineState);
  const aligned = useMachineStore((s) => s.aligned);
  const busy = useMachineStore((s) => s.busyAction !== null);
  const moveToBreakpoint = useMachineStore((s) => s.moveToBreakpoint);
  const recoverJob = useMachineStore((s) => s.recoverJob);
  const dismiss = useMachineStore((s) => s.dismissRecoverableJob);

  const [strokeNo, setStrokeNo] = useState('1');
  useEffect(() => {
    if (job) setStrokeNo(String(job.stroke_index + 1));
  }, [job]);

  if (!job || activeJobId) return null;

  const pageNo = job.page_index + 1;
  const freshPage = job.stroke_index === 0;
  const parsed = Number(strokeNo);
  const valid = Number.isInteger(parsed) && parsed >= 1 && parsed <= job.stroke_total;
  // The rest of the page only meets what is written if the sheet is located the same way
  const placed = job.aligned === aligned;
  const pen = penAtStroke(job, valid ? parsed - 1 : job.stroke_index);
  const ready = machineState === 'IDLE' && !busy && valid && placed;

  return (
    <div className="section-card job-recovery" role="region" aria-label="断点续写">
      <div className="job-recovery-head">
        <strong>上次作业未写完</strong>
        <button type="button" className="btn btn-xs" onClick={dismiss}>
          不再提示
        </button>
      </div>
      <div>
        {job.document_name ? `「${job.document_name}」` : ''}
        {freshPage
          ? `第 ${pageNo} 页还没有开始写。`
          : `停在第 ${pageNo} 页第 ${job.stroke_index + 1} / ${job.stroke_total} 笔。`}
      </div>
      {job.selection && <div>只写选中的部分，画布上其余内容不会写。</div>}
      {job.record_title && <div>{job.record_title}</div>}
      <ol>
        <li>
          {machineState === 'DISCONNECTED'
            ? '连接写字机'
            : machineState === 'IDLE'
              ? '写字机已就绪'
              : '排除故障并解锁写字机'}
        </li>
        {pen && (
          <li>
            装上 <PenTag pen={pen} /> 笔
          </li>
        )}
        <li>{freshPage ? recoverySheetText(job.next_sheet) : '确认原来的纸没有移动过'}，把笔尖移到纸张左上角并「设为 0 点」</li>
        {job.aligned && (
          <li>{aligned ? '已重新对位' : '这次作业用了套打对位：在下方「套打对位」里重新对好两个点'}</li>
        )}
        <li>点「移至断点」，核对笔尖位置后续写</li>
      </ol>
      {!job.aligned && aligned && (
        <div className="calibration-warn">这次作业没有用套打对位，请先清除对位再续写。</div>
      )}
      {!freshPage && (
        <label className="job-recovery-stroke">
          从第
          <input
            type="number"
            className="mono"
            style={{ width: 84 }}
            min={1}
            max={job.stroke_total}
            value={strokeNo}
            aria-label="续写起始笔画"
            aria-invalid={!valid}
            onChange={(e) => setStrokeNo(e.target.value)}
          />
          笔开始。拿不准就往前退几笔，重描好过漏写。
        </label>
      )}
      <div className="grid-2">
        <button
          type="button"
          className="btn"
          disabled={!ready}
          onClick={() => void moveToBreakpoint(parsed - 1)}
        >
          <Crosshair size={12} /> 移至断点
        </button>
        <ConfirmButton
          className="btn btn-primary"
          disabled={!ready}
          title="需点击两次；不会自动重新置零"
          confirmLabel="已设 0 点，开始"
          onConfirm={() => void recoverJob(parsed - 1)}
        >
          <RotateCcw size={12} /> {freshPage ? `续写第 ${pageNo} 页` : '从断点续写'}
        </ConfirmButton>
      </div>
    </div>
  );
};
