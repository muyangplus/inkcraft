import React, { useEffect, useRef, useState } from 'react';
import { FileUp, PenTool, Signature, Trash2 } from 'lucide-react';
import type { DrawingInfo } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useDrawingStore } from '../../../stores/useDrawingStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { ConfirmButton } from '../../common/ConfirmButton';
import { DrawingPreview } from './DrawingPreview';

/** Signatures and line art kept for reuse. On the page they are writing regions. */
export const DrawingsCard: React.FC = () => {
  const drawings = useDrawingStore((s) => s.drawings);
  const fetchDrawings = useDrawingStore((s) => s.fetch);
  const importSvg = useDrawingStore((s) => s.importSvg);
  const openModal = useViewportStore((s) => s.openModal);
  const fileRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);

  useEffect(() => void fetchDrawings(), [fetchDrawings]);

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    setImporting(true);
    await importSvg(file);
    setImporting(false);
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <Signature size={13} style={{ color: 'var(--accent-primary)' }} />
          签名与图形
        </span>
      </div>

      <div className="grid-2">
        <button type="button" className="btn btn-xs btn-soft" onClick={() => openModal('drawing-pad')}>
          <PenTool size={11} /> 画一个
        </button>
        <button
          type="button"
          className="btn btn-xs"
          disabled={importing}
          title="线条按原样书写；填充只写轮廓，文字需先转成路径"
          onClick={() => fileRef.current?.click()}
        >
          <FileUp size={11} /> {importing ? '正在导入…' : '导入 SVG 线稿'}
        </button>
        <input
          ref={fileRef}
          type="file"
          accept=".svg,image/svg+xml"
          aria-label="选择 SVG 文件"
          hidden
          onChange={(e) => {
            void onFile(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </div>

      {drawings.length === 0 ? (
        <p className="supplement-note">画好的签名、印记或导入的线稿会留在这里，可反复放到任何文稿上。</p>
      ) : (
        <ul className="drawing-list">
          {drawings.map((d) => (
            <DrawingRow key={d.drawing_id} drawing={d} />
          ))}
        </ul>
      )}
    </div>
  );
};

const DrawingRow: React.FC<{ drawing: DrawingInfo }> = ({ drawing }) => {
  const place = useDrawingStore((s) => s.place);
  const rename = useDrawingStore((s) => s.rename);
  const remove = useDrawingStore((s) => s.remove);
  const inUse = useDocumentLayoutStore((s) =>
    s.config.regions.some((r) => r.drawing_id === drawing.drawing_id),
  );
  const [name, setName] = useState(drawing.name);
  useEffect(() => setName(drawing.name), [drawing.name]);

  const commitName = () => {
    const next = name.trim();
    if (!next) setName(drawing.name);
    else if (next !== drawing.name) void rename(drawing.drawing_id, next);
  };

  return (
    <li>
      <DrawingPreview drawing={drawing} height={44} />
      <div className="drawing-row-side">
        <input
          type="text"
          value={name}
          maxLength={60}
          aria-label={`「${drawing.name}」的名称`}
          onChange={(e) => setName(e.target.value)}
          onBlur={commitName}
          onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
        />
        <div className="row-gap">
          <button type="button" className="btn btn-xs btn-soft" onClick={() => place(drawing)}>
            放到本页
          </button>
          <ConfirmButton
            className="btn btn-xs"
            aria-label={`删除「${drawing.name}」`}
            title={inUse ? '当前版面正在使用，先移除对应的区域' : '删除，需点击两次'}
            disabled={inUse}
            confirmLabel="确认删除"
            onConfirm={() => void remove(drawing.drawing_id)}
          >
            <Trash2 size={11} />
          </ConfirmButton>
        </div>
      </div>
    </li>
  );
};
