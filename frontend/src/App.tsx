import React, { useEffect } from 'react';
import { telemetrySocket } from './api/telemetrySocket';
import { RunDock } from './components/dock/RunDock';
import { SerialDrawer } from './components/dock/SerialDrawer';
import { MachinePanel } from './components/hardware/MachinePanel';
import { PaperChangeModal } from './components/hardware/PaperChangeModal';
import { PenChangePopover } from './components/hardware/PenChangePopover';
import { EstopRecoveryBanner } from './components/layout/EstopRecoveryBanner';
import { HandoffBanner } from './components/layout/HandoffBanner';
import { UpdateBanner } from './components/layout/UpdateBanner';
import { Inspector } from './components/layout/Inspector';
import { NavRail } from './components/layout/NavRail';
import { TopCommandBar } from './components/layout/TopCommandBar';
import {
  AboutSettingsModal,
  DocumentEditorPane,
  DocumentImportModal,
  FontBuilderModal,
  FormulaEditorModal,
  GlyphInspectorModal,
  MachineProfileModal,
  QuickTextModal,
  UpdateModal,
  prefetchLazyPanels,
} from './components/lazyPanels';
import { VectorCanvasStage } from './components/stage/VectorCanvasStage';
import { useDocumentLayoutStore } from './stores/useDocumentLayoutStore';
import { useHandoffStore } from './stores/useHandoffStore';
import { useUpdateStore } from './stores/useUpdateStore';
import { useMachineStore } from './stores/useMachineStore';
import { COMPACT_WIDTH, useViewportStore } from './stores/useViewportStore';
import { useWriterStore } from './stores/useWriterStore';
import { isJobLockedState } from './utils/machineLabels';

export const App: React.FC = () => {
  const inspectorOpen = useViewportStore((s) => s.inspectorOpen);
  const workspaceView = useViewportStore((s) => s.workspaceView);
  const toasts = useViewportStore((s) => s.toasts);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', useViewportStore.getState().theme);

    let wasConnectedOnce = false;
    let recomposeAfterJob = false;
    const unsubscribeMachine = useMachineStore.subscribe((s) => {
      if (!recomposeAfterJob || s.machineState !== 'IDLE') return;
      recomposeAfterJob = false;
      void useDocumentLayoutStore.getState().composeNow();
    });

    telemetrySocket.configure({
      onConnectionChange: (connected, attempt) => {
        useMachineStore.getState().setWsConnection(connected, attempt);
        if (connected && wasConnectedOnce) {
          void useWriterStore.getState().fetchWriters();
          void useMachineStore.getState().fetchProfiles();
          // Events missed while offline (e.g. a paper change) are not replayed.
          void useMachineStore.getState().syncJob();
          void useHandoffStore.getState().syncHandoff();
          void useUpdateStore.getState().sync();
        }
        if (connected) {
          wasConnectedOnce = true;
        }
      },
      onMachineDiscreteChange: (status) => {
        useMachineStore.getState().applyDiscreteStatus(status);
      },
      onJobEvent: (ev) => {
        useMachineStore.getState().handleJobEvent(ev);
      },
      onJobProgressDiscrete: (prog) => {
        // A last report can arrive just after the job ended; it must not bring the job back.
        if (['COMPLETED', 'ABORTED', 'FAILED'].includes(prog.job_state)) return;
        useMachineStore
          .getState()
          .setActiveJobPage(prog.job_id, prog.page_index, prog.page_count, prog.job_state);
        const docStore = useDocumentLayoutStore.getState();
        if (docStore.layout && docStore.currentPageIndex !== prog.page_index) {
          void docStore.setCurrentPageIndex(prog.page_index);
        }
      },
      onTaskProgress: (task) => {
        if (task.kind === 'font_import') {
          useWriterStore.getState().setFontBuildTask(task);
        } else {
          useDocumentLayoutStore.getState().handleTaskProgress(task);
        }
      },
      onWriterChanged: (writerId) => {
        const ws = useWriterStore.getState();
        if (ws.activeWriterId !== writerId) {
          ws.setActiveWriterLocal(writerId);
          if (isJobLockedState(useMachineStore.getState().machineState)) {
            // E.g. a font build that finishes while writing. The canvas, frame checks and paper
            // changes must keep using the layout that is being written.
            recomposeAfterJob = true;
            return;
          }
          void useDocumentLayoutStore.getState().composeNow(writerId);
        }
      },
      onHandoff: (handoff) => {
        useHandoffStore.getState().setHandoff(handoff);
      },
      onUpdateStatus: (status) => {
        useUpdateStore.getState().applyStatus(status);
      },
      onAlarm: (alarm) => {
        useMachineStore.getState().handleAlarm(alarm);
      },
    });

    telemetrySocket.connect();

    // Boot initial data (writers, presets, backgrounds, demo doc, ports/profiles)
    void (async () => {
      await Promise.all([
        useWriterStore.getState().fetchWriters(),
        useMachineStore.getState().fetchPorts(),
        useMachineStore.getState().fetchProfiles(),
      ]);
      await useDocumentLayoutStore.getState().bootstrap();
      await useMachineStore.getState().syncJob();
      await useHandoffStore.getState().syncHandoff();
      await useUpdateStore.getState().sync();
      await useUpdateStore.getState().announceInstalled();
      prefetchLazyPanels();
    })();

    return () => {
      unsubscribeMachine();
      telemetrySocket.disconnect();
    };
  }, []);

  // Floating panels would cover the whole stage if the window shrinks with both open
  useEffect(() => {
    const compact = window.matchMedia(`(max-width: ${COMPACT_WIDTH}px)`);
    const onChange = () => {
      const vp = useViewportStore.getState();
      if (compact.matches && vp.inspectorOpen && vp.machinePanelOpen) {
        useViewportStore.setState({ inspectorOpen: false });
      }
    };
    compact.addEventListener('change', onChange);
    return () => compact.removeEventListener('change', onChange);
  }, []);

  return (
    <div className="app-shell">
      <NavRail />
      <TopCommandBar />
      <div className="banner-area">
        <EstopRecoveryBanner />
        <HandoffBanner />
        <UpdateBanner />
      </div>

      <div className={`workspace view-${workspaceView}`}>
        {inspectorOpen && <Inspector />}
        {(workspaceView === 'split' || workspaceView === 'editor') && <DocumentEditorPane />}
        {workspaceView !== 'editor' && <VectorCanvasStage />}
        <MachinePanel />
      </div>

      <div className="bottom-area">
        <SerialDrawer />
        <RunDock />
      </div>

      {/* Modals & Safety Overlays */}
      <AboutSettingsModal />
      <UpdateModal />
      <DocumentImportModal />
      <GlyphInspectorModal />
      <FontBuilderModal />
      <FormulaEditorModal />
      <QuickTextModal />
      <MachineProfileModal />
      <PaperChangeModal />
      <PenChangePopover />

      {/* Toast Stack */}
      {toasts.length > 0 && (
        <div className="toast-stack" role="status" aria-live="polite">
          {toasts.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`toast-item ${t.tone}`}
              title="点击关闭"
              onClick={() => useViewportStore.getState().dismissToast(t.id)}
            >
              {t.message}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

export default App;
