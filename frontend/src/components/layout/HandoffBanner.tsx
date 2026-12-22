import React from 'react';
import { Sparkles } from 'lucide-react';
import { useHandoffStore } from '../../stores/useHandoffStore';
import { useMachineStore } from '../../stores/useMachineStore';

/** Offers a layout prepared by an AI assistant. Opening it only loads it; writing stays a separate step. */
export const HandoffBanner: React.FC = () => {
  const handoff = useHandoffStore((s) => s.handoff);
  const opening = useHandoffStore((s) => s.opening);
  const openHandoff = useHandoffStore((s) => s.openHandoff);
  const dismissHandoff = useHandoffStore((s) => s.dismissHandoff);
  const jobActive = useMachineStore((s) => s.activeJobId !== null);

  if (!handoff) return null;

  return (
    <div className="alert-banner is-handoff" role="status">
      <div className="row-gap">
        <Sparkles size={15} />
        <span>
          <strong>
            AI 助手送来排版「{handoff.document_name}」，共 {handoff.page_count} 页
          </strong>
          {handoff.note && ` — ${handoff.note}`}
        </span>
      </div>
      <div className="row-gap">
        <button
          type="button"
          className="btn btn-sm btn-primary"
          disabled={jobActive || opening}
          title={jobActive ? '书写结束后才能打开' : '打开核对；不会让写字机动作'}
          onClick={() => void openHandoff()}
        >
          {opening ? '打开中…' : '打开核对'}
        </button>
        <button type="button" className="btn btn-sm" onClick={() => void dismissHandoff()}>
          忽略
        </button>
      </div>
    </div>
  );
};
