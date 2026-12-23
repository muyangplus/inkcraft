import React, { useEffect, useState } from 'react';
import { LayoutGrid, X } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { GlyphListResponse } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { errorText } from '../../../utils/waitForTask';
import { GlyphPreview } from '../../common/GlyphPreview';
import { Pager } from './Pager';

const PAGE = 60;

type Show = 'all' | 'auto' | 'edited';

/** Every character of the active font, with the generated and the adjusted ones marked. */
export const GlyphBrowserModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'glyph-browser');
  const openModal = useViewportStore((s) => s.openModal);
  const openGlyphInspector = useViewportStore((s) => s.openGlyphInspector);
  const pushToast = useViewportStore((s) => s.pushToast);
  const writers = useWriterStore((s) => s.writers);
  const writerId = useWriterStore((s) => s.activeWriterId);

  const [show, setShow] = useState<Show>('all');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [list, setList] = useState<GlyphListResponse | null>(null);

  useEffect(() => setPage(0), [writerId, show, search]);

  // `writers` changes whenever the glyphs of a font did
  useEffect(() => {
    if (!isOpen || !writerId) return;
    let cancelled = false;
    restClient.listGlyphs(writerId, { show, search: search.trim(), offset: page * PAGE, limit: PAGE }).then(
      (res) => !cancelled && setList(res),
      (err) => !cancelled && pushToast(`读取字形失败：${errorText(err)}`, 'error'),
    );
    return () => {
      cancelled = true;
    };
  }, [isOpen, writerId, writers, show, search, page, pushToast]);

  if (!isOpen) return null;

  const writer = writers.find((w) => w.writer_id === writerId);
  const filters: Array<{ id: Show; label: string }> = [
    { id: 'all', label: '全部' },
    { id: 'auto', label: `自动生成 ${list?.auto_generated_total ?? 0}` },
    { id: 'edited', label: `已微调 ${list?.edited_total ?? 0}` },
  ];

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="字形列表"
      onClick={() => openModal(null)}
    >
      <div className="modal-box" style={{ width: 760 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <LayoutGrid size={15} />
            {writer?.writer_name ?? '字库'} 的字形
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          <div className="glyph-toolbar">
            <input
              type="text"
              value={search}
              maxLength={200}
              aria-label="查找字"
              placeholder="查找，可输入多个字"
              onChange={(e) => setSearch(e.target.value)}
            />
            <div className="seg-group">
              {filters.map((f) => (
                <button
                  key={f.id}
                  type="button"
                  className={`seg-btn ${show === f.id ? 'active' : ''}`}
                  aria-pressed={show === f.id}
                  onClick={() => setShow(f.id)}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>
          {list && list.glyphs.length === 0 && (
            <p className="supplement-note">{search.trim() ? '字库里没有这些字。' : '没有符合条件的字。'}</p>
          )}
          <div className="glyph-list" data-testid="glyph-list">
            {list?.glyphs.map((g) => (
              <button
                key={g.char}
                type="button"
                className="glyph-item"
                title={`${g.char}：${g.variant_count} 个异形`}
                onClick={() => openGlyphInspector(g.char)}
              >
                <GlyphPreview char={g.char} strokes={g.strokes} size={64} />
                <span>{g.char}</span>
                {g.auto_generated && <span className="glyph-mark">自动生成</span>}
                {g.edited && <span className="glyph-mark">已微调</span>}
              </button>
            ))}
          </div>
          <Pager page={page} pageSize={PAGE} total={list?.total ?? 0} onPage={setPage} />
        </div>
      </div>
    </div>
  );
};
