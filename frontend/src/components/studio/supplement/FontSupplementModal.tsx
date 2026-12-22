import React, { useCallback, useEffect, useState } from 'react';
import { PenLine, X } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { SupplementOverview, SupplementSheet } from '../../../api/types';
import { useMachineStore } from '../../../stores/useMachineStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { isJobLockedState } from '../../../utils/machineLabels';
import { RestoreCard } from './RestoreCard';
import { ScanMergeCard } from './ScanMergeCard';
import { SheetCard } from './SheetCard';

/** Print the characters a font lacks, write them by hand, and merge the scans into the font. */
export const FontSupplementModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'font-supplement');
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);
  const writers = useWriterStore((s) => s.writers);
  const activeWriterId = useWriterStore((s) => s.activeWriterId);
  const writing = useMachineStore((s) => isJobLockedState(s.machineState));

  const [writerId, setWriterId] = useState<string | null>(null);
  const [overview, setOverview] = useState<SupplementOverview>({ sheets: [], restorable: [] });
  const [sheetId, setSheetId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setOverview(await restClient.getSupplements());
    } catch (err) {
      pushToast(`读取补写记录失败：${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }, [pushToast]);

  // Also follows the switch to a new writer after supplementing a demo font
  useEffect(() => {
    if (isOpen) setWriterId(activeWriterId);
  }, [isOpen, activeWriterId]);

  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, writers, refresh]);

  if (!isOpen) return null;

  const writer = writers.find((w) => w.writer_id === writerId);
  const onSheetCreated = (sheet: SupplementSheet) => {
    setOverview((o) => ({ ...o, sheets: [sheet, ...o.sheets] }));
    setSheetId(sheet.sheet_id);
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="缺字补写"
      onClick={() => openModal(null)}
    >
      <div className="modal-box" style={{ width: 720 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <PenLine size={15} style={{ color: 'var(--accent-primary)' }} />
            缺字补写
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          <label className="supplement-writer">
            <span>补写到</span>
            <select value={writerId ?? ''} onChange={(e) => setWriterId(e.target.value)}>
              {writers.map((w) => (
                <option key={w.writer_id} value={w.writer_id}>
                  {w.writer_name}
                  {w.writer_alias ? ` · ${w.writer_alias}` : ''}（{w.glyph_count.toLocaleString()} 字）
                </option>
              ))}
            </select>
          </label>
          {(writer?.builder ?? '').includes('generate_demo_writers') && (
            <p className="supplement-note">
              这是内置演示字库，不会被修改：补写的字会存到它的副本「{writer?.writer_name}（补写）」里。
            </p>
          )}
          {writing && (
            <p className="supplement-note">
              正在书写。现在可以并入，不影响正在写的这份；写完后会自动重新排版。
            </p>
          )}

          {writerId && <SheetCard writerId={writerId} onCreated={onSheetCreated} />}
          <ScanMergeCard
            sheets={overview.sheets}
            sheetId={sheetId}
            onSelectSheet={setSheetId}
            onMerged={refresh}
            onSheetCreated={onSheetCreated}
          />
          <RestoreCard merges={overview.restorable} onRestored={refresh} />
        </div>
      </div>
    </div>
  );
};
