import React, { useCallback, useEffect, useRef, useState } from 'react';
import { WandSparkles, X } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { AutofillOptions, SupplementOverview } from '../../../api/types';
import { useMachineStore } from '../../../stores/useMachineStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { isJobLockedState } from '../../../utils/machineLabels';
import { errorText } from '../../../utils/waitForTask';
import { RestoreCard } from '../supplement/RestoreCard';
import { ChooseCard } from './ChooseCard';
import { PreviewCard } from './PreviewCard';

/** Generate the characters a font lacks from its own handwriting: choose, preview, then add. */
export const AutofillModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'font-autofill');
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);
  const writers = useWriterStore((s) => s.writers);
  const activeWriterId = useWriterStore((s) => s.activeWriterId);
  const writing = useMachineStore((s) => isJobLockedState(s.machineState));

  const [writerId, setWriterId] = useState<string | null>(null);
  const [options, setOptions] = useState<AutofillOptions | null>(null);
  const [merges, setMerges] = useState<SupplementOverview['restorable']>([]);
  const [previewId, setPreviewId] = useState<string | null>(null);

  // Also follows the switch to a new writer after adding to a demo font
  useEffect(() => {
    if (isOpen) setWriterId(activeWriterId);
  }, [isOpen, activeWriterId]);

  useEffect(() => setPreviewId(null), [writerId]);

  // The server drops a preview once it is in the font, so do not ask for it when opened again
  const added = useRef(false);
  useEffect(() => {
    if (isOpen || !added.current) return;
    added.current = false;
    setPreviewId(null);
  }, [isOpen]);

  const refresh = useCallback(async () => {
    if (!writerId) return;
    try {
      const [opts, overview] = await Promise.all([
        restClient.getAutofillOptions(writerId),
        restClient.getSupplements(),
      ]);
      setOptions(opts);
      setMerges(overview.restorable);
    } catch (err) {
      pushToast(`读取字库缺字失败：${errorText(err)}`, 'error');
    }
  }, [writerId, pushToast]);

  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, writers, refresh]);

  const showPreview = (id: string) => {
    added.current = false;
    setPreviewId(id);
  };

  if (!isOpen) return null;

  const writer = writers.find((w) => w.writer_id === writerId);
  const ready = options?.writer_id === writerId ? options : null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="自动补字"
      onClick={() => openModal(null)}
    >
      <div className="modal-box" style={{ width: 760 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <WandSparkles size={15} style={{ color: 'var(--accent-primary)' }} />
            自动补字
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          <label className="supplement-writer">
            <span>补到</span>
            <select value={writerId ?? ''} onChange={(e) => setWriterId(e.target.value)}>
              {writers.map((w) => (
                <option key={w.writer_id} value={w.writer_id}>
                  {w.writer_name}
                  {w.writer_alias ? ` · ${w.writer_alias}` : ''}（{w.glyph_count.toLocaleString()} 字）
                </option>
              ))}
            </select>
          </label>
          <p className="supplement-note">
            从字库已有的字学习笔迹，生成没写过的汉字。先预览，确认后才加入；原有的字不变，之后可以手写替换。
          </p>
          {(writer?.builder ?? '').includes('generate_demo_writers') && (
            <p className="supplement-note">
              这是内置演示字库，不会被修改：新字会存到它的副本「{writer?.writer_name}（补写）」里。
            </p>
          )}
          {writing && (
            <p className="supplement-note">
              正在书写。现在可以加入，不影响正在写的这份；写完后会自动重新排版。
            </p>
          )}

          {ready && writerId && (
            <ChooseCard writerId={writerId} options={ready} onReady={refresh} onPreview={showPreview} />
          )}
          {previewId && (
            <PreviewCard
              key={previewId}
              previewId={previewId}
              onAdded={() => {
                added.current = true;
                return refresh();
              }}
            />
          )}
          <RestoreCard merges={merges} onRestored={refresh} />
        </div>
      </div>
    </div>
  );
};
