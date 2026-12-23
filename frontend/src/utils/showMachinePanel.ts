import { useViewportStore } from '../stores/useViewportStore';

/** Opens the machine panel and puts the focus on its connect button, without pressing it. */
export function showMachinePanel(): void {
  useViewportStore.getState().setMachinePanelOpen(true);
  requestAnimationFrame(() => {
    const target = document.querySelector<HTMLElement>('#machine-panel [data-panel-focus]');
    target?.scrollIntoView({ block: 'nearest' });
    target?.focus();
  });
}
