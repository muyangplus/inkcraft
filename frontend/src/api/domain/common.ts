// Shared transport, status, geometry, and envelope types.

import type { Schemas } from '../contract';

export type MachineState = Schemas['MachineState'];

export type GrblState =
  | 'Idle'
  | 'Run'
  | 'Hold:0'
  | 'Hold:1'
  | 'Jog'
  | 'Alarm'
  | 'Door'
  | 'Check'
  | 'Home'
  | 'Sleep';

export type JobState = Schemas['JobState'];
export type TaskKind = TaskStatus['kind'];
export type TaskState = TaskStatus['state'];
export type StrokeKind = Schemas['StrokeItem']['kind'];
export type Vec2 = Schemas['Vec2-Output'];
export type Vec3 = Schemas['Vec3'];
export type HealthResponse = Schemas['HealthResponse'];
export type UpdateStatus = Schemas['UpdateStatusResponse'];
export type UpdateSettings = UpdateStatus['settings'];
export type LayoutStorage = Schemas['LayoutStorageResponse'];
export type UpdateRelease = UpdateStatus['releases'][number];
export type ReleaseNotesEntry = Schemas['ReleaseNotes'];
export type TaskStatus = Schemas['TaskStatus'];
export type AiSettings = Schemas['AiSettingsResponse'];
export type AiSettingsRequest = Schemas['AiSettingsRequest'];
export type AiGenerateRequest = Schemas['AiGenerateRequest'];
export type AiAction = AiGenerateRequest['action'];
export type AiStreamEvent = Schemas['AiStreamEvent'];
export type ApiErrorEnvelope = Schemas['ApiErrorEnvelope'];
