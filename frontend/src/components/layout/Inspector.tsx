import React from 'react';
import { PanelLeftClose } from 'lucide-react';
import { useViewportStore, type LeftStudioTab } from '../../stores/useViewportStore';
import { StepDocumentPanel } from '../studio/steps/StepDocumentPanel';
import { StepFormPanel } from '../studio/steps/StepFormPanel';
import { StepPaperPanel } from '../studio/steps/StepPaperPanel';
import { StepRefinePanel } from '../studio/steps/StepRefinePanel';
import { StepWriterPanel } from '../studio/steps/StepWriterPanel';

const STEP_META: Record<LeftStudioTab, { title: string; hint: string; panel: React.FC }> = {
  document: { title: '文稿', hint: '选择要写的内容', panel: StepDocumentPanel },
  paper: { title: '纸张与排版', hint: '尺寸、行距和每页底稿', panel: StepPaperPanel },
  writer: { title: '笔迹', hint: '选择谁的字，写得多工整', panel: StepWriterPanel },
  form: { title: '填表', hint: '可选：划出书写区域，或按名单批量写', panel: StepFormPanel },
  refine: { title: '精调', hint: '可选：抖动、公式插图与书写路径', panel: StepRefinePanel },
};

export const Inspector: React.FC = () => {
  const leftTab = useViewportStore((s) => s.leftTab);
  const setInspectorOpen = useViewportStore((s) => s.setInspectorOpen);
  const { title, hint, panel: Panel } = STEP_META[leftTab];

  return (
    <aside id="inspector" className="side-panel left-panel" aria-label={title}>
      <div className="panel-head">
        <div>
          <h2>{title}</h2>
          <p>{hint}</p>
        </div>
        <button
          type="button"
          className="icon-btn"
          aria-label="收起设置面板"
          title="收起"
          onClick={() => setInspectorOpen(false)}
        >
          <PanelLeftClose size={17} />
        </button>
      </div>
      {/* Remount per step so each one starts scrolled to the top */}
      <Panel key={leftTab} />
    </aside>
  );
};
