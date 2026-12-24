import React, { useCallback, useEffect, useState } from 'react';
import { FileCheck2, ListOrdered, ListPlus, Pause, PenLine, PenTool, Play, Scan, X, XCircle } from 'lucide-react';
import { batchRecordTitle, type JobProgressData } from '../../api/types';
import { telemetryBus } from '../../stores/telemetryBus';
import { useBatchStore } from '../../stores/useBatchStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useQueueStore } from '../../stores/useQueueStore';
import { usePageSelection, useSelectionStore } from '../../stores/useSelectionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { duplexOrder, duplexSummary, isBackPage } from '../../utils/duplex';
import { JOB_STATE_LABEL, MACHINE_STATE_LABEL, isJobLockedState, machineStateLabel } from '../../utils/machineLabels';
import { hasNibOffsets, layoutPens, pagePenOrder } from '../../utils/pens';
import { findStartIssues, isOutsideWorkspace } from '../../utils/preflight';
import { showMachinePanel } from '../../utils/showMachinePanel';
import { PenTag } from '../common/PenTag';
import { ConfirmButton } from '../common/ConfirmButton';
import { StartCheck } from './StartCheck';

function formatDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function toMetres(mm: number): string {
  return `${(mm / 1000).toFixed(2)}m`;
}

// The preview moves on every frame, so only these two follow it, not the whole dock
const PreviewStrokes: React.FC<{ total: number }> = ({ total }) => {
  const shown = useViewportStore((s) => Math.round(s.playbackProgress * total));
  return (
    <>
      {shown}/{total}
    </>
  );
};

const PreviewSlider: React.FC = () => {
  const value = useViewportStore((s) => Math.round(s.playbackProgress * 1000));
  return (
    <input
      type="range"
      aria-label="预演进度"
      min={0}
      max={1000}
      value={value}
      style={{ '--fill': `${value / 10}%` } as React.CSSProperties}
      onChange={(e) => {
        const { setIsPlayingPreview, setPlaybackProgress } = useViewportStore.getState();
        setIsPlayingPreview(false);
        setPlaybackProgress(Number(e.target.value) / 1000);
      }}
    />
  );
};

/**
 * Always-visible control strip: stroke preview and job start while idle, and
 * pause / pen change / abort with live progress while a job is running.
 */
export const RunDock: React.FC = () => {
  const layout = useDocumentLayoutStore((s) => s.layout);
  const currentPageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const activePagePaths = useDocumentLayoutStore((s) => s.activePagePaths);
  const composing = useDocumentLayoutStore((s) => s.composing);

  const selection = usePageSelection();
  const clearSelection = useSelectionStore((s) => s.clear);
  const queued = useQueueStore((s) => s.items.filter((i) => i.status === 'waiting').length);
  const queueSize = useQueueStore((s) => s.items.length);
  const queueBusy = useQueueStore((s) => s.busy);
  const addToQueue = useQueueStore((s) => s.add);

  const listName = useBatchStore((s) => s.input?.source_name);

  const jobState = useMachineStore((s) => s.jobState);
  const machineState = useMachineStore((s) => s.machineState);
  const activeJobId = useMachineStore((s) => s.activeJobId);
  const framingKind = useMachineStore((s) => s.framingKind);
  const workZero = useMachineStore((s) => s.workZero);
  const jobPen = useMachineStore((s) => s.jobPen);
  const aligned = useMachineStore((s) => s.aligned);
  const busyAction = useMachineStore((s) => s.busyAction);
  const profiles = useMachineStore((s) => s.profiles);
  const activeProfileId = useMachineStore((s) => s.activeProfileId);

  const frameCheck = useMachineStore((s) => s.frameCheck);
  const startJob = useMachineStore((s) => s.startJob);
  const pauseJob = useMachineStore((s) => s.pauseJob);
  const resumeJob = useMachineStore((s) => s.resumeJob);
  const enterPenChange = useMachineStore((s) => s.enterPenChange);
  const abortJob = useMachineStore((s) => s.abortJob);

  const isPlayingPreview = useViewportStore((s) => s.isPlayingPreview);
  const playbackSpeed = useViewportStore((s) => s.playbackSpeed);
  const setPlaybackProgress = useViewportStore((s) => s.setPlaybackProgress);
  const setIsPlayingPreview = useViewportStore((s) => s.setIsPlayingPreview);
  const setPlaybackSpeed = useViewportStore((s) => s.setPlaybackSpeed);
  const machinePanelOpen = useViewportStore((s) => s.machinePanelOpen);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const pushToast = useViewportStore((s) => s.pushToast);
  const openModal = useViewportStore((s) => s.openModal);

  const writeScope = useViewportStore((s) => s.writeScope);
  const setWriteScope = useViewportStore((s) => s.setWriteScope);
  const duplex = useViewportStore((s) => s.duplex);
  const setDuplex = useViewportStore((s) => s.setDuplex);
  const [liveProgress, setLiveProgress] = useState<JobProgressData | null>(
    () => telemetryBus.latestProgress,
  );

  const [checkOpen, setCheckOpen] = useState(false);
  const closeCheck = useCallback(() => setCheckOpen(false), []);

  const isLiveJob = isJobLockedState(machineState);

  // The list is about this moment: never let it come back by itself after a job or a lost connection
  useEffect(() => {
    if (machineState !== 'IDLE') setCheckOpen(false);
  }, [machineState]);

  const profile =
    profiles.find((p) => p.profile_id === activeProfileId) ??
    useMachineStore.getState().getActiveProfile();

  const pageCount = layout?.page_count ?? 0;
  const currentPageSummary = layout?.pages[currentPageIndex];
  const pageStats = currentPageSummary?.stats;
  const pageStrokes = activePagePaths?.strokeCount ?? pageStats?.stroke_count ?? 0;
  const strokeCount = selection ? (selection.paths?.strokeCount ?? 0) : pageStrokes;
  // Only the whole page was measured; strokes of a page are much alike
  const share = pageStrokes > 0 ? strokeCount / pageStrokes : 0;
  const stats = pageStats && {
    est_s: pageStats.est_s * share,
    draw_mm: pageStats.draw_mm * share,
    travel_mm: pageStats.travel_mm * share,
  };
  const bbox = selection?.paths?.bbox ?? activePagePaths?.bbox ?? currentPageSummary?.bbox ?? [0, 0, 0, 0];

  const isOutOfBounds = isOutsideWorkspace(bbox, profile.workspace_mm);

  // The steps changed: the old zero names another place. Auto-zeroing sets a new one anyway.
  const zeroStale = workZero === 'stale';

  const canFrame =
    !zeroStale &&
    (machineState === 'IDLE' || machineState === 'PAPER_CHANGE') &&
    Boolean(layout) &&
    strokeCount > 0 &&
    !isOutOfBounds;

  const hasMorePages = currentPageIndex + 1 < pageCount;
  const pagesToWrite =
    selection || writeScope === 'page' || !hasMorePages
      ? [currentPageIndex]
      : Array.from({ length: pageCount - currentPageIndex }, (_, i) => currentPageIndex + i);
  const canDuplex = pagesToWrite.length > 1;
  const useDuplex = canDuplex && duplex;

  const canStart =
    machineState === 'IDLE' &&
    !composing && // the canvas still shows the layout from before the last change
    Boolean(layout) &&
    pageCount > 0 &&
    strokeCount > 0 &&
    !isOutOfBounds &&
    (!zeroStale || profile.auto_zero_on_start);

  const canPause = machineState === 'RUNNING' && Boolean(activeJobId);
  const isResumable = machineState === 'PAUSED';
  const canResume = isResumable && Boolean(activeJobId);
  const canPenChange = machineState === 'PAUSED' && Boolean(activeJobId);
  const canAbort = isLiveJob && Boolean(activeJobId);

  // Tell the operator what is missing instead of only greying the button out
  const noContent = !layout || strokeCount === 0;
  const blockReason =
    machineState === 'DISCONNECTED'
      ? noContent
        ? '先选好要写的内容，再连接写字机'
        : '写字机还没有连接'
      : machineState === 'CONNECTING'
        ? '正在连接写字机…'
        : machineState === 'ERROR'
          ? '通信出错，请检查串口后重新连接'
          : machineState === 'ALARM' || machineState === 'ESTOPPED'
            ? '写字机已锁定，排查后解锁并重新设 0 点'
            : machineState === 'FRAMING'
              ? framingKind === 'size_lines'
                ? '正在画标准线段…'
                : framingKind === 'pen_trial'
                  ? '正在画试写网格…'
                  : framingKind === 'nib_offsets'
                    ? '正在画笔尖偏移刻度…'
                    : framingKind === 'brush_trial'
                      ? '正在试写笔锋…'
                  : '正在沿外框试跑…'
              : machineState === 'JOGGING'
                ? '正在移动…'
                : noContent
                  ? '这一页还没有可书写的内容'
                  : isOutOfBounds
                    ? `内容超出写字机幅面 ${profile.workspace_mm.x}×${profile.workspace_mm.y} mm`
                    : zeroStale
                      ? '固件步数已改变，请重新「设为 0 点」'
                      : null;
  // Where to go to remove the obstacle
  const locked = machineState === 'ALARM' || machineState === 'ESTOPPED';
  const offline = machineState === 'DISCONNECTED' || machineState === 'ERROR';
  const nextStep =
    noContent && (machineState === 'DISCONNECTED' || machineState === 'IDLE')
      ? { label: '去选文稿', run: () => setLeftTab('document') }
      : offline
        ? { label: '去连接', run: showMachinePanel }
        : (locked || (machineState === 'IDLE' && zeroStale && !isOutOfBounds)) && !machinePanelOpen
          ? { label: '打开写字机面板', run: showMachinePanel }
          : machineState === 'IDLE' && isOutOfBounds
            ? { label: '去调整纸张', run: () => setLeftTab('paper') }
            : null;

  // Live progress arrives at 5 Hz
  useEffect(() => {
    if (!isLiveJob) {
      setLiveProgress(null);
      return;
    }
    setLiveProgress(telemetryBus.latestProgress);
    return telemetryBus.subscribeProgress((prog) => {
      setLiveProgress(prog);
    });
  }, [isLiveJob]);

  // Animate the stroke preview while idle
  useEffect(() => {
    if (!isPlayingPreview || isLiveJob) return;
    let lastTs = performance.now();
    let rafId = 0;

    const step = (now: number) => {
      const dt = Math.min(0.1, (now - lastTs) / 1000);
      lastTs = now;
      const cur = useViewportStore.getState().playbackProgress;
      const speed = useViewportStore.getState().playbackSpeed;
      const durationSec = Math.max(4, (stats?.est_s || 24) / speed);
      const next = cur >= 1 ? 0 : cur + dt / durationSec;
      if (next >= 1) {
        setPlaybackProgress(1);
        setIsPlayingPreview(false);
        return;
      }
      setPlaybackProgress(next);
      rafId = requestAnimationFrame(step);
    };

    if (useViewportStore.getState().playbackProgress >= 0.999) {
      setPlaybackProgress(0);
    }
    rafId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafId);
  }, [isPlayingPreview, isLiveJob, stats?.est_s, setPlaybackProgress, setIsPlayingPreview]);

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
    void frameCheck(layout.layout_id, currentPageIndex, selection?.strokes);
  };

  const startIssues = layout
    ? findStartIssues({
        layout,
        pageIndices: pagesToWrite,
        workspace: profile.workspace_mm,
        workZero,
        autoZero: profile.auto_zero_on_start,
        duplex: useDuplex,
        aligned,
        listName,
        selectionBbox: selection ? bbox : undefined,
      })
    : [];
  const duplexIssue = startIssues.find((i) => i.id === 'duplex-aligned' || i.id === 'duplex-batch');

  const handleStart = () => {
    if (!layout) return;
    if (strokeCount === 0) {
      pushToast('当前页无有效书写笔画（可能套打块已全部禁用）', 'warn');
      return;
    }
    if (startIssues.length > 0 && !checkOpen) {
      setCheckOpen(true);
      return;
    }
    setCheckOpen(false);
    void startJob(layout.layout_id, pagesToWrite, currentPageIndex, useDuplex, selection?.strokes);
  };

  const canQueue = Boolean(layout) && !composing && strokeCount > 0 && !isOutOfBounds && !queueBusy;
  const handleQueue = () => {
    if (!layout) return;
    // The zero point and the alignment are settled when its turn comes
    const obstacle = startIssues.find((i) => i.blocking || i.id === 'list-left-out');
    if (obstacle) {
      pushToast(`没有加入队列：${obstacle.text}`, 'warn');
      return;
    }
    void addToQueue(layout.layout_id, pagesToWrite, useDuplex);
  };

  const isMultiPage = pageCount > 1;
  const liveRecord = batchRecordTitle(layout?.batch, liveProgress?.page_index ?? currentPageIndex);
  const shownRecord = batchRecordTitle(layout?.batch, currentPageIndex);
  // Writing both sides from an even page on starts with a later page, maybe with another pen.
  const firstPage = useDuplex ? duplexOrder(pagesToWrite)[0] : currentPageIndex;
  const penOrder = pagePenOrder(layout, firstPage, selection?.paths);
  // Nib offsets count from the pen that set the zero, which is taken to be the first one.
  const zeroWithFirstPen =
    !(selection && workZero === 'set') && hasNibOffsets(profile, layoutPens(layout));
  const pct = Math.max(0, Math.min(100, liveProgress?.pct ?? 0));

  // The live controls sit on the left and the start button on the right, so a click
  // aimed at "pause" just as a job ends can never land on "start".
  if (isLiveJob) {
    return (
      <footer className="run-dock is-live" aria-label="书写控制">
        <div className="dock-actions">
          {machineState === 'PEN_CHANGE' ? (
            // The machine stops for a pen by itself: a click aimed at "pause" in that moment must
            // not go on writing with the old pen. Only the pen-change dialog confirms the pen.
            <button
              type="button"
              className="btn btn-lg"
              disabled
              title="换好笔后，在上方的换笔窗口中确认"
            >
              <PenLine size={15} /> 等待换笔
            </button>
          ) : isResumable ? (
            <button
              type="button"
              className="btn btn-lg btn-primary"
              disabled={!canResume}
              title="从停下的位置接着写 (Shift+Space)"
              onClick={() => void resumeJob()}
            >
              <Play size={15} /> 续写
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-lg btn-warn"
              disabled={!canPause}
              title="减速停下并抬笔 (Shift+Space)"
              onClick={() => void pauseJob()}
            >
              <Pause size={15} /> {machineState === 'HOLDING' ? '减速中…' : '暂停'}
            </button>
          )}

          {machineState === 'PAPER_CHANGE' ? (
            <>
              <button
                type="button"
                className="btn btn-lg btn-primary"
                onClick={() => openModal('paper-change')}
              >
                <FileCheck2 size={15} /> 换纸确认
              </button>
              <button
                type="button"
                className="btn btn-lg"
                disabled={!canFrame || busyAction === 'frame'}
                title="抬笔沿当前页外框走一圈"
                onClick={handleFrame}
              >
                <Scan size={15} /> 外框试跑
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn btn-lg"
              disabled={!canPenChange}
              title={canPenChange ? '记下断点，抬笔移到换笔位置' : '请先暂停，停稳后再换笔'}
              onClick={() => void enterPenChange()}
            >
              <PenLine size={15} /> 换笔
            </button>
          )}

          <ConfirmButton
            className="btn btn-lg btn-danger-outline"
            disabled={!canAbort}
            title="中止当前作业并抬笔归位，需点击两次；紧急情况请用急停"
            confirmLabel="再点一次中止"
            onConfirm={() => void abortJob()}
          >
            <XCircle size={15} /> 中止
          </ConfirmButton>
        </div>

        <div className="dock-track">
          <div className="dock-stats mono">
            <span className={`dock-state ${machineState === 'RUNNING' ? '' : 'is-waiting'}`}>
              {machineState === 'HOLDING'
                ? MACHINE_STATE_LABEL.HOLDING
                : JOB_STATE_LABEL[jobState ?? 'STREAMING']}
            </span>
            {jobPen && <PenTag pen={jobPen} />}
            {isMultiPage && (
              <span>
                第 <strong>{(liveProgress?.page_index ?? currentPageIndex) + 1}</strong>/{pageCount} 页
                {liveProgress?.duplex && (isBackPage(liveProgress.page_index) ? ' · 背面' : ' · 正面')}
              </span>
            )}
            {liveRecord && <span className="dock-record">{liveRecord}</span>}
            <span>
              笔画{' '}
              <strong>
                {liveProgress ? `${liveProgress.stroke_index}/${liveProgress.stroke_total}` : '—'}
              </strong>
            </span>
            <span className="dock-stat-extra">
              实绘 <strong>{liveProgress ? toMetres(liveProgress.draw_mm) : '—'}</strong>
            </span>
            <span className="dock-stat-extra">
              空移 <strong>{liveProgress ? toMetres(liveProgress.travel_mm) : '—'}</strong>
            </span>
          </div>
          <div
            className="bar-track dock-progress"
            role="progressbar"
            aria-label="书写进度"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(pct)}
          >
            <div className="bar-fill is-live" style={{ transform: `translateX(${pct - 100}%)` }} />
          </div>
        </div>

        <div className="dock-eta mono">
          {queued > 0 && (
            <button type="button" className="link-btn" onClick={() => openModal('queue')}>
              队列还有 {queued} 份
            </button>
          )}
          <span>剩余</span>
          <strong>{liveProgress ? formatDuration(liveProgress.eta_s) : '--:--'}</strong>
        </div>
      </footer>
    );
  }

  return (
    <footer className="run-dock" aria-label="书写控制">
      <div className="dock-actions">
        <button
          type="button"
          className="btn btn-lg btn-icon"
          disabled={strokeCount === 0}
          aria-label={isPlayingPreview ? '暂停预演' : '预演落笔顺序'}
          title="在画布上预演落笔顺序，写字机不会动 (K)"
          onClick={() => setIsPlayingPreview(!isPlayingPreview)}
        >
          {isPlayingPreview ? <Pause size={16} /> : <Play size={16} />}
        </button>
        <select
          className="mono dock-speed"
          aria-label="预演速度"
          value={playbackSpeed}
          onChange={(e) => setPlaybackSpeed(Number(e.target.value) as 1 | 4 | 16)}
        >
          <option value={1}>1×</option>
          <option value={4}>4×</option>
          <option value={16}>16×</option>
        </select>
      </div>

      <div className="dock-track">
        <div className="dock-stats mono">
          <span className="dock-state is-preview">预演</span>
          {shownRecord && <span className="dock-record">{shownRecord}</span>}
          <span>
            笔画{' '}
            <strong>
              <PreviewStrokes total={strokeCount} />
            </strong>
          </span>
          <span className="dock-stat-extra">
            实绘 <strong>{toMetres(stats?.draw_mm ?? 0)}</strong>
          </span>
          <span className="dock-stat-extra">
            空移 <strong>{toMetres(stats?.travel_mm ?? 0)}</strong>
          </span>
          <span>
            {selection ? '选中部分约' : '本页约'} <strong>{formatDuration(stats?.est_s ?? 0)}</strong>
          </span>
        </div>
        <PreviewSlider />
      </div>

      <div className="dock-start">
        {checkOpen && machineState === 'IDLE' && (
          <StartCheck
            issues={startIssues}
            zeroesHere={profile.auto_zero_on_start && !(selection && workZero === 'set')}
            canStart={canStart && busyAction !== 'startJob'}
            onStart={handleStart}
            onClose={closeCheck}
          />
        )}

        {blockReason && (
          <div className={`dock-hint ${isOutOfBounds ? 'is-danger' : ''}`} role="status">
            <span>{blockReason}</span>
            {nextStep && (
              <button type="button" className="link-btn" onClick={nextStep.run}>
                {nextStep.label}
              </button>
            )}
          </div>
        )}

        {penOrder.length > 0 && (
          <div className="dock-hint dock-pens">
            <span>
              先装 <PenTag pen={penOrder[0]} /> 笔{zeroWithFirstPen && '，并用它设 0 点'}
            </span>
            {penOrder.length > 1 && <span>{firstPage === currentPageIndex ? '本页' : `第 ${firstPage + 1} 页`}顺序：{penOrder.map((p) => p.name).join(' → ')}</span>}
          </div>
        )}

        {!blockReason && useDuplex && !(checkOpen && duplexIssue) && (
          <div className="dock-hint">
            <span>{duplexIssue?.text ?? duplexSummary(duplexOrder(pagesToWrite))}</span>
          </div>
        )}

        {canDuplex && (
          <label
            className="dock-duplex"
            title="先写完全部奇数页（正面），把整叠纸翻面放回，再写偶数页（背面）"
          >
            <input type="checkbox" checked={duplex} onChange={(e) => setDuplex(e.target.checked)} />
            双面
          </label>
        )}

        {selection && (
          <span className="dock-selection" title="只写画布上选中的部分，纸要放在原来的位置">
            只写选中的 {strokeCount} 笔
            <button type="button" className="icon-btn" aria-label="取消选中，写整页" title="取消选中，写整页" onClick={clearSelection}>
              <X size={14} />
            </button>
          </span>
        )}

        {isMultiPage && !selection && (
          <select
            className="dock-scope"
            aria-label="书写范围"
            title="连写时每写完一页会停下等待换纸"
            value={hasMorePages ? writeScope : 'page'}
            onChange={(e) => setWriteScope(e.target.value as 'page' | 'all')}
          >
            <option value="page">只写第 {currentPageIndex + 1} 页</option>
            {hasMorePages && (
              <option value="all">
                第 {currentPageIndex + 1}–{pageCount} 页
              </option>
            )}
          </select>
        )}

        <button
          type="button"
          className="btn btn-lg"
          disabled={!canFrame || busyAction === 'frame'}
          title={
            isOutOfBounds
              ? '外框超出写字机幅面，已拦截'
              : machineState === 'IDLE'
                ? `抬笔沿${selection ? '选中部分的' : '当前页'}外框走一圈，确认纸张位置`
                : `当前状态（${machineStateLabel(machineState, framingKind)}）不能试跑外框`
          }
          onClick={handleFrame}
        >
          <Scan size={15} /> 外框试跑
        </button>

        {!selection && (
          <button
            type="button"
            className="btn btn-lg btn-icon"
            disabled={!canQueue}
            aria-label="加入队列"
            title="把这一份加入书写队列，与其他文稿按顺序写"
            onClick={handleQueue}
          >
            <ListPlus size={16} />
          </button>
        )}
        {queueSize > 0 && (
          <button
            type="button"
            className="btn btn-lg"
            title="查看书写队列，开始写下一份 (Alt+5)"
            onClick={() => openModal('queue')}
          >
            <ListOrdered size={15} /> 队列 {queued}
          </button>
        )}

        <button
          type="button"
          className="btn btn-lg btn-primary dock-start-btn"
          disabled={!canStart || busyAction === 'startJob'}
          title={
            machineState !== 'IDLE'
              ? `写字机就绪后才能开始书写（当前：${machineStateLabel(machineState, framingKind)}）`
              : isOutOfBounds
                ? '内容超出写字机幅面'
                : profile.auto_zero_on_start
                  ? '让写字机开始书写，以笔尖现在的位置为 0 点'
                  : '让写字机开始书写'
          }
          aria-expanded={checkOpen}
          onClick={checkOpen ? closeCheck : handleStart}
        >
          <PenTool size={15} /> 开始书写
        </button>
      </div>
    </footer>
  );
};
