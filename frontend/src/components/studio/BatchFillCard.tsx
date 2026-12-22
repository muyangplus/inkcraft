import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, Table2 } from 'lucide-react';
import { batchRecordNumber, type BatchRecord } from '../../api/types';
import { fillableRegions, useBatchStore } from '../../stores/useBatchStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { isJobLockedState } from '../../utils/machineLabels';

const RecordRow: React.FC<{ record: BatchRecord; number: number; current: boolean; locked: boolean }> = ({
  record,
  number,
  current,
  locked,
}) => {
  const setCurrentPageIndex = useDocumentLayoutStore((s) => s.setCurrentPageIndex);
  const ref = useRef<HTMLButtonElement>(null);
  const firstPage = record.first_page;
  // One column may fill several regions, with the same problem in each.
  const issues = [...new Set(record.issues.map((i) => `${i.column}列：${i.message}`))];

  useEffect(() => {
    if (current) ref.current?.scrollIntoView({ block: 'nearest' });
  }, [current]);

  return (
    <li>
      <button
        ref={ref}
        type="button"
        className={`batch-record ${current ? 'is-current' : ''}`}
        aria-current={current ? 'true' : undefined}
        disabled={firstPage === null || locked}
        title={firstPage === null ? '没有可写的内容' : locked ? '书写结束后才能翻看' : '在画布上预览这一份'}
        onClick={() => {
          if (firstPage !== null) void setCurrentPageIndex(firstPage);
        }}
      >
        <span className="batch-record-head">
          <span className="mono">{number + 1}</span>
          <strong>{record.label}</strong>
          <span className="batch-record-row">名单第 {record.row} 行</span>
        </span>
        {firstPage === null && <span className="batch-issue">没有可写的内容，不会书写</span>}
        {issues.map((issue) => (
          <span key={issue} className="batch-issue">
            {issue}
          </span>
        ))}
      </button>
    </li>
  );
};

/** Fill the writing regions in from a name list, and check each record before writing. */
export const BatchFillCard: React.FC = () => {
  const batch = useDocumentLayoutStore((s) => s.layout?.batch ?? null);
  const config = useDocumentLayoutStore((s) => s.config);
  const currentPageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const composeNow = useDocumentLayoutStore((s) => s.composeNow);
  const openModal = useViewportStore((s) => s.openModal);
  const locked = useMachineStore((s) => s.activeJobId !== null || isJobLockedState(s.machineState));
  const { input, generating, progress, regenerate, forget } = useBatchStore();
  const [onlyIssues, setOnlyIssues] = useState(false);

  const records = batch?.records ?? [];
  const withIssues = records.filter((r) => r.issues.length > 0).length;
  const filtered = onlyIssues && withIssues > 0;
  const currentNumber = batchRecordNumber(batch, currentPageIndex);
  const regionIds = new Set(fillableRegions(config).map((r) => r.region_id));
  const canRegenerate = input !== null && Object.keys(input.columns).every((id) => regionIds.has(id));

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Table2 size={13} style={{ color: 'var(--accent-primary)' }} />
          按名单批量填写
        </span>
        {batch && (
          <button
            type="button"
            className="btn btn-xs"
            disabled={locked || generating}
            title="回到只有模板的版面"
            onClick={() => {
              forget();
              void composeNow();
            }}
          >
            退出名单
          </button>
        )}
      </div>

      {batch ? (
        <>
          <div className="batch-note">
            {batch.source_name}：{records.length} 份
            {withIssues > 0 ? `，${withIssues} 份需要检查` : '，没有发现超框或缺字'}。点一份可在画布上预览。
          </div>
          {withIssues > 0 && (
            <label className="batch-filter">
              <input
                type="checkbox"
                checked={onlyIssues}
                onChange={(e) => setOnlyIssues(e.target.checked)}
              />
              只看需要检查的
            </label>
          )}
          <ul className="batch-records" aria-label="名单各份">
            {records.map((record, number) =>
              filtered && record.issues.length === 0 ? null : (
                <RecordRow
                  key={number}
                  record={record}
                  number={number}
                  current={number === currentNumber}
                  locked={locked}
                />
              ),
            )}
          </ul>
        </>
      ) : input ? (
        <div className="batch-note">
          版面或设置有改动，画布上现在只有模板。
          {canRegenerate
            ? `重新生成后，「${input.source_name}」的 ${input.records.length} 份会用新的设置。`
            : '名单原来对应的书写区域已删除或停用，请重新选择名单和对应的列。'}
        </div>
      ) : (
        <div className="batch-note">
          用 Excel 或 CSV 名单填写书写区域，每行写一份，写完一份停下换纸。
        </div>
      )}

      {!batch && canRegenerate && (
        <button
          type="button"
          className="btn btn-sm btn-primary"
          disabled={locked || generating}
          onClick={() => void regenerate()}
        >
          <RefreshCw size={13} /> {generating ? progress : '用同一份名单重新生成'}
        </button>
      )}
      <button
        type="button"
        className="btn btn-sm"
        disabled={locked || generating}
        title={locked ? '书写结束后才能更换名单' : undefined}
        onClick={() => openModal('batch-fill')}
      >
        <Table2 size={13} /> {batch || input ? '更换名单或对应的列' : '选择名单…'}
      </button>
    </div>
  );
};
