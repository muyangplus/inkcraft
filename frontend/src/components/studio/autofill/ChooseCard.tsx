import React, { useEffect, useMemo, useState } from 'react';
import { Download, Loader2, WandSparkles } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { AutofillOptions } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { errorText, waitForTask } from '../../../utils/waitForTask';

interface ChooseCardProps {
  writerId: string;
  options: AutofillOptions;
  onReady: () => Promise<void>;
  onPreview: (previewId: string) => void;
}

export const ChooseCard: React.FC<ChooseCardProps> = ({ writerId, options, onReady, onPreview }) => {
  const layoutId = useDocumentLayoutStore((s) => s.layout?.layout_id);
  const pushToast = useViewportStore((s) => s.pushToast);

  const [inDocument, setInDocument] = useState<string[]>([]);
  const [useDocument, setUseDocument] = useState(true);
  const [useCommon, setUseCommon] = useState(false);
  const [extra, setExtra] = useState('');
  const [ocrCheck, setOcrCheck] = useState(true);
  const [progress, setProgress] = useState<{ pct: number; message: string } | null>(null);
  const [downloadPct, setDownloadPct] = useState<number | null>(null);

  const fontId = options.target_writer_id ?? writerId;
  useEffect(() => {
    if (!layoutId) {
      setInDocument([]);
      return;
    }
    let cancelled = false;
    restClient.getMissingInLayout(fontId, layoutId).then(
      (res) => !cancelled && setInDocument(res.missing.map((m) => m.char)),
      () => !cancelled && setInDocument([]),
    );
    return () => {
      cancelled = true;
    };
  }, [fontId, layoutId, options]);

  const chars = useMemo(
    () => [
      ...new Set([
        ...(useDocument ? inDocument : []),
        ...[...extra].filter((ch) => ch.trim()),
        ...(useCommon ? [...options.common_missing] : []),
      ]),
    ],
    [useDocument, inDocument, extra, useCommon, options],
  );

  const download = async () => {
    setDownloadPct(0);
    try {
      const { task_id } = await restClient.downloadStrokeData();
      if (task_id) await waitForTask(task_id, setDownloadPct);
      await onReady();
      pushToast('标准笔顺数据已就绪', 'success');
    } catch (err) {
      pushToast(errorText(err), 'error');
    } finally {
      setDownloadPct(null);
    }
  };

  const generate = async () => {
    setProgress({ pct: 0, message: '正在读取字库…' });
    try {
      const { task_id } = await restClient.createAutofillPreview({
        writer_id: writerId,
        chars: chars.join(''),
        ocr_check: ocrCheck ? 'auto' : 'off',
      });
      const { preview_id } = await waitForTask<{ preview_id: string }>(task_id, (pct, message) =>
        setProgress({ pct, message }),
      );
      onPreview(preview_id);
    } catch (err) {
      pushToast(`生成失败，字库没有改动：${errorText(err)}`, 'error');
    } finally {
      setProgress(null);
    }
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>1 · 选择要补的字</span>
        <span className="mono">{chars.length.toLocaleString()} 字</span>
      </div>

      {!options.stroke_data_ready && (
        <div className="autofill-notice">
          <span>还没有标准笔顺数据（约 30 MB），现在只能生成少数内置的字。</span>
          <button
            type="button"
            className="btn btn-sm"
            disabled={downloadPct !== null || progress !== null}
            onClick={() => void download()}
          >
            {downloadPct !== null ? <Loader2 size={12} className="spin" /> : <Download size={12} />}
            {downloadPct !== null ? `下载中 ${Math.round(downloadPct)}%` : '下载'}
          </button>
        </div>
      )}

      <label className="row-gap autofill-choice">
        <input
          type="checkbox"
          checked={useDocument && inDocument.length > 0}
          disabled={inDocument.length === 0}
          onChange={(e) => setUseDocument(e.target.checked)}
        />
        <span>
          当前文稿的缺字（{inDocument.length}）
          {inDocument.length > 0 && <small> {inDocument.slice(0, 24).join('')}</small>}
        </span>
      </label>
      <label className="row-gap autofill-choice">
        <input
          type="checkbox"
          checked={useCommon && options.common_missing.length > 0}
          disabled={options.common_missing.length === 0}
          onChange={(e) => setUseCommon(e.target.checked)}
        />
        <span>缺少的常用字（{options.common_missing.length.toLocaleString()}，共 3755 个一级常用字）</span>
      </label>
      <input
        type="text"
        value={extra}
        onChange={(e) => setExtra(e.target.value)}
        aria-label="另外要补的字"
        placeholder="另外要补的字，例如：龘囧喆"
      />

      <div className="supplement-options">
        {options.ocr_available ? (
          <label className="row-gap">
            <input type="checkbox" checked={ocrCheck} onChange={(e) => setOcrCheck(e.target.checked)} />
            识字检查
          </label>
        ) : (
          <span className="supplement-note">没有安装识字组件，生成后请自行核对字形。</span>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={progress !== null || chars.length === 0}
          onClick={() => void generate()}
        >
          {progress ? <Loader2 size={13} className="spin" /> : <WandSparkles size={13} />}
          生成预览
        </button>
      </div>

      {progress && (
        <div className="supplement-progress" role="status">
          <span>{progress.message}</span>
          <span className="mono">{Math.round(progress.pct)}%</span>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${progress.pct}%` }} />
          </div>
        </div>
      )}
    </div>
  );
};
