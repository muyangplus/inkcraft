import React from 'react';
import { ArrowRight } from 'lucide-react';
import { useViewportStore } from '../../../stores/useViewportStore';
import { InkPensCard } from '../style/InkPensCard';
import { NeatnessMasterCard } from '../style/NeatnessMasterCard';
import { WriterMixCard } from '../style/WriterMixCard';
import { WriterListPanel } from '../WriterListPanel';

export const StepWriterPanel: React.FC = () => {
  const setLeftTab = useViewportStore((s) => s.setLeftTab);

  return (
    <div className="panel-scroll">
      <WriterListPanel embedded />
      <NeatnessMasterCard />
      <WriterMixCard />
      <InkPensCard />

      <div className="step-next-bar">
        <button
          type="button"
          className="btn step-next"
          onClick={() => setLeftTab('refine')}
        >
          <span>下一步：精调与区域</span>
          <ArrowRight size={13} />
        </button>
      </div>
    </div>
  );
};
