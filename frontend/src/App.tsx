import React, { useEffect } from 'react';
import { telemetrySocket } from './api/telemetrySocket';
import { QueueModal } from './components/dock/QueueModal';
import { RunDock } from './components/dock/RunDock';
import { SerialDrawer } from './components/dock/SerialDrawer';
import { MachinePanel } from './components/hardware/MachinePanel';
import { PaperChangeModal } from './components/hardware/PaperChangeModal';
import { PenChangePopover } from './components/hardware/PenChangePopover';
import { EstopRecoveryBanner } from './components/layout/EstopRecoveryBanner';
import { GuideStrip } from './components/layout/GuideStrip';
import { HandoffBanner } from './components/layout/HandoffBanner';
import { UpdateBanner } from './components/layout/UpdateBanner';
import { Inspector } from './components/layout/Inspector';
import { NavRail } from './components/layout/NavRail';
import { ToastStack } from './components/layout/ToastStack';
import { TopCommandBar } from './components/layout/TopCommandBar';
import {
  AboutSettingsModal,
  BackupImportModal,
  AutofillModal,
  CalibrationModal,
  AiSettingsModal,
  CopybookModal,
  DocumentEditorPane,
  DocumentImportModal,
  DrawingPadModal,
  DocumentVersionsModal,
  FontBuilderModal,
  FontSupplementModal,
  FormulaEditorModal,
  GlyphBrowserModal,
  GlyphEditorModal,
  GlyphInspectorModal,
  BatchFillModal,
  HandwritingModal,
  HistoryModal,
  PhotoImportModal,
  MachineProfileModal,
  PhoneAccessModal,
  PinyinModal,
  QuickTextModal,
  UpdateModal,
  ShortcutsModal,
  prefetchLazyPanels,
} from './components/lazyPanels';
import { VectorCanvasStage } from './components/stage/VectorCanvasStage';
import { watchComposeAfterJob } from './stores/composeAfterJob';
import { useDocumentLayoutStore } from './stores/useDocumentLayoutStore';
import { useGuideStore, watchGuideSteps } from './stores/useGuideStore';
import { useHandoffStore } from './stores/useHandoffStore';
import { useUpdateStore } from './stores/useUpdateStore';
import { useMachineStore } from './stores/useMachineStore';
import { usePhoneStore } from './stores/usePhoneStore';
import { useQueueStore } from './stores/useQueueStore';
import { useReminderStore } from './stores/useReminderStore';
import { COMPACT_WIDTH, useViewportStore } from './stores/useViewportStore';
import { useWriterStore } from './stores/useWriterStore';
import { watchWorkspaceSession } from './stores/workspaceSession';

export const App: React.FC = () => {
  const inspectorOpen = useViewportStore((s) => s.inspectorOpen);
  const workspaceView = useViewportStore((s) => s.workspaceView);

  useEffect(() => {
    let wasConnectedOnce = false;
    const stopComposeWatch = watchComposeAfterJob();

    telemetrySocket.configure({
      onConnectionChange: (connected, attempt) => {
        useMachineStore.getState().setWsConnection(connected, attempt);
        if (connected && wasConnectedOnce) {
          void useWriterStore.getState().fetchWriters();
          void useMachineStore.getState().fetchProfiles();
          // Events missed while offline (e.g. a paper change) are not replayed.
          void useMachineStore.getState().syncJob();
          void useHandoffStore.getState().syncHandoff();
          void useQueueStore.getState().sync();
          void useUpdateStore.getState().sync();
          void usePhoneStore.getState().sync();
        }
        if (connected) {
          wasConnectedOnce = true;
        }
      },
      onMachineDiscreteChange: (status) => {
        useMachineStore.getState().applyDiscreteStatus(status);
        void useReminderStore.getState().handleAttention(status.attention);
      },
      onJobEvent: (ev) => {
        useMachineStore.getState().handleJobEvent(ev);
        useQueueStore.getState().handleJobEvent(ev);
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
      onWriterChanged: (writerId, contentChanged) => {
        const ws = useWriterStore.getState();
        if (contentChanged) void ws.reloadWriter(writerId);
        if (contentChanged || ws.activeWriterId !== writerId) {
          // A supplemented font is not necessarily the active one, but the layout may still use it.
          if (!contentChanged) ws.setActiveWriterLocal(writerId);
          void useDocumentLayoutStore.getState().composeNow();
        }
      },
      onHandoff: (handoff) => {
        useHandoffStore.getState().setHandoff(handoff);
      },
      onQueueChanged: () => {
        void useQueueStore.getState().sync();
      },
      onUpdateStatus: (status) => {
        useUpdateStore.getState().applyStatus(status);
      },
      onPhoneStatus: (status) => {
        usePhoneStore.getState().applyStatus(status);
      },
      onPhoneAction: (action) => {
        usePhoneStore.getState().announce(action);
      },
      onAlarm: (alarm) => {
        useMachineStore.getState().handleAlarm(alarm);
      },
    });

    telemetrySocket.connect();
    const stopReminders = useReminderStore.getState().start();

    // Before the rest of the start-up, which may store things that make this look like a used browser
    const stopGuide = watchGuideSteps();
    void useGuideStore.getState().begin();

    let disposed = false;
    let stopSession = () => {};

    // Boot initial data (writers, presets, backgrounds, demo doc, ports/profiles)
    void (async () => {
      await Promise.all([
        useWriterStore.getState().fetchWriters(),
        useMachineStore.getState().fetchPorts(),
        useMachineStore.getState().fetchProfiles(),
      ]);
      await useDocumentLayoutStore.getState().bootstrap();
      if (!disposed) stopSession = watchWorkspaceSession(useDocumentLayoutStore);
      await useMachineStore.getState().syncJob(true);
      void useQueueStore.getState().sync();
      useReminderStore.getState().warnIfSoundLocked();
      await useHandoffStore.getState().syncHandoff();
      await usePhoneStore.getState().sync();
      await useUpdateStore.getState().sync();
      await useUpdateStore.getState().announceInstalled();
      prefetchLazyPanels();
    })();

    return () => {
      disposed = true;
      stopSession();
      stopComposeWatch();
      stopGuide();
      stopReminders();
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
        <GuideStrip />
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
      <div className="modal-scrim" />
      <AboutSettingsModal />
      <BackupImportModal />
      <UpdateModal />
      <AiSettingsModal />
      <ShortcutsModal />
      <HistoryModal />
      <BatchFillModal />
      <DocumentImportModal />
      <DocumentVersionsModal />
      <PhotoImportModal />
      <GlyphInspectorModal />
      <FontBuilderModal />
      <FontSupplementModal />
      <AutofillModal />
      <GlyphBrowserModal />
      <GlyphEditorModal />
      <CopybookModal />
      <HandwritingModal />
      <DrawingPadModal />
      <FormulaEditorModal />
      <QuickTextModal />
      <PinyinModal />
      <MachineProfileModal />
      <CalibrationModal />
      <PhoneAccessModal />
      <PaperChangeModal />
      <QueueModal />
      <PenChangePopover />

      <ToastStack />
    </div>
  );
};

export default App;
