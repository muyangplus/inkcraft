import React, { useEffect } from 'react';
import { History, RotateCcw, X } from 'lucide-react';
import type { JobHistoryItem } from '../../api/types';
import { useHistoryStore } from '../../stores/useHistoryStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import {
  HISTORY_STATUS_LABEL,
  describeStop,
  formatClock,
  formatDay,
  formatElapsed,
  formatPageList,
} from '../../utils/jobHistory';
import { isJobLockedState } from '../../utils/machineLabels';

const HistoryRow: React.FC<{ job: JobHistoryItem; jobRunning: boolean }> = ({ job, jobRunning }) => {
  const rewritingJobId = useHistoryStore((s) => s.rewritingJobId);
  const rewrite = useHistoryStore((s) => s.rewrite);

  const unfinished = job.status !== 'completed' && job.status !== 'active';
  const pageCount = job.page_indices.length;
  const batch = job.batch;
  const facts = [
    job.duration_s === null ? null : `用时 ${formatElapsed(job.duration_s)}`,
    job.layout_page_count === 1 ? '1 页' : `第 ${formatPageList([...job.page_indices].sort((a, b) => a - b))} 页${pageCount > 1 ? `，共 ${pageCount} 页` : ''}`,
    job.duplex ? '双面' : null,
    job.partial ? '只写选中部分' : null,
    batch ? `名单写完 ${batch.records_done} / ${batch.record_count} 份` : null,
    job.writer_name ? `笔迹 ${job.writer_name}` : '笔迹未记录',
  ].filter(Boolean);

  return (
    <li className="history-row">
      <time className="history-time mono" dateTime={job.started_at}>
        {formatClock(new Date(job.started_at))}
      </time>
      <div className="history-main">
        <div className="history-title">
          <strong className={job.document_name ? undefined : 'is-unknown'}>
            {job.document_name ?? '文稿名未记录'}
          </strong>
          <span className={`history-status is-${unfinished ? 'unfinished' : job.status}`}>
            {HISTORY_STATUS_LABEL[job.status]}
          </span>
        </div>
        <div className="history-facts">{facts.join(' · ')}</div>
        {unfinished && (
          <div className="history-facts">
            {[job.end_reason, describeStop(job), job.continued_by ? '之后已续写' : null]
              .filter(Boolean)
              .join(' · ')}
          </div>
        )}
        {unfinished && batch?.next_record && (
          <div className="history-facts">接下来是{batch.next_record}</div>
        )}
        {job.recovered_from && <div className="history-facts">接着之前未写完的作业续写</div>}
        {job.rewrite_blocker && <div className="history-facts">{job.rewrite_blocker}</div>}
      </div>
      <button
        type="button"
        className="btn btn-sm"
        disabled={jobRunning || rewritingJobId !== null || job.rewrite_blocker !== null}
        title={
          job.rewrite_blocker ??
          (jobRunning ? '书写结束后才能重写' : '载入那次的内容和设置，写字机不会自动开始')
        }
        aria-label={`重写${job.document_name ? `「${job.document_name}」` : '这次的内容'}`}
        onClick={() => void rewrite(job.job_id)}
      >
        <RotateCcw size={13} /> {rewritingJobId === job.job_id ? '载入中…' : '重写'}
      </button>
    </li>
  );
};

/** What was written, when, and for how long. Rewriting only loads the content; starting stays manual. */
export const HistoryModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'history');
  const openModal = useViewportStore((s) => s.openModal);
  const { jobs, total, loading, error, refresh, loadMore } = useHistoryStore();
  const activeJobId = useMachineStore((s) => s.activeJobId);
  const jobState = useMachineStore((s) => s.jobState);
  const jobRunning = useMachineStore(
    (s) => s.activeJobId !== null || isJobLockedState(s.machineState),
  );

  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, activeJobId, jobState, refresh]);

  if (!isOpen) return null;

  const days: Array<{ label: string; jobs: JobHistoryItem[] }> = [];
  for (const job of jobs) {
    const label = formatDay(new Date(job.started_at));
    const last = days[days.length - 1];
    if (last?.label === label) last.jobs.push(job);
    else days.push({ label, jobs: [job] });
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="书写历史"
      onClick={() => openModal(null)}
    >
      <div className="modal-box history-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <History size={15} />
            书写历史
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          {error && (
            <div className="history-note" role="alert">
              读取书写历史失败：{error}
              <button type="button" className="btn btn-sm" onClick={() => void refresh()}>
                重试
              </button>
            </div>
          )}
          {!error && jobs.length === 0 && (
            <div className="history-note">
              {loading ? '正在读取…' : '还没有书写记录。写过的内容会按时间列在这里。'}
            </div>
          )}
          {days.map((day) => (
            <section key={day.label} className="history-day">
              <h3>{day.label}</h3>
              <ul>
                {day.jobs.map((job) => (
                  <HistoryRow key={job.job_id} job={job} jobRunning={jobRunning} />
                ))}
              </ul>
            </section>
          ))}
          {jobs.length < total && (
            <button type="button" className="btn" disabled={loading} onClick={() => void loadMore()}>
              {loading ? '正在读取…' : `显示更早的记录（还有 ${total - jobs.length} 条）`}
            </button>
          )}
        </div>
        <div className="modal-foot history-foot">
          用时从开始算到结束，包括暂停和换纸。重写只载入内容和设置，设 0 点和开始书写仍由你操作。
        </div>
      </div>
    </div>
  );
};
