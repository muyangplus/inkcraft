import React, { useEffect, useState } from 'react';
import { PenTool, X } from 'lucide-react';
import type { HandwritingSession } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { StartPanel } from './StartPanel';
import { WritePanel } from './WritePanel';

/** Write characters one by one on a tablet or touch screen; the strokes become a font as written. */
export const HandwritingModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'handwriting');
  const openModal = useViewportStore((s) => s.openModal);
  const wantedWriterId = useViewportStore((s) => s.handwritingWriterId);
  const [session, setSession] = useState<HandwritingSession | null>(null);

  // Asked to write for another font than the one left open: choose again
  useEffect(() => {
    if (isOpen) setSession((s) => (s && s.writer_id !== wantedWriterId ? null : s));
  }, [isOpen, wantedWriterId]);

  if (!isOpen && !session) return null;

  // Hidden instead of unmounted while a session is open, so closing loses neither place nor strokes
  return (
    <div
      className={isOpen ? 'modal-backdrop' : undefined}
      role="dialog"
      aria-modal="true"
      aria-label="手写板录字"
      hidden={!isOpen}
    >
      <div className="modal-box" style={{ width: session ? 940 : 620 }}>
        <div className="modal-head">
          <div className="modal-title">
            <PenTool size={15} style={{ color: 'var(--accent-primary)' }} />
            手写板录字
            {session && <span className="handwriting-name">{session.writer_name ?? session.name}</span>}
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          {session ? (
            <WritePanel
              key={session.session_id}
              session={session}
              onSession={setSession}
              onBack={() => setSession(null)}
            />
          ) : (
            <StartPanel key={wantedWriterId ?? ''} onOpen={setSession} />
          )}
        </div>
      </div>
    </div>
  );
};
