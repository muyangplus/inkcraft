// Machine profile, serial hardware, job details, and WebSocket telemetry payloads.

import type { Schemas } from '../contract';
import type {
  GrblState,
  JobState,
  MachineState,
  TaskStatus,
  Vec2,
  Vec3,
} from './common';

export type PenConfig = Schemas['PenConfig-Output'];
export type MachineOrigin = MachineProfile['origin'];
export type MachineProfile = Schemas['MachineProfile-Output'];
export type MachineMacro = Schemas['MachineMacro-Output'];
export type GrblSettingsResponse = Schemas['GrblSettingsResponse'];
export type SerialPortInfo = Schemas['SerialPortInfo'];
/** What the operator is needed for; `id` is unique per occurrence. */
export type MachineAttention = Schemas['MachineAttention'];
export type JobDetail = Schemas['JobDetail'];
/** An interrupted job that can be continued from its breakpoint. Indices are 0-based. */
export type RecoverableJob = Schemas['RecoverableJob'];
/** How to load the next sheet of a duplex job. */
export type SheetChange = Schemas['SheetChange'];
/** One entry of the writing history. Fields older versions did not record are null. */
export type JobHistoryItem = Schemas['JobHistoryItem'];

export type WriteQueue = Schemas['QueueResponse'];
/** A document waiting to be written, or written, as part of the writing queue. */
export type QueueItem = Schemas['QueueItem'];

export type FramingKind = NonNullable<Schemas['MachineStatusResponse']['framing_kind']>;
export type WorkZero = Schemas['MachineStatusResponse']['work_zero'];
export type CalibrationState = Schemas['CalibrationResponse'];
export type PenTrialGrid = Schemas['PenTrialGrid'];
export type BrushConfig = Schemas['BrushConfig-Output'];
export type PenOffset = Schemas['PenOffset-Output'];
export type AlignmentState = Schemas['AlignmentResponse'];
export type StepCorrection = Schemas['StepCorrection'];
/** A pen of a multi-colour layout. */
export type JobPen = Schemas['JobPen'];

export interface WsEnvelope<T extends string = string, D = unknown> {
  v: 1;
  type: T;
  seq: number;
  ts: number;
  data: D;
}

export interface MachineStatusData {
  machine_state: MachineState;
  job_state: JobState | null;
  grbl_state: GrblState;
  mpos: Vec3;
  wpos: Vec3;
  feed: number;
  pen: 'up' | 'down';
  buf: { planner: number; rx: number };
  alarm_code: string | number | null;
  mock: boolean;
  port?: string;
  /** Pen position in page coordinates (mm, top-left origin). */
  page_pos?: Vec2;
  report_inches?: boolean;
  attention: MachineAttention | null;
  work_zero: WorkZero;
  framing_kind: FramingKind | null;
  /** Pages are placed by two marks on the sheet, not only by the zero point. */
  aligned: boolean;
  /** Marks recorded so far for the next alignment (0-2). */
  alignment_marks: number;
}

export type JobProgressData = Schemas['JobProgressData'];

export type PhoneStatus = Schemas['PhoneStatusResponse'];
export type PhonePairing = Schemas['PhonePairingResponse'];

/** Somebody used a paired phone. */
export interface PhoneActionData {
  action: 'paired' | 'pause' | 'estop';
  device: string;
}

export interface JobEventData {
  job_id: string;
  event:
    | 'started'
    | 'paused'
    | 'pen_change_ready'
    | 'resumed'
    | 'page_done'
    | 'paper_change_required'
    | 'job_done'
    | 'aborted'
    | 'failed'
    | 'alarm'
    | 'estop';
  page_index: number;
  /** With `paper_change_required`: the page just written, and how to load the next sheet (duplex only). */
  completed_page_index?: number;
  sheet?: SheetChange | null;
  code?: number | string | null;
  message: string;
  /** Multi-colour jobs: the pen in use or, while halted, the one needed to go on. */
  pen?: JobPen | null;
  /** Whether that is a different pen from the one in the holder. */
  pen_change?: boolean;
  /** With `job_done`: name of the next document in the writing queue. */
  next_in_queue?: string | null;
}

export type TaskProgressData = TaskStatus;

export interface AlarmEventData {
  code: string | number;
  message: string;
  severity: 'info' | 'warn' | 'critical';
}

export interface SerialLogData {
  dir: 'tx' | 'rx';
  line: string;
}
