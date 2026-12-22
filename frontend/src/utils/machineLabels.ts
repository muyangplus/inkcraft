import type { JobState, MachineState } from '../api/types';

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
