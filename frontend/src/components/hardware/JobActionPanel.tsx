import React, { useState } from 'react';
import {
  FileCheck2,
  Pause,
  PenLine,
  Play,
  RotateCcw,
  Scan,
  XCircle,
} from 'lucide-react';
import { ConfirmButton } from '../common/ConfirmButton';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { MACHINE_STATE_LABEL } from '../../utils/machineLabels';

export const JobActionPanel: React.FC = () => {
  const layout = useDocumentLayoutStore((s) => s.layout);
  const currentPageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const activePagePaths = useDocumentLayoutStore((s) => s.activePagePaths);

  const machineState = useMachineStore((s) => s.machineState);
  const activeJobId = useMachineStore((s) => s.activeJobId);
  const busyAction = useMachineStore((s) => s.busyAction);
  const profiles = useMachineStore((s) => s.profiles);
  const activeProfileId = useMachineStore((s) => s.activeProfileId);

  const frameCheck = useMachineStore((s) => s.frameCheck);
  const startJob = useMachineStore((s) => s.startJob);
  const pauseJob = useMachineStore((s) => s.pauseJob);
  const resumeJob = useMachineStore((s) => s.resumeJob);
  const enterPenChange = useMachineStore((s) => s.enterPenChange);
  const abortJob = useMachineStore((s) => s.abortJob);

  const pushToast = useViewportStore((s) => s.pushToast);
  const openPaperChangeModal = useViewportStore((s) => s.openPaperChangeModal);

  const [writeScope, setWriteScope] = useState<'page' | 'all'>('all');

  const profile =
    profiles.find((p) => p.profile_id === activeProfileId) ??
    useMachineStore.getState().getActiveProfile();

  const pageCount = layout?.page_count ?? 0;
  const currentPageSummary = layout?.pages[currentPageIndex];
  const strokeCount = activePagePaths?.strokeCount ?? currentPageSummary?.stats.stroke_count ?? 0;
  const bbox = activePagePaths?.bbox ?? currentPageSummary?.bbox ?? [0, 0, 0, 0];

  const isOutOfBounds =
    bbox[2] > bbox[0] &&
    (bbox[0] < 0 ||
      bbox[1] < 0 ||
      bbox[2] > profile.workspace_mm.x ||
      bbox[3] > profile.workspace_mm.y);

  const canFrame =
    (machineState === 'IDLE' || machineState === 'PAPER_CHANGE') &&
    Boolean(layout) &&
    strokeCount > 0 &&
    !isOutOfBounds;

  const canStart =
    machineState === 'IDLE' && Boolean(layout) && pageCount > 0 && strokeCount > 0 && !isOutOfBounds;

  const canPause = machineState === 'RUNNING' && Boolean(activeJobId);
  const canResume =
    (machineState === 'PAUSED' || machineState === 'PEN_CHANGE') && Boolean(activeJobId);
  const canPenChange = machineState === 'PAUSED' && Boolean(activeJobId);
  const canAbort =
    (machineState === 'RUNNING' ||
      machineState === 'HOLDING' ||
      machineState === 'PAUSED' ||
      machineState === 'PEN_CHANGE' ||
      machineState === 'PAPER_CHANGE') &&
    Boolean(activeJobId);

  // Tell the operator what is missing instead of only greying the button out
  const hasJob = Boolean(activeJobId);
  const blockReason = hasJob
    ? null
    : machineState === 'DISCONNECTED'
      ? '写字机未连接，请先在上方点击「连接」'
      : machineState === 'ERROR'
        ? '通信出错，请检查串口后重新连接'
        : machineState === 'ALARM' || machineState === 'ESTOPPED'
          ? '机台已锁定，请排查后解锁并重新对零'
          : !layout || strokeCount === 0
            ? '当前页没有可书写的笔画，请先导入文稿或输入文本'
            : isOutOfBounds
              ? `内容超出写字机幅面 ${profile.workspace_mm.x}×${profile.workspace_mm.y} mm，请缩小纸张或调整偏移`
              : null;

  const handleFrame = () => {
    if (!layout) return;
    if (strokeCount === 0) {
      pushToast('当前页无有效书写笔画，已拦截试跑', 'warn');
      return;
    }
    if (isOutOfBounds) {
      pushToast('当前页外框超出写字机物理工作区，请缩小纸张或调整偏移', 'error');
      return;
    }
    void frameCheck(layout.layout_id, currentPageIndex);
  };

  const handleStart = () => {
    if (!layout) return;
    if (strokeCount === 0) {
      pushToast('当前页无有效书写笔画（可能套打块已全部禁用）', 'warn');
      return;
    }
    if (writeScope === 'page' || layout.page_count <= 1) {
      void startJob(layout.layout_id, [currentPageIndex], currentPageIndex);
    } else {
      const indices = Array.from(
        { length: Math.max(1, layout.page_count - currentPageIndex) },
        (_, i) => currentPageIndex + i,
      );
      void startJob(layout.layout_id, indices, currentPageIndex);
    }
  };

  return (
    <div className="section-card job-card">
      <div className="section-head">
        <span>外框与书写作业</span>
        {isOutOfBounds && (
          <span style={{ color: 'var(--state-danger)', fontSize: 10.5 }}>超出物理幅面!</span>
        )}
      </div>

      {pageCount > 1 && (
        <div className="seg-group" style={{ width: '100%' }}>
          <button
            type="button"
            style={{ flex: 1, justifyContent: 'center', fontSize: 11, padding: '4px 6px' }}
            className={`seg-btn ${writeScope === 'page' ? 'active' : ''}`}
            onClick={() => setWriteScope('page')}
            title={`仅书写当前选中的第 ${currentPageIndex + 1} 页`}
          >
            仅本页 (P{currentPageIndex + 1})
          </button>
          <button
            type="button"
            style={{ flex: 1, justifyContent: 'center', fontSize: 11, padding: '4px 6px' }}
            className={`seg-btn ${writeScope === 'all' ? 'active' : ''}`}
            onClick={() => setWriteScope('all')}
            title={`从 P${currentPageIndex + 1} 连写至 P${pageCount}（每页自动停靠换纸）`}
          >
            连写 (P{currentPageIndex + 1}–P{pageCount})
          </button>
        </div>
      )}

      {blockReason && (
        <div className="job-hint" role="status">
          {blockReason}
        </div>
      )}

      <button
        type="button"
        className={`btn ${isOutOfBounds ? 'btn-danger-outline' : 'btn-cyan'}`}
        style={{ width: '100%', height: 34 }}
        disabled={!canFrame || busyAction === 'frame'}
        title={
          isOutOfBounds
            ? '外框超出写字机物理工作区，已拦截'
            : machineState === 'IDLE' || machineState === 'PAPER_CHANGE'
              ? '强制抬笔沿当前页边界外框试跑一圈'
              : `当前状态（${MACHINE_STATE_LABEL[machineState]}）不能试跑外框`
        }
        onClick={handleFrame}
      >
        <Scan size={13} />
        {isOutOfBounds
          ? '外框越界 — 已拦截'
          : `外框试跑 (P${currentPageIndex + 1})`}
      </button>

      <button
        type="button"
        className="btn btn-primary"
        style={{ width: '100%', height: 36, fontSize: 12.5 }}
        disabled={!canStart || busyAction === 'startJob'}
        title={
          machineState !== 'IDLE'
            ? `写字机就绪后才能开始书写（当前：${MACHINE_STATE_LABEL[machineState]}）`
            : isOutOfBounds
              ? '路径超出工作区'
              : '开始流式书写'
        }
        onClick={handleStart}
      >
        <Play size={13} />
        {pageCount > 1 && writeScope === 'all'
          ? `开始书写 (P${currentPageIndex + 1}–P${pageCount})`
          : pageCount > 1
            ? `开始书写本页 (P${currentPageIndex + 1})`
            : '开始书写当前页'}
      </button>

      <div className="grid-2">
        {machineState === 'PAUSED' || machineState === 'PEN_CHANGE' ? (
          <button
            type="button"
            className="btn btn-success"
            disabled={!canResume}
            title="发送 ~ 恢复流式书写 (Shift+Space)"
            onClick={() => void resumeJob()}
          >
            <RotateCcw size={12} /> 续写 (~)
          </button>
        ) : (
          <button
            type="button"
            className="btn btn-warn"
            disabled={!canPause}
            title="发送 ! 平滑减速暂停并抬笔 (Shift+Space)"
            onClick={() => void pauseJob()}
          >
            <Pause size={12} /> {machineState === 'HOLDING' ? '减速中…' : '暂停 (!)'}
          </button>
        )}

        <button
          type="button"
          className="btn"
          disabled={!canPenChange}
          title={
            canPenChange
              ? '记录断点并抬笔移至前端换笔安全泊位'
              : '请先点击「暂停」，停稳后再换笔'
          }
          onClick={() => void enterPenChange()}
        >
          <PenLine size={12} /> 换笔泊位
        </button>
      </div>

      <div className="grid-2">
        <ConfirmButton
          className="btn btn-danger-outline"
          disabled={!canAbort}
          title="中止当前作业并抬笔归位，需点击两次；紧急情况请用急停"
          confirmLabel="再点一次中止"
          onConfirm={() => void abortJob()}
        >
          <XCircle size={12} /> 中止作业
        </ConfirmButton>

        {machineState === 'PAPER_CHANGE' ? (
          <button
            type="button"
            className="btn btn-warn"
            onClick={() =>
              openPaperChangeModal(useMachineStore.getState().activeJobPageIndex)
            }
          >
            <FileCheck2 size={12} /> 换纸确认
          </button>
        ) : (
          <button
            type="button"
            className="btn btn-sm"
            disabled
            style={{ fontSize: 11 }}
            title="多页任务单页完成后自动弹出换纸确认窗"
          >
            <FileCheck2 size={12} /> 待换纸
          </button>
        )}
      </div>
    </div>
  );
};
