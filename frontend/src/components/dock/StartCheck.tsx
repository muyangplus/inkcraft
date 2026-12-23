import React, { useEffect, useRef } from 'react';
import { AlertTriangle, CheckCircle2, PenTool, X } from 'lucide-react';
import { useAlignmentStore } from '../../stores/useAlignmentStore';
import { useBatchStore } from '../../stores/useBatchStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import type { StartIssue } from '../../utils/preflight';
import { showMachinePanel } from '../../utils/showMachinePanel';
import { ConfirmButton } from '../common/ConfirmButton';

interface StartCheckProps {
  issues: StartIssue[];
  /** The job takes the place where the pen is now as its zero point. */
  zeroesHere: boolean;
  canStart: boolean;
  onStart: () => void;
  onClose: () => void;
}

/**
 * What to settle before writing, shown above the start button. Fixing something here keeps it open,
 * so the list empties while the user works through it.
 */
export const StartCheck: React.FC<StartCheckProps> = ({
  issues,
  zeroesHere,
  canStart,
  onStart,
  onClose,
}) => {
  const ref = useRef<HTMLDivElement>(null);
  const zeroXY = useMachineStore((s) => s.zeroXY);
  const busy = useMachineStore((s) => s.busyAction !== null);
  // Zeroing where the pen happens to be would shift the rest of an interrupted page
  const recoverable = useMachineStore((s) => s.recoverableJob !== null);
  const openModal = useViewportStore((s) => s.openModal);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const setDuplex = useViewportStore((s) => s.setDuplex);
  const clearAlignment = useAlignmentStore((s) => s.clear);
  const focusMissingGlyph = useDocumentLayoutStore((s) => s.focusMissingGlyph);
  const setCurrentPageIndex = useDocumentLayoutStore((s) => s.setCurrentPageIndex);

  useEffect(() => {
    ref.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const leave = (go: () => void) => () => {
    onClose();
    go();
  };

  const showMissing = (pageIndex: number) => {
    const first = useDocumentLayoutStore.getState().layout?.pages[pageIndex]?.missing_glyphs?.[0];
    if (first) void focusMissingGlyph(first);
  };

  const actions = (issue: StartIssue): Array<{ label: string; run: () => void; confirmLabel?: string }> => {
    switch (issue.id) {
      case 'duplex-aligned':
        return [
          { label: '取消双面', run: () => setDuplex(false) },
          { label: '清除对位', confirmLabel: '再点一次清除对位', run: () => void clearAlignment() },
        ];
      case 'duplex-batch':
        return [{ label: '取消双面', run: () => setDuplex(false) }];
      case 'list-left-out':
        return [
          { label: '去重新生成', run: leave(() => setLeftTab('form')) },
          { label: '不用名单了', run: () => useBatchStore.getState().forget() },
        ];
      case 'out-of-bounds':
        return [
          {
            label: '去调整纸张',
            run: leave(() => {
              void setCurrentPageIndex(issue.pageIndex ?? 0);
              setLeftTab('paper');
            }),
          },
        ];
      case 'missing-glyphs':
        return [
          { label: '看第一处', run: leave(() => showMissing(issue.pageIndex ?? 0)) },
          { label: '自动补字', run: leave(() => openModal('font-autofill')) },
        ];
      case 'no-zero':
        return [
          { label: '去移动笔尖', run: leave(showMachinePanel) },
          ...(recoverable
            ? []
            : [{ label: '笔尖已对准纸角，设为 0 点', run: () => void zeroXY() }]),
        ];
    }
  };

  const blocked = issues.some((i) => i.blocking);
  return (
    <div ref={ref} className="start-check" role="dialog" aria-label="开始前请确认" tabIndex={-1}>
      <div className="row-between">
        <strong>{issues.length > 0 ? '开始前请确认' : '都处理好了'}</strong>
        <button type="button" className="icon-btn" aria-label="先不写" title="先不写" onClick={onClose}>
          <X size={15} />
        </button>
      </div>
      {issues.length === 0 ? (
        <p className="start-check-ok">
          <CheckCircle2 size={15} /> 可以开始书写了。
        </p>
      ) : (
        <ul>
          {issues.map((issue) => (
            <li key={issue.id} className={issue.blocking ? 'is-blocking' : undefined}>
              <AlertTriangle size={15} />
              <div>
                <span>{issue.text}</span>
                <div className="start-check-actions">
                  {actions(issue).map((a) =>
                    a.confirmLabel ? (
                      <ConfirmButton
                        key={a.label}
                        className="link-btn"
                        disabled={busy}
                        confirmLabel={a.confirmLabel}
                        onConfirm={a.run}
                      >
                        {a.label}
                      </ConfirmButton>
                    ) : (
                      <button key={a.label} type="button" className="link-btn" disabled={busy} onClick={a.run}>
                        {a.label}
                      </button>
                    ),
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {zeroesHere && (
        <p className="start-check-note">会以笔尖现在的位置为 0 点，请先把笔尖移到纸角。</p>
      )}
      <button
        type="button"
        className={`btn ${issues.length === 0 ? 'btn-primary' : ''}`}
        disabled={!canStart || blocked || busy}
        onClick={onStart}
      >
        <PenTool size={14} /> {issues.length === 0 ? '开始书写' : blocked ? '处理后才能开始' : '就这样开始书写'}
      </button>
    </div>
  );
};
