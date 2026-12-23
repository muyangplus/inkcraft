import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp, CheckCircle2, FileText, Scan, XCircle } from 'lucide-react';
import { batchRecordTitle, templatePageIndex } from '../../api/types';
import { paintStrokes } from '../../canvas/penPaint';
import { layoutPens } from '../../utils/pens';
import { PenTag } from '../common/PenTag';
import { ConfirmButton } from '../common/ConfirmButton';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { paperChangeText } from '../../utils/duplex';

/** The window opens by itself: a click meant for something else must not start the next page. */
const CONFIRM_DELAY_MS = 600;

/**
 * Multi-page Paper Change Safety Modal.
 * Intentionally CANNOT be dismissed by clicking the backdrop or pressing Esc —
 * requires explicit operator confirmation after physically replacing the sheet.
 */
export const PaperChangeModal: React.FC = () => {
  const activeModal = useViewportStore((s) => s.activeModal);
  const nextPage = useViewportStore((s) => s.paperChangeNextPage);
  const completedPage = useViewportStore((s) => s.paperChangeCompletedPage);
  const sheet = useViewportStore((s) => s.paperChangeSheet);

  const layout = useDocumentLayoutStore((s) => s.layout);
  const ensurePagePaths = useDocumentLayoutStore((s) => s.ensurePagePaths);

  const machineState = useMachineStore((s) => s.machineState);
  const confirming = useMachineStore((s) => s.busyAction === 'paperReady');
  const aligned = useMachineStore((s) => s.aligned);
  const jobPen = useMachineStore((s) => s.jobPen);
  const jobPenChange = useMachineStore((s) => s.jobPenChange);
  const confirmPaperReady = useMachineStore((s) => s.confirmPaperReady);
  const frameCheck = useMachineStore((s) => s.frameCheck);
  const setPen = useMachineStore((s) => s.setPen);
  const abortJob = useMachineStore((s) => s.abortJob);

  const thumbRef = useRef<HTMLCanvasElement>(null);
  const isOpen = activeModal === 'paper-change';
  const [readyPage, setReadyPage] = useState<number | null>(null);

  useEffect(() => {
    setReadyPage(null);
    if (!isOpen) return;
    const id = window.setTimeout(() => setReadyPage(nextPage), CONFIRM_DELAY_MS);
    return () => window.clearTimeout(id);
  }, [isOpen, nextPage]);

  useEffect(() => {
    if (!isOpen || !layout) return;
    let cancelled = false;

    void ensurePagePaths(layout.layout_id, nextPage).then((paths) => {
      if (cancelled || !paths || !thumbRef.current) return;
      const canvas = thumbRef.current;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cw = 152;
      const ch = Math.round((cw * paths.heightMm) / Math.max(1, paths.widthMm));
      canvas.width = cw * dpr;
      canvas.height = ch * dpr;
      canvas.style.width = `${cw}px`;
      canvas.style.height = `${ch}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      ctx.fillStyle = '#FAF7F0';
      ctx.fillRect(0, 0, cw, ch);

      const scale = cw / Math.max(1, paths.widthMm);
      ctx.save();
      ctx.scale(scale, scale);
      ctx.lineWidth = Math.max(0.45, 0.8 / scale);
      ctx.lineCap = 'round';
      const pens = layoutPens(layout);
      paintStrokes(ctx, paths, 0, paths.strokeCount, '#1B365D', pens.length > 0 ? pens.map((p) => p.color) : null);
      ctx.restore();
    });

    return () => {
      cancelled = true;
    };
  }, [isOpen, layout, nextPage, ensurePagePaths]);

  if (!isOpen) return null;

  const nextPen = jobPenChange ? jobPen : null;

  const pageCount = layout?.page_count ?? nextPage + 1;
  const nextRecord = batchRecordTitle(layout?.batch, nextPage);
  const multiPageForm = layout?.batch?.template_pages.some((p) => p > 0) ?? false;
  const doneStats = layout?.pages[completedPage]?.stats;
  const nextStats = layout?.pages[nextPage]?.stats;
  const text = paperChangeText(completedPage, nextPage, sheet, { penName: nextPen?.name, aligned });

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="更换纸张">
      <div className="modal-box" style={{ width: 590 }}>
        <div className="modal-head">
          <div className="modal-title" style={{ color: 'var(--state-warn)' }}>
            <FileText size={16} /> {text.title}
          </div>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {machineState === 'FRAMING' ? '正在试跑外框…' : sheet?.flip ? '等待翻面' : '等待换纸'}
          </span>
        </div>

        <div className="modal-body">
          <div style={{ display: 'grid', gridTemplateColumns: '162px 1fr', gap: 16, alignItems: 'center' }}>
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6 }}>
              <canvas
                ref={thumbRef}
                width={152}
                height={214}
                style={{
                  background: '#FAF7F0',
                  borderRadius: 4,
                  border: '1px solid var(--border-strong)',
                }}
              />
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                下一页：第 {nextPage + 1} / {pageCount} 页
              </span>
              {nextStats && (
                <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                  {nextStats.stroke_count} 笔 · 预计 {Math.round(nextStats.est_s)}s
                </span>
              )}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {nextPen && (
                <div className="pen-needed" role="status">
                  {sheet?.flip ? '翻面' : '换纸'}时请同时换上 <PenTag pen={nextPen} /> 笔
                </div>
              )}
              <div
                style={{
                  background: 'var(--bg-card)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 7,
                  padding: 11,
                  fontSize: 12,
                  lineHeight: 1.6,
                }}
              >
                <div>
                  写字机已自动<strong>抬笔并回停靠位</strong>。
                  {doneStats && (
                    <span className="mono" style={{ color: 'var(--text-muted)', marginLeft: 6 }}>
                      (本页实绘 {(doneStats.draw_mm / 1000).toFixed(2)}m)
                    </span>
                  )}
                </div>
                {nextRecord && (
                  <div style={{ marginTop: 6 }}>
                    接下来写<strong>{nextRecord}</strong>
                    {multiPageForm && sheet?.side !== 'back' && `，请放原稿第 ${templatePageIndex(layout, nextPage) + 1} 页对应的纸`}
                  </div>
                )}
                <div style={{ color: 'var(--text-secondary)', marginTop: 6 }}>
                  {text.steps.map((step, i) => (
                    <div key={step}>
                      {i + 1}. {step}
                    </div>
                  ))}
                  {text.note && (
                    <div style={{ marginTop: 6, color: 'var(--text-primary)' }}>{text.note}</div>
                  )}
                </div>
              </div>

              <div className="row-gap">
                <button
                  className="btn btn-sm"
                  disabled={!layout || machineState === 'FRAMING'}
                  onClick={() => {
                    if (layout) void frameCheck(layout.layout_id, nextPage);
                  }}
                >
                  <Scan size={12} /> 试跑第 {nextPage + 1} 页外框
                </button>
                <button className="btn btn-sm" onClick={() => void setPen('up')}>
                  <ArrowUp size={12} /> 确认抬笔避让
                </button>
              </div>
            </div>
          </div>
        </div>

        <div className="modal-foot" style={{ justifyContent: 'space-between' }}>
          <ConfirmButton
            className="btn btn-danger-outline"
            confirmLabel="再点一次，中止剩余页面"
            onConfirm={() => void abortJob()}
          >
            <XCircle size={13} /> 中止剩余页面
          </ConfirmButton>
          <button
            className="btn btn-primary"
            disabled={confirming || readyPage !== nextPage || machineState === 'FRAMING'}
            onClick={() => void confirmPaperReady(nextPage)}
          >
            <CheckCircle2 size={14} /> {text.confirm}
          </button>
        </div>
      </div>
    </div>
  );
};
