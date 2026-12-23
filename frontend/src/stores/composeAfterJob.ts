import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';

/** Makes the layout again once the job is over during which something changed. */
export function watchComposeAfterJob(): () => void {
  return useMachineStore.subscribe(({ machineState, activeJobId, busyAction }) => {
    const { composeAfterJob, composeNow } = useDocumentLayoutStore.getState();
    if (!composeAfterJob || activeJobId !== null || busyAction === 'startJob') return;
    // Not after an alarm or E-Stop yet: the sheet may still be continued from its breakpoint.
    if (machineState === 'IDLE' || machineState === 'DISCONNECTED') void composeNow();
  });
}
