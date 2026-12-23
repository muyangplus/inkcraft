import React from 'react';
import { ArrowRight, PenTool } from 'lucide-react';
import { useViewportStore } from '../../../stores/useViewportStore';
import { showMachinePanel } from '../../../utils/showMachinePanel';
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
          onClick={showMachinePanel}
        >
          <PenTool size={13} />
          <span>下一步：连接写字机并书写</span>
          <ArrowRight size={13} />
        </button>
        <p className="step-optional">
          需要时再用：
          <button type="button" className="link-btn" onClick={() => setLeftTab('form')}>
            往表格里填字
          </button>
          <button type="button" className="link-btn" onClick={() => setLeftTab('refine')}>
            精调抖动与路径
          </button>
        </p>
      </div>
    </div>
  );
};
