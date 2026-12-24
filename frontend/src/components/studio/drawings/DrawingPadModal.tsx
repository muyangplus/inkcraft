import React, { useState } from 'react';
import { Eraser, Signature, Undo2, X } from 'lucide-react';
import { useDrawingStore } from '../../../stores/useDrawingStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { flatten, type InkStroke } from '../../../utils/inkStroke';
import { InkPad } from '../../common/InkPad';

const WIDTH = 2400;
const HEIGHT = 1000;

/** Draw a signature or a small figure. What was drawn stays here until it is saved or cleared. */
export const DrawingPadModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'drawing-pad');
  const openModal = useViewportStore((s) => s.openModal);
  const save = useDrawingStore((s) => s.save);
  const place = useDrawingStore((s) => s.place);

  const [strokes, setStrokes] = useState<InkStroke[]>([]);
  const [name, setName] = useState('我的签名');
  const [saving, setSaving] = useState(false);

  if (!isOpen) return null;

  const finish = async (andPlace: boolean) => {
    setSaving(true);
    const drawing = await save(name.trim() || '签名', flatten(strokes));
    setSaving(false);
    if (!drawing) return;
    setStrokes([]);
    openModal(null);
    if (andPlace) place(drawing);
  };
  const empty = strokes.length === 0;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="画签名或图形"
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !(e.target instanceof HTMLInputElement)) {
          e.preventDefault();
          setStrokes((s) => s.slice(0, -1));
        }
      }}
    >
      <div className="modal-box" style={{ width: 860 }}>
        <div className="modal-head">
          <div className="modal-title">
            <Signature size={15} style={{ color: 'var(--accent-primary)' }} />
            画签名或图形
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          <InkPad
            width={WIDTH}
            height={HEIGHT}
            label="签名板"
            strokes={strokes}
            onStroke={(s) => setStrokes((all) => [...all, s])}
          >
            <path className="ink-guide" d={`M120 ${HEIGHT * 0.7}H${WIDTH - 120}`} />
          </InkPad>
          <p className="supplement-note">
            用手写板、触屏笔、手指或鼠标都可以。四周的空白会自动裁掉，放到纸上后可以拖动和缩放；每次写出来都一样，不加随机变化。
          </p>
          <div className="ink-bar">
            <button type="button" className="btn btn-sm" disabled={empty} onClick={() => setStrokes(strokes.slice(0, -1))}>
              <Undo2 size={13} /> 撤销一笔
            </button>
            <button type="button" className="btn btn-sm" disabled={empty} onClick={() => setStrokes([])}>
              <Eraser size={13} /> 全部重画
            </button>
            <input
              type="text"
              value={name}
              maxLength={60}
              aria-label="素材名称"
              onChange={(e) => setName(e.target.value)}
            />
            <button type="button" className="btn btn-sm" disabled={empty || saving} onClick={() => void finish(false)}>
              只保存
            </button>
            <button type="button" className="btn btn-sm btn-primary" disabled={empty || saving} onClick={() => void finish(true)}>
              保存并放到本页
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
