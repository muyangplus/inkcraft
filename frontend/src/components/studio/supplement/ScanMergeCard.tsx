import React, { useEffect, useRef, useState } from 'react';
import { Download, Loader2, Merge, Upload } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { SupplementOutcome, SupplementSheet } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { MergeResult } from './MergeResult';

interface ScanMergeCardProps {
  sheets: SupplementSheet[];
  sheetId: string | null;
  onSelectSheet: (sheetId: string) => void;
  onMerged: () => Promise<void>;
  onSheetCreated: (sheet: SupplementSheet) => void;
}

interface Scan {
  file: File;
  page: number;
}

function label(sheet: SupplementSheet): string {
  const when = new Date(sheet.created_at).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
  const chars = sheet.chars.slice(0, 8).join('') + (sheet.chars.length > 8 ? '…' : '');
  const state = sheet.remaining.length === 0 ? '已全部加入' : `还缺 ${sheet.remaining.length} 字`;
  return `${sheet.code} · ${when} · ${sheet.writer_name} · ${chars} · ${state}`;
}

export const ScanMergeCard: React.FC<ScanMergeCardProps> = ({
  sheets,
  sheetId,
  onSelectSheet,
  onMerged,
  onSheetCreated,
}) => {
  const pushToast = useViewportStore((s) => s.pushToast);
  const inputRef = useRef<HTMLInputElement>(null);
  const [scans, setScans] = useState<Scan[]>([]);
  const [ocrCheck, setOcrCheck] = useState(true);
  const [progress, setProgress] = useState<{ pct: number; message: string } | null>(null);
  const [outcome, setOutcome] = useState<SupplementOutcome | null>(null);

  const sheet = sheets.find((s) => s.sheet_id === sheetId) ?? sheets[0];
  const currentId = sheet?.sheet_id;

  useEffect(() => {
    setScans([]);
    setOutcome(null);
  }, [currentId]);

  if (!sheet) return null;

  const addFiles = (files: FileList | null) => {
    if (!files?.length) return;
    const picked = Array.from(files).slice(0, sheet.page_count);
    if (files.length > sheet.page_count) {
      pushToast(`这张采集表只有 ${sheet.page_count} 页，多出的文件没有选入`, 'warn');
    }
    picked.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true }));
    setScans(picked.map((file, page) => ({ file, page })));
    setOutcome(null);
  };

  const duplicatePage = new Set(scans.map((s) => s.page)).size !== scans.length;

  const merge = async () => {
    setOutcome(null);
    setProgress({ pct: 0, message: '正在上传扫描件…' });
    try {
      const { task_id } = await restClient.mergeSupplementScans(
        sheet.sheet_id,
        scans.map((s) => s.file),
        scans.map((s) => s.page),
        ocrCheck,
      );
      for (;;) {
        const task = await restClient.getTask(task_id);
        if (task.state === 'failed') throw new Error(task.error || task.message);
        if (task.state === 'done') {
          setOutcome(task.result as unknown as SupplementOutcome);
          break;
        }
        setProgress({ pct: task.pct, message: task.message });
        await new Promise((r) => setTimeout(r, 300));
      }
      await onMerged();
    } catch (err) {
      pushToast(`并入失败，字库没有改动：${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setProgress(null);
    }
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>2 · 写好后扫描，并入字库</span>
        <a className="btn btn-xs" href={sheet.pdf_url} target="_blank" rel="noreferrer" download>
          <Download size={11} /> 重新下载这张表
        </a>
      </div>

      <label className="supplement-field">
        <span>最近的补写表（编号印在纸的上方）</span>
        <select value={sheet.sheet_id} disabled={progress !== null} onChange={(e) => onSelectSheet(e.target.value)}>
          {sheets.map((s) => (
            <option key={s.sheet_id} value={s.sheet_id}>
              {label(s)}
            </option>
          ))}
        </select>
      </label>

      {!sheet.writer_available ? (
        <p className="supplement-note">书写者「{sheet.writer_name}」已不在列表中，这张表不能并入。</p>
      ) : (
        <>
          <button type="button" className="dropzone" onClick={() => inputRef.current?.click()}>
            <Upload size={14} />
            <span>
              {scans.length
                ? `已选 ${scans.length} 张，点击重选`
                : `选择扫描件（PNG / JPG，共 ${sheet.page_count} 页，可以只传一部分）`}
            </span>
          </button>
          <input
            ref={inputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            hidden
            data-testid="supplement-scans"
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />

          {sheet.page_count > 1 &&
            scans.map((scan, i) => (
              <label key={scan.file.name + i} className="supplement-page">
                <span>{scan.file.name}</span>
                <select
                  value={scan.page}
                  onChange={(e) =>
                    setScans((prev) => prev.map((s, k) => (k === i ? { ...s, page: Number(e.target.value) } : s)))
                  }
                >
                  {Array.from({ length: sheet.page_count }, (_, p) => (
                    <option key={p} value={p}>
                      第 {p + 1} 页
                    </option>
                  ))}
                </select>
              </label>
            ))}
          {sheet.page_count > 1 && scans.length > 0 && (
            <p className="supplement-note">
              {duplicatePage ? '有两张扫描件选了同一页，请改正。' : '请核对页码与纸上方的 Page 一致，选错会把字认错。'}
            </p>
          )}

          <div className="supplement-options">
            <label className="row-gap">
              <input type="checkbox" checked={ocrCheck} onChange={(e) => setOcrCheck(e.target.checked)} />
              识字检查（字迹较草、误拦较多时可关闭）
            </label>
            <button
              type="button"
              className="btn btn-primary"
              disabled={progress !== null || scans.length === 0 || duplicatePage}
              onClick={() => void merge()}
            >
              {progress ? <Loader2 size={13} className="spin" /> : <Merge size={13} />}
              并入字库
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
          {outcome && <MergeResult outcome={outcome} sheet={sheet} onSheetCreated={onSheetCreated} />}
        </>
      )}
    </div>
  );
};
