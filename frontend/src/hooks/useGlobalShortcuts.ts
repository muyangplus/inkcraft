import { useEffect } from 'react';
import { useDocumentLayoutStore } from '../stores/useDocumentLayoutStore';
import { useMachineStore } from '../stores/useMachineStore';
import { useViewportStore } from '../stores/useViewportStore';

const FOCUSABLE =
  'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])';

function isMachineMoving(): boolean {
  const ms = useMachineStore.getState().machineState;
  return ms === 'RUNNING' || ms === 'FRAMING' || ms === 'JOGGING' || ms === 'HOLDING';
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
