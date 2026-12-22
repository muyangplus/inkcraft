import React, { useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, Grid2x2, Loader2, PenLine, PenTool, X } from 'lucide-react';
import type { Schemas } from '../../../api/contract';
import { restClient } from '../../../api/restClient';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../../stores/useMachineStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { isJobLockedState } from '../../../utils/machineLabels';
import { documentText } from './documentText';

type CopybookRequest = Schemas['CopybookRequest'];
type Settings = Omit<CopybookRequest, 'writer_id' | 'text'>;

const MAX_TEXT = 10_000;
const MODES = [
  { id: 'practice', label: '逐字练习', hint: '每字一行：范字、描红、空格。重复的字和标点不排。' },
  { id: 'copy', label: '通篇临摹', hint: '按原文逐格排，每段另起一行。' },
] as const;
const GRIDS = [
  { id: 'tian', label: '田字格' },
  { id: 'mi', label: '米字格' },
  { id: 'square', label: '方格' },
] as const;
const COLORS = [
  { id: 'green', label: '绿色格线' },
  { id: 'red', label: '红色格线' },
  { id: 'blue', label: '蓝色格线' },
  { id: 'gray', label: '灰色格线' },
] as const;

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

interface SegProps<T extends string> {
  label: string;
  options: ReadonlyArray<{ id: T; label: string }>;
  value: T | undefined;
  onChange: (value: T) => void;
}

function Seg<T extends string>({ label, options, value, onChange }: SegProps<T>) {
  return (
    <div className="copybook-row">
      <span>{label}</span>
      <div className="seg-group" role="group" aria-label={label}>
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`seg-btn ${value === o.id ? 'active' : ''}`}
            aria-pressed={value === o.id}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Practice sheets with the active writer's glyphs as models: print them, or let the machine write them. */
export const CopybookModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'copybook');
  const openModal = useViewportStore((s) => s.openModal);
  const openSupplement = useViewportStore((s) => s.openSupplement);
  const setWorkspaceView = useViewportStore((s) => s.setWorkspaceView);
  const pushToast = useViewportStore((s) => s.pushToast);
  // A new object after every change of the font, so the preview follows a supplement
  const writer = useWriterStore((s) => s.writers.find((w) => w.writer_id === s.activeWriterId));
  const blocks = useDocumentLayoutStore((s) => s.blocks);
  const showLayout = useDocumentLayoutStore((s) => s.showLayout);
  const writing = useMachineStore((s) => isJobLockedState(s.machineState));

  const [text, setText] = useState<string | null>(null);
  const [settings, setSettings] = useState<Settings>({
    mode: 'practice',
    grid: 'tian',
    cell_mm: 15,
    grid_color: 'green',
    shade: 0.35,
    traces: 3,
    blank_rows: false,
    print_models: true,
  });
  const [withGrid, setWithGrid] = useState(false);
  const [page, setPage] = useState(0);
  const [preview, setPreview] = useState<Schemas['CopybookPreviewResponse'] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<'pdf' | 'machine' | null>(null);

  const fromDocument = useMemo(() => documentText(blocks).slice(0, MAX_TEXT), [blocks]);
  // The current document until the person types something else
  const content = text ?? fromDocument;
  const request = useMemo<CopybookRequest | null>(
    () => (writer && content.trim() ? { ...settings, text: content, writer_id: writer.writer_id } : null),
    [writer, content, settings],
  );

  useEffect(() => {
    if (!isOpen) return;
    if (!request) {
      setPreview(null);
      setProblem(null);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = setTimeout(() => {
      restClient
        .previewCopybook({ ...request, page_index: page })
        .then(
          (res) => {
            if (cancelled) return;
            setPreview(res);
            setProblem(null);
            setPage(res.page_index);
          },
          (err) => {
            if (cancelled) return;
            setPreview(null);
            setProblem(message(err));
          },
        )
        .finally(() => !cancelled && setLoading(false));
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [isOpen, request, page]);

  if (!isOpen) return null;

  const set = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    setSettings((s) => ({ ...s, [key]: value }));
  const practice = settings.mode === 'practice';
  const missing = preview?.missing ?? [];
  const ready = request !== null && preview !== null && busy === null;

  const download = async () => {
    if (!request) return;
    setBusy('pdf');
    try {
      const url = URL.createObjectURL(await restClient.downloadCopybook(request));
      const link = document.createElement('a');
      link.href = url;
      link.download = '字帖.pdf';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (err) {
      pushToast(`生成字帖失败：${message(err)}`, 'error');
    } finally {
      setBusy(null);
    }
  };

  const sendToMachine = async () => {
    if (!request) return;
    setBusy('machine');
    try {
      const { layout_id } = await restClient.createCopybookLayout({ ...request, with_grid: withGrid });
      await showLayout(layout_id, 0);
      setWorkspaceView('canvas');
      openModal(null);
      pushToast('画布上现在是字帖，可以试跑和书写；修改文稿或排版设置后会换回文稿', 'info');
    } catch (err) {
      pushToast(`放到画布失败：${message(err)}`, 'error');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="字帖生成"
      onClick={() => openModal(null)}
    >
      <div className="modal-box" style={{ width: 880 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Grid2x2 size={15} style={{ color: 'var(--accent-primary)' }} />
            字帖生成
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body copybook-body">
          <div className="copybook-form">
            <div className="copybook-row" style={{ justifyContent: 'space-between' }}>
              <b>范字：{writer?.writer_name ?? '未选择书写者'}</b>
              <button
                type="button"
                className="btn btn-xs"
                disabled={!fromDocument || content === fromDocument}
                onClick={() => setText(null)}
              >
                取自当前文稿
              </button>
            </div>
            <textarea
              value={content}
              maxLength={MAX_TEXT}
              aria-label="字帖文字"
              placeholder="输入要练的字"
              onChange={(e) => setText(e.target.value)}
            />

            <Seg label="版式" options={MODES} value={settings.mode} onChange={(v) => set('mode', v)} />
            <p className="supplement-note">{MODES.find((m) => m.id === settings.mode)?.hint}</p>
            <Seg label="格子" options={GRIDS} value={settings.grid} onChange={(v) => set('grid', v)} />

            <label className="copybook-row">
              <span>格子边长</span>
              <input
                type="range"
                min={8}
                max={40}
                value={settings.cell_mm}
                onChange={(e) => set('cell_mm', Number(e.target.value))}
              />
              <output className="mono">{settings.cell_mm} mm</output>
            </label>
            <label className="copybook-row">
              <span>{practice ? '描红深浅' : '范字深浅'}</span>
              <input
                type="range"
                min={10}
                max={100}
                step={5}
                value={Math.round((settings.shade ?? 0.35) * 100)}
                onChange={(e) => set('shade', Number(e.target.value) / 100)}
              />
              <output className="mono">{Math.round((settings.shade ?? 0.35) * 100)}%</output>
            </label>
            <div className="copybook-row">
              <span>格线</span>
              <select
                value={settings.grid_color}
                aria-label="格线颜色"
                onChange={(e) => set('grid_color', e.target.value as Settings['grid_color'])}
              >
                {COLORS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
              {practice ? (
                <label className="row-gap">
                  每行描红
                  <input
                    type="number"
                    min={0}
                    max={20}
                    value={settings.traces}
                    style={{ width: 60 }}
                    onChange={(e) => set('traces', Math.min(20, Math.max(0, Math.round(Number(e.target.value)))))}
                  />
                  格
                </label>
              ) : (
                <label className="row-gap">
                  <input
                    type="checkbox"
                    checked={settings.blank_rows}
                    onChange={(e) => set('blank_rows', e.target.checked)}
                  />
                  隔行留空
                </label>
              )}
            </div>
            <label className="row-gap">
              <input
                type="checkbox"
                checked={!settings.print_models}
                onChange={(e) => set('print_models', !e.target.checked)}
              />
              只印格子（范字留给写字机写）
            </label>

            {missing.length > 0 && (
              <div className="copybook-missing" role="status">
                <p>
                  字库没有这 {missing.length} 个字，格子留空：<b>{missing.map((m) => m.char).join(' ')}</b>
                </p>
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => openSupplement(missing.map((m) => m.char).join(''))}
                >
                  <PenLine size={11} /> 去补写
                </button>
              </div>
            )}

            <button type="button" className="btn btn-primary" disabled={!ready} onClick={() => void download()}>
              {busy === 'pdf' ? <Loader2 size={13} className="spin" /> : <Download size={13} />}
              下载 PDF（A4）
            </button>
            <div className="copybook-row">
              <button
                type="button"
                className="btn"
                disabled={!ready || writing}
                title={writing ? '正在书写，写完后再试' : '把范字放到画布，由写字机书写'}
                onClick={() => void sendToMachine()}
              >
                {busy === 'machine' ? <Loader2 size={13} className="spin" /> : <PenTool size={13} />}
                用写字机写范字
              </button>
              <label className="row-gap">
                <input type="checkbox" checked={withGrid} onChange={(e) => setWithGrid(e.target.checked)} />
                连方格边线一起写
              </label>
            </div>
            <p className="supplement-note">
              写字机只有一种墨色，{practice && '所以不写描红；'}田字格、米字格的虚线也不写。先印好格子再写时，打印请选「实际大小」。
            </p>
          </div>

          <div className="copybook-preview">
            <div className={`copybook-sheet ${loading ? 'is-stale' : ''}`} aria-busy={loading}>
              {preview ? (
                <img src={preview.image} alt={`字帖第 ${preview.page_index + 1} 页预览`} />
              ) : (
                <span>{problem ?? (loading ? '正在生成预览…' : '输入文字后显示预览')}</span>
              )}
            </div>
            {preview && (
              <div className="row-gap">
                <button
                  type="button"
                  className="btn btn-xs"
                  aria-label="上一页"
                  disabled={page <= 0}
                  onClick={() => setPage(page - 1)}
                >
                  <ChevronLeft size={12} />
                </button>
                <span className="mono">
                  {preview.page_index + 1} / {preview.page_count} 页 · 每页 {preview.cols}×{preview.rows} 格
                </span>
                <button
                  type="button"
                  className="btn btn-xs"
                  aria-label="下一页"
                  disabled={page >= preview.page_count - 1}
                  onClick={() => setPage(page + 1)}
                >
                  <ChevronRight size={12} />
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
