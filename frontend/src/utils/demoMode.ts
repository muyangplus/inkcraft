import { useDocumentLayoutStore } from '../stores/useDocumentLayoutStore';
import { useMachineStore } from '../stores/useMachineStore';
import { useViewportStore } from '../stores/useViewportStore';
import { useWriterStore } from '../stores/useWriterStore';
import { isJobLockedState } from './machineLabels';

export const isDemoWriter = (writer: { builder?: string | null }) =>
  (writer.builder ?? '').includes('generate_demo_writers');

/** Switches the built-in samples on or off. Returns false when a job is using the workspace. */
export function setDemoMode(enabled: boolean): boolean {
  const { setAppMode, pushToast } = useViewportStore.getState();
  const { machineState, setMock } = useMachineStore.getState();
  const { currentDoc, clearDocument, resetToBlankA4 } = useDocumentLayoutStore.getState();
  if (isJobLockedState(machineState)) {
    pushToast('书写任务进行中，请先暂停或停止后再切换模式', 'warn');
    return false;
  }

  if (enabled) {
    setAppMode('demo');
    clearDocument();
    if (machineState === 'DISCONNECTED') setMock(true);
    pushToast('已开启演示模式（空白画布 · 内置示例与 Mock 仿真已在工作区解锁）', 'info');
    return true;
  }

  setAppMode('production');
  if (currentDoc?.is_builtin || currentDoc?.doc_id === 'doc_demo') clearDocument();
  resetToBlankA4();
  if (machineState === 'DISCONNECTED') setMock(false);
  const { writers, activeWriterId, selectWriter } = useWriterStore.getState();
  const current = writers.find((w) => w.writer_id === activeWriterId);
  const own = writers.find((w) => !isDemoWriter(w));
  if (current && isDemoWriter(current) && own) void selectWriter(own.writer_id);
  pushToast('已退出演示模式，恢复纯净标准 A4 实际工作台', 'success');
  return true;
}
