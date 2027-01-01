import { create } from 'zustand';
import { restClient } from '../api/restClient';
import { telemetrySocket } from '../api/telemetrySocket';
import type {
  AlarmEventData,
  FramingKind,
  GrblState,
  JobEventData,
  JobPen,
  JobState,
  MachineProfile,
  MachineState,
  MachineStatusData,
  RecoverableJob,
  SerialPortInfo,
  WorkZero,
} from '../api/types';
import { duplexOrder } from '../utils/duplex';
import { isJobLockedState } from '../utils/machineLabels';
import { remakeCleanedLayout } from './cleanedLayout';
import { telemetryBus } from './telemetryBus';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useSelectionStore } from './useSelectionStore';
import { useViewportStore } from './useViewportStore';

const MOCK_PORT: SerialPortInfo = {
  device: 'MOCK',
  description: 'Mock GRBL 1.1 仿真串口',
  hwid: '',
  vid: null,
  pid: null,
  adapter: '',
  recommended: false,
};

const FALLBACK_PROFILE: MachineProfile = {
  profile_id: 'corexy_servo_a4',
  name: 'CoreXY A4 舵机写字机 (GRBL 1.1)',
  port: 'auto',
  baud: 115200,
  pen: {
    mode: 'servo',
    servo_up: 'M5',
    servo_down: 'M3 S90',
    dwell_ms: 120,
    z_up_mm: 4.0,
    z_down_mm: 0.0,
    z_feed: 1200,
    down_delay_ms: 0,
    up_delay_ms: 0,
    laser_power: 1000,
    brush: {
      enabled: false,
      start_lift_mm: 0.3,
      end_lift_mm: 0.6,
      turn_press_mm: 0.15,
      ramp_mm: 1.5,
    },
  },
  workspace_mm: { x: 220, y: 310 },
  pen_change_pos_mm: { x: 10, y: 10 },
  paper_change_pos_mm: { x: 0, y: 0 },
  origin: 'top_left',
  x_axis: 'auto',
  y_axis: 'auto',
  swap_xy: false,
  invert_x: false,
  invert_y: false,
  offset_mm: { x: 0, y: 0 },
  feed_draw: 2400,
  feed_travel: 5000,
  jog_feed: 3000,
  status_hz: 10,
  rx_buffer: 128,
  rotation_deg: 0,
  z_jog_step_mm: 1,
  stream_mode: 'char_count',
  auto_zero_on_start: false,
  sleep_after_job: false,
  legacy_grbl: false,
  start_gcode: '',
  end_gcode: '',
  macros: [],
  grbl_expected: {},
  previous_steps: {},
  pen_offsets_mm: {},
};

/** Fill fields that older backends / stored profiles may lack. */
export function normalizeMachineProfile(p: Partial<MachineProfile>): MachineProfile {
  return {
    ...FALLBACK_PROFILE,
    ...p,
    pen: { ...FALLBACK_PROFILE.pen, ...p.pen },
    offset_mm: { ...FALLBACK_PROFILE.offset_mm, ...p.offset_mm },
    grbl_expected: { ...(p.grbl_expected ?? {}) },
    macros: [...(p.macros ?? [])],
  } as MachineProfile;
}

/** COM numbers change between USB sockets, so "auto" is the default port. */
export const AUTO_PORT = 'auto';

const DISMISSED_JOB_KEY = 'inkcraft.dismissedRecoverableJob';

function readDismissedJobId(): string | null {
  try {
    return window.localStorage.getItem(DISMISSED_JOB_KEY);
  } catch {
    return null;
  }
}

export interface MachineStoreState {
  // WebSocket link state
  wsConnected: boolean;
  wsReconnectAttempt: number;

  // Low-frequency discrete machine & job states
  machineState: MachineState;
  jobState: JobState | null;
  grblState: GrblState;
  pen: 'up' | 'down';
  mock: boolean;
  alarmCode: string | number | null;
  lastAlarmMessage: string | null;
  /** 'stale': the firmware steps changed, so the pen has to be zeroed again. */
  workZero: WorkZero;
  /** What a FRAMING machine is doing: only 'frame' follows the page outline. */
  framingKind: FramingKind | null;
  /** Pages are placed by two marks on the sheet, see useAlignmentStore. */
  aligned: boolean;
  alignmentMarks: number;

  // Active job metadata
  activeJobId: string | null;
  activeJobPageIndex: number;
  activeJobPageCount: number;
  /** Last job that ended early and can be continued, unless the user dismissed it. */
  recoverableJob: RecoverableJob | null;
  /** Multi-colour jobs: the pen in use or, while halted, the one needed to go on. */
  jobPen: JobPen | null;
  /** Whether `jobPen` still has to be put in. */
  jobPenChange: boolean;

  // Connection form
  ports: SerialPortInfo[];
  selectedPort: string;
  baud: number;
  profiles: MachineProfile[];
  activeProfileId: string;
  jogStepMm: 0.1 | 1 | 10 | 50;
  busyAction: string | null;

  // Actions
  setWsConnection: (connected: boolean, attempt: number) => void;
  applyDiscreteStatus: (status: MachineStatusData) => void;
  handleJobEvent: (event: JobEventData) => void;
  handleAlarm: (alarm: AlarmEventData) => void;
  setActiveJobPage: (jobId: string, pageIndex: number, pageCount: number, jobState: JobState) => void;

  fetchPorts: () => Promise<void>;
  fetchProfiles: () => Promise<void>;
  saveProfile: (profile: MachineProfile) => Promise<void>;
  /** Take over a profile the backend has changed itself. */
  adoptProfile: (profile: MachineProfile) => void;
  jogZ: (dz: number) => Promise<void>;
  runMacro: (index: number) => Promise<void>;

  setSelectedPort: (port: string) => void;
  setBaud: (baud: number) => void;
  setActiveProfileId: (profileId: string) => void;
  setMock: (mock: boolean) => void;
  setJogStepMm: (step: 0.1 | 1 | 10 | 50) => void;

  connect: () => Promise<void>;
  disconnect: () => Promise<void>;
  jog: (dx: number, dy: number) => Promise<void>;
  cancelJog: () => Promise<void>;
  zeroXY: () => Promise<void>;
  zeroZ: () => Promise<void>;
  gotoZero: () => Promise<void>;
  moveTo: (x: number, y: number, feed?: number, space?: 'machine' | 'page') => Promise<void>;
  moveToStart: (layoutId: string, pageIndex: number) => Promise<void>;
  home: () => Promise<void>;
  sendRawCommand: (command: string) => Promise<string[]>;
  setPen: (state: 'up' | 'down') => Promise<void>;
  testPenOverride: (
    state: 'up' | 'down',
    overrides?: { overrideCmd?: string; overrideZMm?: number; overrideZFeed?: number },
  ) => Promise<void>;
  /** `selection`: go round these strokes only. */
  frameCheck: (layoutId: string, pageIndex: number, selection?: number[] | null) => Promise<void>;
  unlock: () => Promise<void>;
  estop: () => Promise<void>;

  startJob: (
    layoutId: string,
    pageIndices: number[],
    startPageIndex?: number,
    duplex?: boolean,
    /** Write only these strokes of the only page. */
    selection?: number[] | null,
  ) => Promise<void>;
  /**
   * Re-read the live or interrupted job after a page reload, reconnect, or interruption.
   * `restoreSettings`: this page was just opened, so the settings on it are not the user's yet.
   */
  syncJob: (restoreSettings?: boolean) => Promise<void>;
  moveToBreakpoint: (strokeIndex: number) => Promise<void>;
  recoverJob: (strokeIndex: number) => Promise<void>;
  dismissRecoverableJob: () => void;
  pauseJob: () => Promise<void>;
  resumeJob: () => Promise<void>;
  enterPenChange: () => Promise<void>;
  confirmPaperReady: (pageIndex: number) => Promise<void>;
  abortJob: () => Promise<void>;

  getActiveProfile: () => MachineProfile;
}

/**
 * Job events received so far. An event can overtake the response to the request that caused it, and
 * so can the next ones: a response is only news while no event has come in since the request.
 */
let jobEvents = 0;

/** Notes the events so far; afterwards tells whether the job just started has ended again already. */
export function watchJobStart(): (jobId: string) => boolean {
  const seen = jobEvents;
  return (jobId) => jobEvents !== seen && useMachineStore.getState().activeJobId !== jobId;
}

export const useMachineStore = create<MachineStoreState>((set, get) => ({
  wsConnected: false,
  wsReconnectAttempt: 0,

  machineState: 'DISCONNECTED',
  jobState: null,
  grblState: 'Idle',
  pen: 'up',
  mock: false,
  alarmCode: null,
  lastAlarmMessage: null,
  workZero: 'unknown',
  framingKind: null,
  aligned: false,
  alignmentMarks: 0,

  activeJobId: null,
  activeJobPageIndex: 0,
  activeJobPageCount: 1,
  recoverableJob: null,
  jobPen: null,
  jobPenChange: false,

  ports: [MOCK_PORT],
  selectedPort: AUTO_PORT,
  baud: 115200,
  profiles: [FALLBACK_PROFILE],
  activeProfileId: FALLBACK_PROFILE.profile_id,
  jogStepMm: 10,
  busyAction: null,

  setWsConnection: (wsConnected, wsReconnectAttempt) =>
    set({ wsConnected, wsReconnectAttempt }),

  applyDiscreteStatus: (status) => {
    set((s) => ({
      machineState: status.machine_state,
      jobState: status.job_state,
      grblState: status.grbl_state,
      pen: status.pen,
      mock: status.mock,
      alarmCode: status.alarm_code,
      workZero: status.work_zero,
      framingKind: status.framing_kind,
      aligned: status.aligned,
      alignmentMarks: status.alignment_marks,
      lastAlarmMessage:
        status.machine_state === 'IDLE' ? null : s.lastAlarmMessage,
    }));
    const vp = useViewportStore.getState();
    if (status.machine_state === 'PEN_CHANGE') {
      vp.setPenChangeOpen(true);
    } else if (vp.penChangeOpen) {
      vp.setPenChangeOpen(false);
    }
  },

  handleJobEvent: (ev) => {
    jobEvents += 1;
    const vp = useViewportStore.getState();
    if (ev.pen !== undefined) set({ jobPen: ev.pen, jobPenChange: ev.pen_change ?? false });
    switch (ev.event) {
      case 'started':
        set({
          activeJobId: ev.job_id,
          jobState: 'STREAMING',
          activeJobPageIndex: ev.page_index,
          recoverableJob: null,
        });
        vp.closePaperChangeModal();
        vp.pushToast(ev.message, 'info');
        break;
      case 'paused':
        set({ jobState: 'PAUSED' });
        vp.pushToast('作业已平滑暂停并抬笔', 'warn');
        break;
      case 'pen_change_ready':
        set({ jobState: 'PEN_CHANGE', machineState: 'PEN_CHANGE' });
        vp.setPenChangeOpen(true);
        vp.pushToast(ev.pen_change ? ev.message : '写字机已到达换笔安全泊位', 'warn');
        break;
      case 'resumed':
        set({ jobState: 'STREAMING' });
        vp.setPenChangeOpen(false);
        vp.pushToast('已回位落笔，继续书写', 'success');
        break;
      case 'page_done':
        vp.pushToast(`第 ${ev.page_index + 1} 页书写完成`, 'success');
        break;
      case 'paper_change_required':
        set({
          activeJobId: ev.job_id,
          jobState: 'WAIT_PAPER',
          machineState: 'PAPER_CHANGE',
          activeJobPageIndex: ev.page_index,
        });
        vp.openPaperChangeModal(
          ev.page_index,
          ev.completed_page_index ?? Math.max(0, ev.page_index - 1),
          ev.sheet ?? null,
        );
        break;
      case 'job_done':
        set({ jobState: 'COMPLETED', activeJobId: null });
        telemetryBus.publishProgress(null);
        vp.setPenChangeOpen(false);
        vp.closePaperChangeModal();
        vp.pushToast(
          ev.next_in_queue
            ? `这份已写完。换好纸后，再开始队列里的「${ev.next_in_queue}」`
            : '全部页面书写完成！笔头已安全归位',
          'success',
        );
        break;
      case 'aborted':
        set({ jobState: 'ABORTED', activeJobId: null });
        telemetryBus.publishProgress(null);
        vp.setPenChangeOpen(false);
        vp.closePaperChangeModal();
        vp.pushToast('作业已中止并抬笔归位', 'warn');
        void get().syncJob();
        break;
      case 'failed':
        set({ jobState: 'FAILED', activeJobId: null });
        telemetryBus.publishProgress(null);
        vp.closePaperChangeModal();
        vp.pushToast(`作业异常终止: ${ev.message}`, 'error');
        void get().syncJob();
        break;
      case 'estop':
        set({
          machineState: 'ESTOPPED',
          jobState: 'ABORTED',
          activeJobId: null,
          lastAlarmMessage: ev.message,
        });
        telemetryBus.publishProgress(null);
        vp.setPenChangeOpen(false);
        vp.closePaperChangeModal();
        vp.pushToast('已触发紧急停止 (0x18 + 抬笔)', 'error');
        void get().syncJob();
        break;
      case 'alarm':
        set({
          machineState: 'ALARM',
          activeJobId: null,
          alarmCode: ev.code ?? 'ALARM',
          lastAlarmMessage: ev.message,
        });
        telemetryBus.publishProgress(null);
        vp.setPenChangeOpen(false);
        vp.closePaperChangeModal();
        vp.pushToast(`机台告警: ${ev.message}`, 'error');
        void get().syncJob();
        break;
      default:
        break;
    }
  },

  handleAlarm: (alarm) => {
    // A notice for the operator; the machine itself is fine.
    if (alarm.code === 'ALIGNMENT_CLEARED') {
      useViewportStore.getState().pushToast(alarm.message, 'warn');
      return;
    }
    set({
      alarmCode: alarm.code,
      lastAlarmMessage: alarm.message,
      ...(alarm.code === 'STOP_FAILED' && { machineState: 'ERROR' as const }),
    });
    const tone = alarm.severity === 'critical' ? 'error' : alarm.severity === 'warn' ? 'warn' : 'info';
    useViewportStore.getState().pushToast(`[${alarm.code}] ${alarm.message}`, tone);
  },

  setActiveJobPage: (activeJobId, activeJobPageIndex, activeJobPageCount, jobState) =>
    set({ activeJobId, activeJobPageIndex, activeJobPageCount, jobState }),

  fetchPorts: async () => {
    try {
      const res = await restClient.listPorts();
      const ports = res.ports.length
        ? res.ports
        : [MOCK_PORT];
      set((s) => ({
        ports,
        selectedPort:
          s.selectedPort === AUTO_PORT ||
          s.selectedPort === 'MOCK' ||
          ports.some((p) => p.device === s.selectedPort)
            ? s.selectedPort
            : AUTO_PORT,
      }));
    } catch {
      // keep existing fallback
    }
  },

  fetchProfiles: async () => {
    try {
      const res = await restClient.listProfiles();
      if (res.profiles.length > 0) {
        res.profiles = res.profiles.map(normalizeMachineProfile);
        const activeId = res.active_profile_id || res.profiles[0].profile_id;
        const active = res.profiles.find((p) => p.profile_id === activeId) ?? res.profiles[0];
        set({
          profiles: res.profiles,
          activeProfileId: active.profile_id,
          baud: active.baud || 115200,
        });
      }
    } catch {
      // keep fallback profile
    }
  },

  saveProfile: async (profile) => {
    try {
      const res = await restClient.updateProfile(profile.profile_id, profile);
      const saved = normalizeMachineProfile(res.profile);
      set((s) => ({
        profiles: s.profiles.some((p) => p.profile_id === saved.profile_id)
          ? s.profiles.map((p) => (p.profile_id === saved.profile_id ? saved : p))
          : [...s.profiles, saved],
        activeProfileId: saved.profile_id,
        baud: saved.baud,
      }));
      // A job keeps the parameters it was started with, and the machine takes new ones only when idle.
      if (get().activeJobId !== null || isJobLockedState(get().machineState)) {
        useViewportStore.getState().pushToast('机台档案已保存；正在书写，重新连接写字机后生效', 'info');
      } else {
        useViewportStore.getState().pushToast('机台档案已保存', 'success');
      }
    } catch (err) {
      useViewportStore.getState().pushToast(
        `保存机台档案失败: ${err instanceof Error ? err.message : String(err)}`,
        'error',
      );
      throw err;
    }
  },

  adoptProfile: (profile) => {
    const saved = normalizeMachineProfile(profile);
    set((s) => ({
      profiles: s.profiles.map((p) => (p.profile_id === saved.profile_id ? saved : p)),
    }));
  },

  jogZ: async (dz) => {
    const profile = get().getActiveProfile();
    try {
      await restClient.jogMachine(0, 0, profile.pen.z_feed || 1200, dz);
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`Z 点动失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  runMacro: async (index) => {
    set({ busyAction: `macro-${index}` });
    try {
      const res = await restClient.runMachineMacro(index);
      useViewportStore.getState().pushToast(`已执行宏「${res.macro}」(${res.lines.length} 行)`, 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`执行宏失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  setSelectedPort: (selectedPort) => set({ selectedPort }),
  setBaud: (baud) => set({ baud }),
  setActiveProfileId: (activeProfileId) => {
    const profile = get().profiles.find((p) => p.profile_id === activeProfileId);
    set({ activeProfileId, baud: profile?.baud ?? get().baud });
  },
  setMock: (mock) =>
    set((s) => ({
      mock,
      selectedPort: mock ? 'MOCK' : s.selectedPort === 'MOCK' ? AUTO_PORT : s.selectedPort,
    })),
  setJogStepMm: (jogStepMm) => set({ jogStepMm }),

  connect: async () => {
    const { selectedPort, baud, activeProfileId, mock } = get();
    set({ busyAction: 'connect', machineState: 'CONNECTING' });
    try {
      const res = await restClient.connectMachine({
        port: mock ? 'MOCK' : selectedPort,
        baud,
        profile_id: activeProfileId,
        mock,
      });
      set({
        machineState: res.machine_state,
        activeProfileId: res.profile_id,
        mock: res.mock,
        alarmCode: null,
        lastAlarmMessage: null,
      });
      useViewportStore
        .getState()
        .pushToast(
          res.mock ? '已连接 Mock GRBL 仿真机台' : `已连接串口 ${res.port ?? selectedPort}`,
          'success',
        );
    } catch (err) {
      set({ machineState: 'ERROR' });
      useViewportStore
        .getState()
        .pushToast(`连接失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  disconnect: async () => {
    set({ busyAction: 'disconnect' });
    try {
      await restClient.disconnectMachine();
      set({ machineState: 'DISCONNECTED', jobState: null, activeJobId: null });
      telemetryBus.publishProgress(null);
      useViewportStore.getState().pushToast('已断开 GRBL 连接', 'info');
      void get().syncJob();
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`断开失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  jog: async (dx, dy) => {
    const profile = get().getActiveProfile();
    const feed = profile.jog_feed || 3000;
    // Prefer low-latency WebSocket channel; fall back to REST if WS closed
    if (!telemetrySocket.sendJog(dx, dy, feed)) {
      try {
        await restClient.jogMachine(dx, dy, feed);
      } catch (err) {
        useViewportStore
          .getState()
          .pushToast(`点动失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    }
  },

  cancelJog: async () => {
    telemetrySocket.sendJogCancel();
    try {
      await restClient.cancelJog();
    } catch {
      // ignore
    }
  },

  zeroXY: async () => {
    try {
      await restClient.zeroMachine(['X', 'Y']);
      useViewportStore.getState().pushToast('已设当前点为工作原点 (G92 X0 Y0)', 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`归零失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  zeroZ: async () => {
    try {
      await restClient.zeroMachine(['Z']);
      useViewportStore.getState().pushToast('已把当前笔尖高度设为 Z 0 点', 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`设 Z 0 点失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  gotoZero: async () => {
    set({ busyAction: 'gotoZero' });
    try {
      await restClient.gotoZeroMachine();
      set({ pen: 'up' });
      useViewportStore.getState().pushToast('已抬笔并回到工作原点 (X0, Y0)', 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`回原点失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  moveTo: async (x, y, feed, space = 'machine') => {
    set({ busyAction: 'moveTo' });
    try {
      const res = await restClient.moveToMachine(x, y, feed, true, space);
      set({ pen: 'up' });
      useViewportStore
        .getState()
        .pushToast(`已抬笔移至 (${res.target.x}, ${res.target.y}) mm`, 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`定位移动失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  moveToStart: async (layoutId, pageIndex) => {
    set({ busyAction: 'moveToStart' });
    try {
      const res = await restClient.moveToStartMachine(layoutId, pageIndex);
      set({ pen: 'up' });
      const label =
        res.source === 'resume_breakpoint'
          ? `已抬笔移至续写断点 #${res.stroke_index + 1}`
          : `已抬笔移至 P${pageIndex + 1} 书写起点`;
      useViewportStore
        .getState()
        .pushToast(`${label} (${res.target.x}, ${res.target.y})`, 'success');
    } catch (err) {
      if (remakeCleanedLayout(err, layoutId)) return;
      useViewportStore
        .getState()
        .pushToast(`移动至书写起点失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  home: async () => {
    set({ busyAction: 'home' });
    try {
      const res = await restClient.homeMachine();
      set({
        machineState: res.machine_state,
        pen: 'up',
        alarmCode: null,
        lastAlarmMessage: null,
      });
      useViewportStore.getState().pushToast('已完成机械回零 ($H) 并抬笔', 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`机械回零失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  sendRawCommand: async (command) => {
    const cleaned = command.trim();
    if (!cleaned) return [];
    set({ busyAction: 'rawCmd' });
    try {
      const res = await restClient.sendRawCommand(cleaned);
      return res.responses.length > 0 ? res.responses : ['ok'];
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      useViewportStore.getState().pushToast(`指令执行失败: ${msg}`, 'error');
      return [`ERR: ${msg}`];
    } finally {
      set({ busyAction: null });
    }
  },

  setPen: async (state) => {
    try {
      const res = await restClient.setPen(state);
      set({ pen: res.pen });
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`抬落笔控制失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  testPenOverride: async (state, overrides) => {
    try {
      const res = await restClient.setPen(state, overrides);
      set({ pen: res.pen });
      useViewportStore
        .getState()
        .pushToast(state === 'up' ? '已实时测试抬笔位置' : '已实时测试落笔触纸高度', 'info');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`实时测试失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  frameCheck: async (layoutId, pageIndex, selection = null) => {
    set({ busyAction: 'frame' });
    try {
      const res = await restClient.frameCheck(layoutId, pageIndex, selection);
      set({ machineState: res.machine_state, framingKind: 'frame' });
      useViewportStore.getState().pushToast(`正在试跑第 ${pageIndex + 1} 页${selection ? '选中部分的' : ''}外框边界 (强制抬笔)`, 'info');
    } catch (err) {
      if (remakeCleanedLayout(err, layoutId)) return;
      useViewportStore
        .getState()
        .pushToast(`外框试跑被拦截: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  unlock: async () => {
    set({ busyAction: 'unlock' });
    try {
      const res = await restClient.unlockMachine();
      set({ machineState: res.machine_state, alarmCode: null, lastAlarmMessage: null });
      useViewportStore.getState().pushToast('已执行 $X 解锁并确保抬笔', 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`解锁失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  estop: async () => {
    // Dual-channel immediate E-STOP: WS lowest latency + REST guaranteed fallback
    const sentOverSocket = telemetrySocket.sendEstop();
    set({ machineState: 'ESTOPPED' });
    try {
      const res = await restClient.estopMachine();
      set({ machineState: res.machine_state });
    } catch {
      // Never let the screen claim that the machine has stopped. A socket takes messages for a while
      // after the server is gone; if this one did arrive, the next status says so.
      const message = sentOverSocket
        ? '没有收到急停的确认，如果写字机还在动，请立即切断电源'
        : '急停没有送达：后端没有响应，请立即切断写字机电源';
      set({ machineState: 'ERROR', lastAlarmMessage: message });
      useViewportStore.getState().pushToast(message, 'error');
    }
  },

  startJob: async (layoutId, pageIndices, startPageIndex = 0, duplex = false, selection = null) => {
    set({ busyAction: 'startJob' });
    try {
      const hasEnded = watchJobStart();
      const res = await restClient.createJob({
        layout_id: layoutId,
        page_indices: pageIndices,
        start_page_index: startPageIndex,
        duplex,
        selection,
      });
      if (!selection) useSelectionStore.getState().clear(); // the canvas shows what is written
      if (hasEnded(res.job_id)) return;
      set({
        activeJobId: res.job_id,
        jobState: res.job_state,
        activeJobPageIndex: duplex
          ? (duplexOrder(pageIndices)[0] ?? 0)
          : pageIndices.includes(startPageIndex)
            ? startPageIndex
            : (pageIndices[0] ?? 0),
        activeJobPageCount: pageIndices.length,
      });
    } catch (err) {
      if (remakeCleanedLayout(err, layoutId)) return;
      useViewportStore
        .getState()
        .pushToast(`启动书写失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  syncJob: async (restoreSettings = false) => {
    try {
      let seen = jobEvents;
      let current = await restClient.getCurrentJob();
      for (let retry = 0; retry < 3 && jobEvents !== seen; retry += 1) {
        seen = jobEvents;
        current = await restClient.getCurrentJob();
      }
      const { active, recoverable } = current;
      if (!active) {
        useViewportStore.getState().closePaperChangeModal();
        const dismissed = recoverable?.job_id === readDismissedJobId();
        set({ activeJobId: null, recoverableJob: dismissed ? null : recoverable });
        return;
      }
      const pageIndex = active.next_page_index ?? active.current_page_index;
      set({
        activeJobId: active.job_id,
        jobState: active.job_state,
        activeJobPageIndex: pageIndex,
        activeJobPageCount: active.page_indices.length,
        recoverableJob: null,
        jobPen: active.pen ?? null,
        jobPenChange: active.pen_change ?? false,
      });
      // Frame checks and the next-sheet preview must use the job's own layout.
      await useDocumentLayoutStore.getState().showLayout(active.layout_id, pageIndex, restoreSettings);
      useSelectionStore.getState().setSelection(active.layout_id, pageIndex, active.selection ?? null);
      // Unless a newer event has opened it already, perhaps for a later page
      const vp = useViewportStore.getState();
      if (get().jobState === 'WAIT_PAPER' && vp.activeModal !== 'paper-change') {
        vp.openPaperChangeModal(pageIndex, active.current_page_index, active.next_sheet ?? null);
      }
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`同步作业状态失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  moveToBreakpoint: async (strokeIndex) => {
    const job = get().recoverableJob;
    if (!job) return;
    set({ busyAction: 'moveToStart' });
    try {
      await useDocumentLayoutStore.getState().showLayout(job.layout_id, job.page_index, true);
      useSelectionStore.getState().setSelection(job.layout_id, job.page_index, job.selection);
      await restClient.moveToStartMachine(job.layout_id, job.page_index, strokeIndex);
      set({ pen: 'up' });
      useViewportStore
        .getState()
        .pushToast(`已抬笔移至第 ${strokeIndex + 1} 笔起点，请核对笔尖位置`, 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`移至断点失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  recoverJob: async (strokeIndex) => {
    const job = get().recoverableJob;
    if (!job) return;
    set({ busyAction: 'startJob' });
    try {
      await useDocumentLayoutStore.getState().showLayout(job.layout_id, job.page_index, true);
      useSelectionStore.getState().setSelection(job.layout_id, job.page_index, job.selection);
      const hasEnded = watchJobStart();
      const res = await restClient.recoverJob(job.job_id, job.page_index, strokeIndex);
      if (hasEnded(res.job_id)) return;
      set({
        activeJobId: res.job_id,
        jobState: res.job_state,
        activeJobPageIndex: job.page_index,
        activeJobPageCount: job.remaining_pages.length,
        recoverableJob: null,
      });
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`断点续写失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  dismissRecoverableJob: () => {
    const job = get().recoverableJob;
    if (!job) return;
    try {
      window.localStorage.setItem(DISMISSED_JOB_KEY, job.job_id);
    } catch {
      // Private mode: the card simply comes back after a reload.
    }
    set({ recoverableJob: null });
  },

  pauseJob: async () => {
    const jobId = get().activeJobId;
    if (!jobId) return;
    try {
      const seen = jobEvents;
      const res = await restClient.pauseJob(jobId);
      if (jobEvents !== seen) return;
      set({ jobState: res.job_state, machineState: res.machine_state });
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`暂停失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  resumeJob: async () => {
    const jobId = get().activeJobId;
    if (!jobId) return;
    try {
      const seen = jobEvents;
      const res = await restClient.resumeJob(jobId);
      if (jobEvents !== seen) return;
      set({ jobState: res.job_state, machineState: res.machine_state });
      // A job paused just before a pen change goes on with the change, not with writing.
      useViewportStore.getState().setPenChangeOpen(res.machine_state === 'PEN_CHANGE');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`续写失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  enterPenChange: async () => {
    const jobId = get().activeJobId;
    if (!jobId) return;
    try {
      const seen = jobEvents;
      const res = await restClient.penChangeJob(jobId);
      if (jobEvents !== seen) return;
      set({ jobState: res.job_state, machineState: res.machine_state });
      useViewportStore.getState().setPenChangeOpen(true);
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`进入换笔模式失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  confirmPaperReady: async (pageIndex) => {
    const jobId = get().activeJobId;
    if (!jobId) {
      useViewportStore.getState().closePaperChangeModal(); // the job has ended meanwhile
      return;
    }
    // A double click must not confirm the page after this one as well
    if (get().busyAction === 'paperReady') return;
    set({ busyAction: 'paperReady' });
    try {
      const seen = jobEvents;
      const res = await restClient.paperReadyJob(jobId, pageIndex);
      if (jobEvents === seen) {
        set({ jobState: res.job_state, activeJobPageIndex: res.page_index });
        useViewportStore.getState().closePaperChangeModal();
      }
      useViewportStore.getState().pushToast(`已确认换纸，开始书写第 ${pageIndex + 1} 页`, 'success');
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`确认换纸失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      set({ busyAction: null });
    }
  },

  abortJob: async () => {
    const jobId = get().activeJobId;
    if (!jobId) {
      useViewportStore.getState().closePaperChangeModal(); // the job has ended meanwhile
      return;
    }
    try {
      await restClient.abortJob(jobId);
      set({ jobState: 'ABORTED', activeJobId: null });
      telemetryBus.publishProgress(null);
      const vp = useViewportStore.getState();
      vp.setPenChangeOpen(false);
      vp.closePaperChangeModal();
    } catch (err) {
      useViewportStore
        .getState()
        .pushToast(`中止作业失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  },

  getActiveProfile: () => {
    const { profiles, activeProfileId } = get();
    return profiles.find((p) => p.profile_id === activeProfileId) ?? profiles[0] ?? FALLBACK_PROFILE;
  },
}));
