import React, { useEffect, useState } from 'react';
import { useViewportStore, type ViewportState } from '../stores/useViewportStore';

/**
 * On-demand panels: kept out of the startup bundle, prefetched once the browser is idle.
 *
 * `PaperChangeModal`, `QueueModal` and `PenChangePopover` are deliberately NOT here: they are needed in the
 * middle of writing and must never depend on fetching another file.
 */

const prefetchers: Array<() => Promise<unknown>> = [];

function lazyPanel(
  load: () => Promise<React.FC>,
  isOpen: (s: ViewportState) => boolean,
  onLoadError: () => void,
): React.FC {
  let loaded: React.FC | null = null;
  let pending: Promise<React.FC> | null = null;

  // Unlike React.lazy, a failed download is not cached, so reopening the panel retries it.
  const ensure = (): Promise<React.FC> => {
    pending ??= load().then(
      (component) => (loaded = component),
      (err: unknown) => {
        pending = null;
        throw err;
      },
    );
    return pending;
  };
  prefetchers.push(ensure);

  return function LazyPanel() {
    const open = useViewportStore(isOpen);
    // Stay mounted after the first open so unsaved form drafts survive closing the panel.
    const [Panel, setPanel] = useState<React.FC | null>(null);

    useEffect(() => {
      if (!open || Panel) return;
      let cancelled = false;
      ensure().then(
        (component) => {
          if (!cancelled) setPanel(() => component);
        },
        () => {
          if (cancelled) return;
          useViewportStore.getState().pushToast('面板加载失败，请重试或刷新页面', 'error');
          onLoadError();
        },
      );
      return () => {
        cancelled = true;
      };
    }, [open, Panel]);

    const Ready = Panel ?? (open ? loaded : null);
    return Ready ? <Ready /> : null;
  };
}

const closeModal = () => useViewportStore.getState().openModal(null);

export const AboutSettingsModal = lazyPanel(
  () => import('./layout/AboutSettingsModal').then((m) => m.AboutSettingsModal),
  (s) => s.activeModal === 'about',
  closeModal,
);
export const BackupImportModal = lazyPanel(
  () => import('./layout/BackupImportModal').then((m) => m.BackupImportModal),
  (s) => s.activeModal === 'backup-import',
  closeModal,
);
export const UpdateModal = lazyPanel(
  () => import('./layout/UpdateModal').then((m) => m.UpdateModal),
  (s) => s.activeModal === 'update',
  closeModal,
);
export const AiSettingsModal = lazyPanel(
  () => import('./layout/AiSettingsModal').then((m) => m.AiSettingsModal),
  (s) => s.activeModal === 'ai-settings',
  closeModal,
);
export const ShortcutsModal = lazyPanel(
  () => import('./layout/ShortcutsModal').then((m) => m.ShortcutsModal),
  (s) => s.activeModal === 'shortcuts',
  closeModal,
);
export const HistoryModal = lazyPanel(
  () => import('./layout/HistoryModal').then((m) => m.HistoryModal),
  (s) => s.activeModal === 'history',
  closeModal,
);
export const BatchFillModal = lazyPanel(
  () => import('./studio/BatchFillModal').then((m) => m.BatchFillModal),
  (s) => s.activeModal === 'batch-fill',
  closeModal,
);
export const DocumentImportModal = lazyPanel(
  () => import('./studio/DocumentImportModal').then((m) => m.DocumentImportModal),
  (s) => s.activeModal === 'document-import',
  closeModal,
);
export const DocumentVersionsModal = lazyPanel(
  () => import('./editor/DocumentVersionsModal').then((m) => m.DocumentVersionsModal),
  (s) => s.activeModal === 'document-versions',
  closeModal,
);
export const PhotoImportModal = lazyPanel(
  () => import('./studio/PhotoImportModal').then((m) => m.PhotoImportModal),
  (s) => s.activeModal === 'photo-import',
  closeModal,
);
export const GlyphInspectorModal = lazyPanel(
  () => import('./studio/GlyphInspectorModal').then((m) => m.GlyphInspectorModal),
  (s) => s.activeModal === 'glyph-inspector',
  closeModal,
);
export const FontBuilderModal = lazyPanel(
  () => import('./studio/FontBuilderModal').then((m) => m.FontBuilderModal),
  (s) => s.activeModal === 'font-builder',
  closeModal,
);
export const FontSupplementModal = lazyPanel(
  () => import('./studio/supplement/FontSupplementModal').then((m) => m.FontSupplementModal),
  (s) => s.activeModal === 'font-supplement',
  closeModal,
);
export const AutofillModal = lazyPanel(
  () => import('./studio/autofill/AutofillModal').then((m) => m.AutofillModal),
  (s) => s.activeModal === 'font-autofill',
  closeModal,
);
export const GlyphBrowserModal = lazyPanel(
  () => import('./studio/glyphs/GlyphBrowserModal').then((m) => m.GlyphBrowserModal),
  (s) => s.activeModal === 'glyph-browser',
  closeModal,
);
export const GlyphEditorModal = lazyPanel(
  () => import('./studio/glyph-editor/GlyphEditorModal').then((m) => m.GlyphEditorModal),
  (s) => s.activeModal === 'glyph-editor',
  closeModal,
);
export const CopybookModal = lazyPanel(
  () => import('./studio/copybook/CopybookModal').then((m) => m.CopybookModal),
  (s) => s.activeModal === 'copybook',
  closeModal,
);
export const HandwritingModal = lazyPanel(
  () => import('./studio/handwriting/HandwritingModal').then((m) => m.HandwritingModal),
  (s) => s.activeModal === 'handwriting',
  closeModal,
);
export const DrawingPadModal = lazyPanel(
  () => import('./studio/drawings/DrawingPadModal').then((m) => m.DrawingPadModal),
  (s) => s.activeModal === 'drawing-pad',
  closeModal,
);
export const QuickTextModal = lazyPanel(
  () => import('./studio/QuickTextModal').then((m) => m.QuickTextModal),
  (s) => s.activeModal === 'quick-text',
  closeModal,
);
export const PinyinModal = lazyPanel(
  () => import('./studio/pinyin/PinyinModal').then((m) => m.PinyinModal),
  (s) => s.activeModal === 'pinyin',
  closeModal,
);
export const MachineProfileModal = lazyPanel(
  () => import('./hardware/MachineProfileModal').then((m) => m.MachineProfileModal),
  (s) => s.activeModal === 'machine-profile',
  closeModal,
);
export const CalibrationModal = lazyPanel(
  () => import('./hardware/CalibrationModal').then((m) => m.CalibrationModal),
  (s) => s.activeModal === 'calibration',
  closeModal,
);
export const PhoneAccessModal = lazyPanel(
  () => import('./hardware/PhoneAccessModal').then((m) => m.PhoneAccessModal),
  (s) => s.activeModal === 'phone',
  closeModal,
);
export const FormulaEditorModal = lazyPanel(
  () => import('./editor/FormulaEditorModal').then((m) => m.FormulaEditorModal),
  (s) => s.formulaEditorTarget !== null,
  () => useViewportStore.getState().closeFormulaEditor(),
);
export const DocumentEditorPane = lazyPanel(
  () => import('./editor/DocumentEditorPane').then((m) => m.DocumentEditorPane),
  (s) => s.workspaceView !== 'canvas',
  () => useViewportStore.getState().setWorkspaceView('canvas'),
);

/** Warm the cache after startup so panels open instantly; errors surface only on real use. */
export function prefetchLazyPanels(): void {
  const run = () => prefetchers.forEach((ensure) => void ensure().catch(() => undefined));
  if ('requestIdleCallback' in window) {
    window.requestIdleCallback(run, { timeout: 5000 });
  } else {
    setTimeout(run, 2000);
  }
}
