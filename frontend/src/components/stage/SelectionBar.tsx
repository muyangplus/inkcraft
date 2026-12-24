import React from 'react';
import { X } from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';
import { usePageSelection, useSelectionStore, type SelectMode } from '../../stores/useSelectionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { isJobLockedState } from '../../utils/machineLabels';

const MODES: Array<{ mode: SelectMode; label: string; title: string }> = [
  { mode: 'replace', label: '重选', title: '新框选的内容代替原来选中的' },
  { mode: 'add', label: '加选', title: '在已选中的内容上再加，也可按住 Shift 框选' },
  { mode: 'remove', label: '减选', title: '从已选中的内容中去掉，也可按住 Alt 框选' },
];

/** Says what the select tool does and what is selected, at the lower edge of the canvas. */
export const SelectionBar: React.FC = () => {
  const selecting = useViewportStore((s) => s.stageTool === 'select');
  const writing = useMachineStore((s) => s.activeJobId !== null || isJobLockedState(s.machineState));
  const mode = useSelectionStore((s) => s.mode);
  const setMode = useSelectionStore((s) => s.setMode);
  const clear = useSelectionStore((s) => s.clear);
  const selection = usePageSelection();

  if (!selecting) return null;
  if (writing) {
    return (
      <div className="stage-tip" role="status">
        正在书写，写完后才能框选
      </div>
    );
  }
  return (
    <div className="selection-bar" role="toolbar" aria-label="选择要写的内容">
      <span role="status">
        {selection ? `已选 ${selection.strokes.length} 笔` : '拖动鼠标，框住要写的几行或一块'}
      </span>
      <div className="selection-modes">
        {MODES.map((m) => (
          <button
            key={m.mode}
            type="button"
            className={`tool-toggle ${mode === m.mode ? 'on' : ''}`}
            aria-pressed={mode === m.mode}
            title={m.title}
            onClick={() => setMode(m.mode)}
          >
            {m.label}
          </button>
        ))}
      </div>
      {selection && (
        <button type="button" className="btn btn-sm" onClick={clear}>
          <X size={13} /> 清除
        </button>
      )}
    </div>
  );
};
