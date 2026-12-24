import type { FramingKind, JobState, MachineState } from '../api/types';

export const MACHINE_STATE_LABEL: Record<MachineState, string> = {
  DISCONNECTED: '未连接',
  CONNECTING: '握手中',
  IDLE: '就绪',
  JOGGING: '点动',
  FRAMING: '试框',
  RUNNING: '书写中',
  HOLDING: '减速',
  PAUSED: '已暂停',
  PEN_CHANGE: '换笔',
  PAPER_CHANGE: '待换纸',
  ALARM: '告警',
  ESTOPPED: '已急停',
  ERROR: '错误',
};

const FRAMING_LABEL: Record<FramingKind, string> = {
  frame: '试框',
  size_lines: '画标准线段',
  pen_trial: '试写',
  nib_offsets: '画笔尖偏移刻度',
  brush_trial: '试写笔锋',
};

export function machineStateLabel(state: MachineState, framing: FramingKind | null): string {
  return state === 'FRAMING' && framing ? FRAMING_LABEL[framing] : MACHINE_STATE_LABEL[state];
}

export const JOB_STATE_LABEL: Record<JobState, string> = {
  QUEUED: '排队中',
  PREPARING: '准备中',
  STREAMING: '书写中',
  PAUSED: '已暂停',
  PEN_CHANGE: '换笔中',
  WAIT_PAPER: '待换纸',
  COMPLETED: '已完成',
  ABORTED: '已中止',
  FAILED: '已失败',
};

export function machineLedClass(state: MachineState): string {
  switch (state) {
    case 'IDLE':
      return 'led';
    case 'RUNNING':
    case 'CONNECTING':
    case 'JOGGING':
      return 'led running';
    case 'FRAMING':
      return 'led framing';
    case 'HOLDING':
    case 'PAUSED':
    case 'PEN_CHANGE':
    case 'PAPER_CHANGE':
      return 'led warn';
    case 'ALARM':
    case 'ESTOPPED':
    case 'ERROR':
      return 'led danger';
    default:
      return 'led off';
  }
}

/** A job owns the machine, so the document, writer and layout mode must not change. */
export function isJobLockedState(state: MachineState): boolean {
  return (
    state === 'RUNNING' ||
    state === 'HOLDING' ||
    state === 'PAUSED' ||
    state === 'PEN_CHANGE' ||
    state === 'PAPER_CHANGE'
  );
}
