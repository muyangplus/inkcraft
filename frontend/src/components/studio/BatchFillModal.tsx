import React, { useRef } from 'react';
import { FileSpreadsheet, Table2, X } from 'lucide-react';
import {
  KEEP_TEXT,
  columnChoices,
  fillableRegions,
  labelColumnChoice,
  useBatchStore,
} from '../../stores/useBatchStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { isJobLockedState } from '../../utils/machineLabels';

/** Choose a name list and which column goes into which writing region. */
export const BatchFillModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'batch-fill');
  const openModal = useViewportStore((s) => s.openModal);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const config = useDocumentLayoutStore((s) => s.config);
  const locked = useMachineStore((s) => s.activeJobId !== null || isJobLockedState(s.machineState));
  const {
    file,
    roster,
    reading,
    readError,
    chosenColumns,
    chosenLabelColumn,
    generating,
    progress,
    readFile,
    chooseColumn,
    chooseLabelColumn,
    generate,
  } = useBatchStore();
  const inputRef = useRef<HTMLInputElement>(null);

  if (!isOpen) return null;

  const regions = fillableRegions(config);
  const columns = roster ? columnChoices(roster, regions, chosenColumns) : {};
  const mappedCount = Object.values(columns).filter((c) => c >= 0).length;
  const firstRow = roster?.rows[0];
  const close = () => openModal(null);

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="按名单批量填写"
      onClick={close}
    >
      <div className="modal-box batch-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Table2 size={15} />
            按名单批量填写
          </div>
          <button type="button" className="btn btn-sm" onClick={close}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          <div className="batch-file">
            <button
              type="button"
              className="btn"
              autoFocus
              disabled={reading || generating}
              onClick={() => inputRef.current?.click()}
            >
              <FileSpreadsheet size={14} /> {roster ? '换一份名单' : '选择名单文件'}
            </button>
            <span className="batch-note">
              {reading
                ? '正在读取…'
                : roster
                  ? `${roster.filename}，${roster.rows.length} 行`
                  : '支持 .xlsx 和 .csv，第一行是列名，之后每行写一份。文件只在本机读取。'}
            </span>
            <input
              ref={inputRef}
              type="file"
              accept=".xlsx,.csv"
              hidden
              aria-label="名单文件"
              onChange={(e) => {
                const picked = e.target.files?.[0];
                e.target.value = '';
                if (picked) void readFile(picked);
              }}
            />
          </div>

          {readError && (
            <div className="batch-note" role="alert">
              读取名单失败：{readError}
            </div>
          )}

          {roster && file && roster.sheets.length > 1 && (
            <label className="batch-map-row">
              <span>工作表</span>
              <select
                value={roster.sheet ?? ''}
                disabled={reading || generating}
                onChange={(e) => void readFile(file, e.target.value)}
              >
                {roster.sheets.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </label>
          )}

          {roster && roster.notices.length > 0 && (
            <ul className="batch-notices">
              {roster.notices.map((notice) => (
                <li key={notice}>{notice}</li>
              ))}
            </ul>
          )}

          {regions.length === 0 ? (
            <div className="batch-note">
              当前版面还没有可填写的书写区域。请先在「精调」里添加字段，例如姓名、日期，再来选择名单。
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setLeftTab('refine');
                  close();
                }}
              >
                去添加书写区域
              </button>
            </div>
          ) : (
            roster && (
              <>
                <h3 className="batch-heading">每个书写区域填哪一列</h3>
                {regions.map((region) => {
                  const column = columns[region.region_id];
                  const sample = column >= 0 ? firstRow?.cells[column] : region.text;
                  return (
                    <label key={region.region_id} className="batch-map-row">
                      <span>{region.name || region.field_key || '未命名区域'}</span>
                      <select
                        value={column}
                        disabled={generating}
                        onChange={(e) => chooseColumn(region.region_id, Number(e.target.value))}
                      >
                        <option value={KEEP_TEXT}>不用名单，每份都写原来的文字</option>
                        {roster.columns.map((name, i) => (
                          <option key={i} value={i}>
                            {name}
                          </option>
                        ))}
                      </select>
                      <span className="batch-sample" title={sample}>
                        {sample ? `例：${sample}` : column >= 0 ? '第一行是空的' : '不写'}
                      </span>
                    </label>
                  );
                })}
                <label className="batch-map-row">
                  <span>每份的称呼</span>
                  <select
                    value={labelColumnChoice(roster, columns, chosenLabelColumn)}
                    disabled={generating}
                    onChange={(e) => chooseLabelColumn(Number(e.target.value))}
                  >
                    {roster.columns.map((name, i) => (
                      <option key={i} value={i}>
                        {name}
                      </option>
                    ))}
                  </select>
                  <span className="batch-sample">用来在换纸和续写时认出是哪一份</span>
                </label>
              </>
            )
          )}
        </div>

        <div className="modal-foot batch-foot">
          <span className="batch-note" role="status">
            {generating
              ? progress
              : locked
                ? '写字机正在书写，结束后才能生成'
                : roster && regions.length > 0 && mappedCount === 0
                  ? '请至少为一个书写区域选择一列'
                  : '生成后可逐份预览，写字机不会自动开始。'}
          </span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!roster || mappedCount === 0 || reading || generating || locked}
            onClick={() => {
              void generate().then((done) => {
                if (!done) return;
                setLeftTab('refine');
                if (useViewportStore.getState().activeModal === 'batch-fill') close();
              });
            }}
          >
            {generating ? '正在生成…' : roster ? `生成 ${roster.rows.length} 份` : '生成'}
          </button>
        </div>
      </div>
    </div>
  );
};
