import React, { useCallback, useEffect, useState } from 'react';
import { Languages, X } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';

type PinyinBlock = Awaited<ReturnType<typeof restClient.getDocumentPinyin>>['blocks'][number];
type PinyinChar = PinyinBlock['chars'][number];
interface Picked {
  blockId: string;
  char: PinyinChar;
}

const samePlace = (picked: Picked | null, blockId: string, c: PinyinChar) =>
  picked?.blockId === blockId &&
  picked.char.inline_index === c.inline_index &&
  picked.char.char_index === c.char_index;

/** 核对读音：列出全文的拼音，多音字突出显示，点一个字即可改读音。 */
export const PinyinModal: React.FC = () => {
  const activeModal = useViewportStore((s) => s.activeModal);
  const openModal = useViewportStore((s) => s.openModal);
  const docId = useDocumentLayoutStore((s) => s.currentDoc?.doc_id ?? null);
  const setCharPinyin = useDocumentLayoutStore((s) => s.setCharPinyin);
  const open = activeModal === 'pinyin';

  const [blocks, setBlocks] = useState<PinyinBlock[] | null>(null);
  const [error, setError] = useState('');
  const [picked, setPicked] = useState<Picked | null>(null);
  const [custom, setCustom] = useState('');
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!docId) return;
    try {
      const res = await restClient.getDocumentPinyin(docId);
      if (useDocumentLayoutStore.getState().currentDoc?.doc_id !== docId) return;
      setBlocks(res.blocks);
      setError('');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [docId]);

  useEffect(() => {
    if (!open) return;
    setBlocks(null);
    setPicked(null);
    void load();
  }, [open, load]);

  if (!open) return null;

  const choose = async (reading: string | null) => {
    if (!picked) return;
    const { char, inline_index, char_index } = picked.char;
    setSaving(true);
    try {
      const target = { blockId: picked.blockId, inline_index, char_index, char };
      if (await setCharPinyin(target, reading)) setPicked(null);
      await load(); // the positions of the characters change when one gets its own reading
    } finally {
      setSaving(false);
    }
  };

  const polyphonic = blocks?.reduce((n, b) => n + b.chars.filter((c) => c.polyphonic).length, 0) ?? 0;
  const fixed = blocks?.reduce((n, b) => n + b.chars.filter((c) => c.fixed).length, 0) ?? 0;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="核对读音" onClick={() => openModal(null)}>
      <div className="modal-box" style={{ width: 680 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Languages size={15} /> 核对读音
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            读音按词语自动判断，可能有误。
            {blocks && `带底色的是常见多音字，共 ${polyphonic} 处；已指定读音的字有 ${fixed} 个，带下划线。`}
            点一个字修改读音。
          </div>
          {error && <div className="sync-hint-banner">读取拼音失败：{error}</div>}
          {!blocks && !error && <div style={{ fontSize: 12 }}>正在读取拼音…</div>}
          {blocks?.length === 0 && <div style={{ fontSize: 12 }}>文稿里没有可以标注拼音的文字。</div>}
          <div className="pinyin-text">
            {blocks?.map((b) => (
              <p key={b.block_id}>
                {b.chars.map((c) => {
                  const key = `${c.inline_index}-${c.char_index}`;
                  if (c.char === '\n') return <br key={key} />;
                  if (!c.pinyin) return <span key={key}>{c.char === '公式' ? ' [公式] ' : c.char}</span>;
                  const cls = [
                    'pinyin-char',
                    c.polyphonic ? 'is-polyphonic' : '',
                    c.fixed ? 'is-fixed' : '',
                    samePlace(picked, b.block_id, c) ? 'active' : '',
                  ];
                  return (
                    <button
                      key={key}
                      type="button"
                      className={cls.filter(Boolean).join(' ')}
                      aria-label={`${c.char}，读音 ${c.pinyin}`}
                      disabled={saving}
                      onClick={() => {
                        setPicked({ blockId: b.block_id, char: c });
                        setCustom('');
                      }}
                    >
                      <ruby>
                        {c.char}
                        <rt>{c.pinyin}</rt>
                      </ruby>
                    </button>
                  );
                })}
              </p>
            ))}
          </div>
        </div>
        {picked && (
          <form
            className="modal-foot pinyin-editor"
            onSubmit={(e) => {
              e.preventDefault();
              if (custom.trim()) void choose(custom.trim());
            }}
          >
            <span className="pinyin-editor-char">{picked.char.char}</span>
            {(picked.char.options?.length ? picked.char.options : [picked.char.pinyin]).map((o) => (
              <button
                key={o}
                type="button"
                className={`btn btn-sm ${o === picked.char.pinyin ? 'btn-primary' : ''}`}
                aria-pressed={o === picked.char.pinyin}
                disabled={saving}
                onClick={() => void choose(o ?? null)}
              >
                {o}
              </button>
            ))}
            <input
              type="text"
              value={custom}
              maxLength={12}
              placeholder="其他，如 hang2"
              aria-label="其他读音"
              onChange={(e) => setCustom(e.target.value)}
            />
            <button type="submit" className="btn btn-sm" disabled={saving || !custom.trim()}>
              {saving ? '正在保存…' : '使用'}
            </button>
            {picked.char.fixed && (
              <button type="button" className="btn btn-sm" disabled={saving} onClick={() => void choose(null)}>
                恢复自动
              </button>
            )}
          </form>
        )}
      </div>
    </div>
  );
};
