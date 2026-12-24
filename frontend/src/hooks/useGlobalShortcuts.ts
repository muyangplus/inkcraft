import { useEffect } from 'react';
import { isMoveRequested } from '../api/restClient';
import { useAiWritingStore } from '../stores/useAiWritingStore';
import { useDocumentLayoutStore } from '../stores/useDocumentLayoutStore';
import { useMachineStore } from '../stores/useMachineStore';
import { useVersionStore } from '../stores/useVersionStore';
import { useViewportStore, type WorkspaceView } from '../stores/useViewportStore';

const FOCUSABLE =
  'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])';

const VIEW_BY_CODE: Record<string, WorkspaceView> = {
  Digit1: 'canvas',
  Digit2: 'split',
  Digit3: 'editor',
};

function isMachineMoving(): boolean {
  const { machineState: ms, grblState } = useMachineStore.getState();
  if (ms === 'DISCONNECTED' || ms === 'CONNECTING' || ms === 'ESTOPPED') return false;
  if (ms === 'RUNNING' || ms === 'FRAMING' || ms === 'JOGGING' || ms === 'HOLDING') return true;
  if (grblState === 'Run' || grblState === 'Jog' || grblState === 'Home') return true;
  return isMoveRequested();
}

function isTextEntry(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  return (
    el?.tagName === 'INPUT' ||
    el?.tagName === 'TEXTAREA' ||
    el?.tagName === 'SELECT' ||
    Boolean(el?.isContentEditable)
  );
}

/** Closes the topmost dismissable dialog. Returns true if one was closed. */
function closeTopDialog(): boolean {
  const vp = useViewportStore.getState();
  if (vp.formulaEditorTarget) {
    vp.closeFormulaEditor();
    return true;
  }
  switch (vp.activeModal) {
    case null:
    case 'paper-change': // needs explicit operator confirmation
    case 'font-builder': // handles Esc itself while a build is running
    case 'glyph-editor': // asks first when there are unsaved changes
      return false;
    case 'document-import': {
      const doc = useDocumentLayoutStore.getState();
      if (doc.importPreviewCommitting) return false;
      void doc.cancelImportPreview();
      return true;
    }
    default:
      vp.openModal(null);
      return true;
  }
}

/**
 * Shortcuts that must work in every workspace view, including the full-page
 * editor where the canvas stage (and its own key handler) is unmounted.
 * Mount once, in a component that is always rendered.
 */
export function useGlobalShortcuts(): void {
  useEffect(() => {
    // Capture phase: no focused input or open dialog may swallow the E-STOP key.
    const onCapture = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !isMachineMoving()) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      void useMachineStore.getState().estop();
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (closeTopDialog()) e.preventDefault();
        return;
      }

      if (e.key === 'Tab') {
        const box = document.querySelector<HTMLElement>('.modal-backdrop > *');
        if (!box) return;
        const items = Array.from(box.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
          (el) => el.getClientRects().length > 0,
        );
        if (items.length === 0) return;
        const first = items[0];
        const last = items[items.length - 1];
        const active = document.activeElement;
        const outside = !box.contains(active);
        if (e.shiftKey ? outside || active === first : outside || active === last) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
        return;
      }

      // Top-row digits only: Alt with the numeric keypad types characters on Windows
      const view = VIEW_BY_CODE[e.code];
      if (view && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        const vp = useViewportStore.getState();
        if (vp.activeModal || vp.formulaEditorTarget) return;
        e.preventDefault();
        if (!e.repeat) vp.setWorkspaceView(view);
        return;
      }

      if (e.code === 'Digit4' && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        const vp = useViewportStore.getState();
        if (vp.formulaEditorTarget) return;
        if (vp.activeModal !== null && vp.activeModal !== 'history') return;
        e.preventDefault();
        if (!e.repeat) vp.openModal(vp.activeModal === 'history' ? null : 'history');
        return;
      }

      if (e.code === 'KeyA' && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        const vp = useViewportStore.getState();
        if (vp.activeModal || vp.formulaEditorTarget) return;
        e.preventDefault();
        if (!e.repeat) useAiWritingStore.getState().togglePanel();
        return;
      }

      // While the manuscript is on screen; text fields undo typing themselves
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !isTextEntry(e.target)) {
        const key = e.key.toLowerCase();
        if (key !== 'z' && !(key === 'y' && !e.shiftKey)) return;
        const vp = useViewportStore.getState();
        if (vp.activeModal || vp.formulaEditorTarget || vp.workspaceView === 'canvas') return;
        e.preventDefault();
        if (e.repeat) return;
        const { undo, redo } = useVersionStore.getState();
        void (key === 'y' || e.shiftKey ? redo() : undo());
        return;
      }

      // A Chinese keyboard layout may report the full-width question mark
      if ((e.key === '?' || e.key === '？') && !e.repeat && !isTextEntry(e.target)) {
        const vp = useViewportStore.getState();
        if (vp.formulaEditorTarget) return;
        if (vp.activeModal !== null && vp.activeModal !== 'shortcuts') return;
        e.preventDefault();
        vp.openModal(vp.activeModal === 'shortcuts' ? null : 'shortcuts');
        return;
      }

      if (e.code === 'Space' && e.shiftKey && !isTextEntry(e.target)) {
        const vp = useViewportStore.getState();
        if (vp.activeModal || vp.formulaEditorTarget) return;
        e.preventDefault();
        if (e.repeat) return; // holding the keys must not toggle pause/resume
        const m = useMachineStore.getState();
        if (m.machineState === 'RUNNING') void m.pauseJob();
        else if (m.machineState === 'PAUSED') void m.resumeJob();
      }
    };

    window.addEventListener('keydown', onCapture, true);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onCapture, true);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, []);
}
