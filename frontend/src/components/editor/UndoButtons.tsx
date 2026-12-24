import React, { useEffect } from 'react';
import { History, Redo2, Undo2 } from 'lucide-react';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useVersionStore } from '../../stores/useVersionStore';
import { useViewportStore } from '../../stores/useViewportStore';

export const UndoButtons: React.FC = () => {
  const docId = useDocumentLayoutStore((s) => s.currentDoc?.doc_id);
  const sha256 = useDocumentLayoutStore((s) => s.currentDoc?.source.sha256);
  const { canUndo, canRedo, busy, unsavedDraft, refresh, undo, redo } = useVersionStore();
  const openModal = useViewportStore((s) => s.openModal);

  useEffect(() => {
    void refresh();
  }, [docId, sha256, refresh]);

  const blocked = unsavedDraft ? '请先应用或放弃 Markdown 中的修改' : null;
  return (
    <>
      <button
        type="button"
        className="btn btn-xs"
        aria-label="撤销"
        title={blocked ?? '撤销上一次修改（Ctrl+Z，光标不在输入框中时）'}
        disabled={!canUndo || busy || unsavedDraft}
        onClick={() => void undo()}
      >
        <Undo2 size={12} />
      </button>
      <button
        type="button"
        className="btn btn-xs"
        aria-label="重做"
        title={blocked ?? '重做（Ctrl+Shift+Z）'}
        disabled={!canRedo || busy || unsavedDraft}
        onClick={() => void redo()}
      >
        <Redo2 size={12} />
      </button>
      <button type="button" className="btn btn-xs" onClick={() => openModal('document-versions')}>
        <History size={11} /> 历史版本
      </button>
    </>
  );
};
