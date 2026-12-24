import React, { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, ListOrdered, PenTool, RotateCcw, Scan, Trash2, X } from 'lucide-react';
import type { QueueItem } from '../../api/types';
import { useMachineStore } from '../../stores/useMachineStore';
import { firstPageOf, useQueueStore } from '../../stores/useQueueStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { formatPageList } from '../../utils/jobHistory';
import { isJobLockedState } from '../../utils/machineLabels';
import { ConfirmButton } from '../common/ConfirmButton';
import { PenTag } from '../common/PenTag';

/** The window opens by itself: a click meant for something else must not start the next document. */
const CONFIRM_DELAY_MS = 600;

const STATUS: Record<QueueItem['status'], { label: string; tone: string }> = {
  waiting: { label: '待写', tone: 'unfinished' },
  active: { label: '书写中', tone: 'active' },
  done: { label: '已写完', tone: 'completed' },
  stopped: { label: '没写完', tone: 'unfinished' },
};

const nameOf = (item: QueueItem) => item.document_name ?? '未命名文稿';

const QueueRow: React.FC<{ item: QueueItem; number: number; first: boolean; last: boolean }> = ({
  item,
  number,
  first,
  last,
}) => {
  const busy = useQueueStore((s) => s.busy);
  const { move, remove, writeAgain } = useQueueStore.getState();
  const { label, tone } = STATUS[item.status];
  const facts = [
    `第 ${formatPageList(item.page_indices)} 页`,
    item.duplex ? '双面' : null,
    item.missing_count > 0 ? `${item.missing_count} 处缺字会留空` : null,
    item.status === 'stopped' ? '可在写字机面板从断点续写' : null,
  ].filter(Boolean);
  return (
    <li className="history-row">
      <span className="history-time mono">{number}</span>
      <div className="history-main">
        <div className="history-title">
          <strong>{nameOf(item)}</strong>
          <span className={`history-status is-${tone}`}>{label}</span>
        </div>
        <div className="history-facts">{facts.join(' · ')}</div>
        {item.blocker && <div className="history-facts">{item.blocker}</div>}
      </div>
      <div className="row-gap">
        {item.status === 'waiting' && !(first && last) && (
          <>
            <button
              type="button"
              className="icon-btn"
              aria-label={`上移第 ${number} 份`}
              title="上移"
              disabled={busy || first}
              onClick={() => void move(item.item_id, -1)}
            >
              <ArrowUp size={15} />
            </button>
            <button
              type="button"
              className="icon-btn"
              aria-label={`下移第 ${number} 份`}
              title="下移"
              disabled={busy || last}
              onClick={() => void move(item.item_id, 1)}
            >
              <ArrowDown size={15} />
            </button>
          </>
        )}
        {(item.status === 'done' || item.status === 'stopped') && (
          <button
            type="button"
            className="btn btn-sm"
            title="重新排队，从头再写一份"
            aria-label={`再写一次第 ${number} 份`}
            disabled={busy}
            onClick={() => void writeAgain(item.item_id)}
          >
            <RotateCcw size={13} /> 再写一次
          </button>
        )}
        {item.status !== 'active' && (
          <button
            type="button"
            className="icon-btn"
            aria-label={`移除第 ${number} 份`}
            title="移出队列，不影响文稿"
            disabled={busy}
            onClick={() => void remove(item.item_id)}
          >
            <Trash2 size={15} />
          </button>
        )}
      </div>
    </li>
  );
};

/** Asks for the next sheet and starts the next document; the machine never goes on by itself. */
const NextUp: React.FC<{ item: QueueItem; begun: boolean; afterStopped: boolean }> = ({
  item,
  begun,
  afterStopped,
}) => {
  const machineState = useMachineStore((s) => s.machineState);
  const machineBusy = useMachineStore((s) => s.busyAction !== null);
  const workZero = useMachineStore((s) => s.workZero);
  const recoverable = useMachineStore((s) => s.recoverableJob !== null);
  const autoZero = useMachineStore((s) => s.getActiveProfile().auto_zero_on_start);
  const frameCheck = useMachineStore((s) => s.frameCheck);
  const zeroXY = useMachineStore((s) => s.zeroXY);
  const { busy, keepsZero, start } = useQueueStore();

  const [readyFor, setReadyFor] = useState<string | null>(null);
  useEffect(() => {
    setReadyFor(null);
    const id = window.setTimeout(() => setReadyFor(item.item_id), CONFIRM_DELAY_MS);
    return () => window.clearTimeout(id);
  }, [item.item_id]);

  const zeroesHere = autoZero && !keepsZero;
  const blocked =
    item.blocker ??
    (machineState === 'FRAMING'
      ? '正在试跑外框…'
      : machineState !== 'IDLE'
        ? '写字机就绪后才能开始'
        : workZero === 'stale' && !zeroesHere
          ? '固件步数已改变，请重新「设为 0 点」'
          : null);
  const idle = machineState === 'IDLE' && !machineBusy && !busy;

  return (
    <section className="queue-next" aria-label="下一份">
      <strong>
        {begun ? '换纸后写下一份' : '第一份'}：{nameOf(item)}
      </strong>
      <ol>
        <li>{begun ? '取出写好的纸，' : ''}放好第 {firstPageOf(item) + 1} 页的空白纸，压紧边角</li>
        {item.first_pen && (
          <li>
            装上 <PenTag pen={item.first_pen} /> 笔
          </li>
        )}
        <li>
          {zeroesHere
            ? '把笔尖移到纸角：开始时会以笔尖现在的位置为 0 点'
            : workZero === 'unknown'
              ? '还没有设 0 点：请把笔尖移到纸角并设为 0 点'
              : begun
                ? '沿用现在的 0 点，纸要放在和上一份相同的位置'
                : '沿用现在的 0 点'}
        </li>
      </ol>
      {afterStopped && recoverable && (
        <div className="calibration-warn">有一份没写完。开始下一份后，就不能再从断点续写它了。</div>
      )}
      {blocked && <div className="history-facts">{blocked}</div>}
      <div className="row-gap">
        <button
          type="button"
          className="btn"
          disabled={!idle || item.blocker !== null || workZero === 'stale'}
          title="抬笔沿这一页的外框走一圈，确认纸张位置"
          onClick={() => void frameCheck(item.layout_id, firstPageOf(item))}
        >
          <Scan size={14} /> 外框试跑
        </button>
        {workZero !== 'set' && !zeroesHere && (
          // Zeroing where the pen happens to be would shift the rest of an interrupted page
          <button type="button" className="btn" disabled={!idle || recoverable} onClick={() => void zeroXY()}>
            笔尖已对准纸角，设为 0 点
          </button>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={!idle || blocked !== null || readyFor !== item.item_id}
          onClick={() => void start(item.item_id)}
        >
          <PenTool size={14} /> 纸已放好，开始写
        </button>
      </div>
    </section>
  );
};

/** Documents to write one after another, with a stop for the paper in between. */
export const QueueModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'queue');
  const openModal = useViewportStore((s) => s.openModal);
  const writing = useMachineStore((s) => s.activeJobId !== null || isJobLockedState(s.machineState));
  const items = useQueueStore((s) => s.items);
  const nextItemId = useQueueStore((s) => s.nextItemId);
  const busy = useQueueStore((s) => s.busy);
  const sync = useQueueStore((s) => s.sync);
  const clearWritten = useQueueStore((s) => s.clearWritten);

  useEffect(() => {
    if (isOpen) void sync();
  }, [isOpen, sync]);

  if (!isOpen) return null;

  const next = items.find((i) => i.item_id === nextItemId);
  const waiting = items.filter((i) => i.status === 'waiting');
  const close = () => openModal(null);

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="书写队列" onClick={close}>
      <div className="modal-box history-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <ListOrdered size={15} />
            书写队列
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={close}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          {items.length === 0 && (
            <div className="history-note">
              队列是空的。打开一份文稿，在底部点「加入队列」，再换下一份；它们会按顺序写，每份之间停下等你换纸。
            </div>
          )}
          {next && !writing && (
            <NextUp
              item={next}
              begun={items.some((i) => i.status !== 'waiting')}
              afterStopped={items.some((i) => i.status === 'stopped')}
            />
          )}
          {items.length > 0 && (
            <ul className="queue-list">
              {items.map((item, i) => (
                <QueueRow
                  key={item.item_id}
                  item={item}
                  number={i + 1}
                  first={waiting[0] === item}
                  last={waiting[waiting.length - 1] === item}
                />
              ))}
            </ul>
          )}
        </div>
        <div className="modal-foot history-foot" style={{ justifyContent: 'space-between' }}>
          <span>按加入时的版面书写，之后修改文稿不影响队列。</span>
          {items.some((i) => i.status === 'done') && (
            <ConfirmButton
              className="btn btn-sm"
              disabled={busy}
              confirmLabel="再点一次清除"
              onConfirm={() => void clearWritten()}
            >
              清除已写完的
            </ConfirmButton>
          )}
        </div>
      </div>
    </div>
  );
};
