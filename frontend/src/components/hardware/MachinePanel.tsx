import React, { useEffect } from 'react';
import { PanelRightClose } from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { AlignmentCard } from './AlignmentCard';
import { ConnectionCard } from './ConnectionCard';
import { DroTelemetryCard } from './DroTelemetryCard';
import { JobRecoveryCard } from './JobRecoveryCard';
import { JogControlPad } from './JogControlPad';
import { PhoneAccessCard } from './PhoneAccessCard';

export const MachinePanel: React.FC = () => {
  const open = useViewportStore((s) => s.machinePanelOpen);
  const setOpen = useViewportStore((s) => s.setMachinePanelOpen);
  const machineState = useMachineStore((s) => s.machineState);
  const recoverableJobId = useMachineStore((s) => s.recoverableJob?.job_id ?? null);

  // An unfinished job is only offered here, so never leave it hidden
  useEffect(() => {
    if (recoverableJobId) setOpen(true);
  }, [recoverableJobId, setOpen]);

  if (!open) return null;

  return (
    <aside id="machine-panel" className="side-panel right-panel" aria-label="写字机">
      <div className="panel-head">
        <div>
          <h2>写字机</h2>
          <p>连接、设 0 点和手动移动</p>
        </div>
        <button
          type="button"
          className="icon-btn"
          aria-label="收起写字机面板"
          title="收起"
          onClick={() => setOpen(false)}
        >
          <PanelRightClose size={17} />
        </button>
      </div>
      <div className="panel-scroll">
        <JobRecoveryCard />
        <ConnectionCard />
        {machineState === 'DISCONNECTED' ? (
          <p className="panel-note">连接后，可以在这里设 0 点、移动和抬落笔。</p>
        ) : (
          <>
            <DroTelemetryCard />
            <JogControlPad />
            <AlignmentCard />
          </>
        )}
        <PhoneAccessCard />
      </div>
    </aside>
  );
};
