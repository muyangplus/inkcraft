import React, { useRef } from 'react';
import { FileInput, FileText, OctagonAlert, PanelRight } from 'lucide-react';
import { useGlobalShortcuts } from '../../hooks/useGlobalShortcuts';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore, type WorkspaceView } from '../../stores/useViewportStore';
import { AlignmentBadge } from '../hardware/AlignmentCard';
import { machineLedClass, machineStateLabel } from '../../utils/machineLabels';

const VIEWS: Array<{ id: WorkspaceView; label: string; title: string }> = [
  { id: 'canvas', label: '画布', title: '只看手写画布 (Alt+1)' },
  { id: 'split', label: '分屏', title: '左边编辑文稿，右边实时预览手写效果 (Alt+2)' },
  { id: 'editor', label: '文稿', title: '全屏编辑文稿 (Alt+3)' },
];

export const TopCommandBar: React.FC = () => {
  useGlobalShortcuts();

  const fileInputRef = useRef<HTMLInputElement>(null);

  const currentDoc = useDocumentLayoutStore((s) => s.currentDoc);
  const layout = useDocumentLayoutStore((s) => s.layout);
  const openImportPreview = useDocumentLayoutStore((s) => s.openImportPreview);
  const importPreviewLoading = useDocumentLayoutStore((s) => s.importPreviewLoading);
  const composing = useDocumentLayoutStore((s) => s.composing);

  const machineState = useMachineStore((s) => s.machineState);
  const framingKind = useMachineStore((s) => s.framingKind);
  const stateLabel = machineStateLabel(machineState, framingKind);
  const grblState = useMachineStore((s) => s.grblState);
  const mock = useMachineStore((s) => s.mock);
  const wsConnected = useMachineStore((s) => s.wsConnected);
  const wsReconnectAttempt = useMachineStore((s) => s.wsReconnectAttempt);
  const estop = useMachineStore((s) => s.estop);

  const appMode = useViewportStore((s) => s.appMode);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const openSettings = useViewportStore((s) => s.openSettings);
  const workspaceView = useViewportStore((s) => s.workspaceView);
  const setWorkspaceView = useViewportStore((s) => s.setWorkspaceView);
  const machinePanelOpen = useViewportStore((s) => s.machinePanelOpen);
  const setMachinePanelOpen = useViewportStore((s) => s.setMachinePanelOpen);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      void openImportPreview(file);
      e.target.value = '';
    }
  };

  const pageCount = layout?.page_count ?? currentDoc?.page_count ?? 0;
  const docStatus = importPreviewLoading
    ? '读取中…'
    : composing
      ? '排版中…'
      : pageCount > 0
        ? `${pageCount} 页`
        : '';

  return (
    <header className="top-bar">
      <div className="top-left">
        <button
          type="button"
          className="doc-title"
          onClick={() => setLeftTab('document')}
          title="查看和切换文稿"
        >
          <FileText size={16} />
          <span className="doc-title-name">{currentDoc?.source.filename || '未选择文稿'}</span>
          {docStatus && <span className="doc-title-sub">{docStatus}</span>}
        </button>
        <button
          type="button"
          className="btn top-import"
          onClick={() => fileInputRef.current?.click()}
          title="导入 .docx / .pdf / .md / .txt"
        >
          <FileInput size={15} />
          <span>导入</span>
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".docx,.pdf,.txt,.md"
          style={{ display: 'none' }}
          onChange={handleFileChange}
        />
      </div>

      <div className="seg-group" role="group" aria-label="视图">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            className={`seg-btn ${workspaceView === v.id ? 'active' : ''}`}
            aria-pressed={workspaceView === v.id}
            title={v.title}
            onClick={() => setWorkspaceView(v.id)}
          >
            {v.label}
          </button>
        ))}
      </div>

      <div className="top-right">
        {!wsConnected && (
          <span
            className="ws-tag"
            role="status"
            title="与后端的实时连接已断开，正在自动重连；期间界面状态可能不是最新"
          >
            后端断线，重连中 {wsReconnectAttempt || 1}
          </span>
        )}

        <AlignmentBadge />

        {appMode === 'demo' && (
          <button
            type="button"
            className="mock-tag is-demo"
            onClick={() => openSettings('machine')}
            title="演示模式已开启，点击进入设置关闭"
          >
            演示
          </button>
        )}

        {mock && (
          <button
            type="button"
            className="mock-tag"
            onClick={() => openSettings('machine')}
            title="当前连接的是仿真机，不会驱动真实写字机；点击进入设置关闭"
          >
            仿真
          </button>
        )}

        <button
          type="button"
          className={`machine-toggle ${machinePanelOpen ? 'active' : ''}`}
          aria-expanded={machinePanelOpen}
          aria-controls="machine-panel"
          onClick={() => setMachinePanelOpen(!machinePanelOpen)}
          title={`${machinePanelOpen ? '收起' : '打开'}写字机面板 · ${stateLabel} (${machineState}) / GRBL: ${grblState}`}
        >
          <span className={machineLedClass(machineState)} />
          <span className="machine-toggle-label">写字机</span>
          <strong>{stateLabel}</strong>
          <PanelRight size={15} />
        </button>

        <button
          type="button"
          className="btn-estop"
          onClick={() => void estop()}
          title="紧急停止并强制抬笔（写字机运动时也可按 Esc）"
        >
          <OctagonAlert size={17} strokeWidth={2.4} />
          <span>急停</span>
        </button>
      </div>
    </header>
  );
};
