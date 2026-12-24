// Backgrounds, per-page rules, layout configuration, writing regions, and composed path types.

import type { Schemas } from '../contract';

export type DrawingInfo = Schemas['DrawingInfo'];
export type MarginsMM = Schemas['MarginsMM-Output'];
export type RuledConfig = Schemas['RuledConfig-Output'];
export type ImageRenderMode = LayoutConfig['chart']['image_render_mode'];
export type TableBorderStyle = LayoutConfig['table']['border_style'];
export type PlacedBlockBox = Schemas['PlacedBlockBox'];
export type PageRuleOverride = Schemas['PageRuleOverride-Output'];
export type PageRuleStrategy = PageRulesConfig['strategy'];
export type PageRulesConfig = Schemas['PageRulesConfig-Output'];
export type BackgroundTemplate = Schemas['BackgroundTemplate'];
export type PresetCategory = LayoutPreset['category'];
export type LayoutPreset = Schemas['LayoutPreset-Output'];

export interface CustomUserPreset {
  preset_id: string;
  name: string;
  description: string;
  created_at: string;
  config: LayoutConfig;
}

export type OverlayBlockOverride = Schemas['OverlayBlockOverride-Output'];
export type LayoutConfig = Schemas['LayoutConfig-Output'];
export type InkConfig = Schemas['InkConfig-Output'];
export type InkPen = InkConfig['pens'][number];
export type WritingRegion = Schemas['WritingRegion-Output'];
/** A blank found on a form, with the region settings that suit it. */
export type FormFieldItem = Schemas['FormFieldItem'];
export type FormFieldsResponse = Schemas['FormFieldsResponse'];
export type PageStats = Schemas['PageStats'];
export type FallbackGlyphInfo = Schemas['FallbackGlyphInfo'];
export type MissingGlyphBox = Schemas['MissingGlyphBox'];
export type LayoutPageSummary = Schemas['LayoutPageSummary'];
export type LayoutDetail = Schemas['LayoutDetail'];
/** Which rows of a name list the pages of a layout fill in. */
export type BatchInfo = Schemas['BatchInfo'];
export type BatchRecord = Schemas['BatchRecord'];
export type CreateBatchLayoutRequest = Schemas['CreateBatchLayoutRequest'];
export type Roster = Schemas['RosterResponse'];
export type LayoutHandoff = Schemas['LayoutHandoff'];
export type StrokeItem = Schemas['StrokeItem'];
export type PagePathsJson = Schemas['PagePathsJson'];
export type BackupPreview = Schemas['BackupPreviewResponse'];
export type BackupItem = Schemas['BackupItem'];
export type BackupChoice = NonNullable<Schemas['BackupImportRequest']['choices']>[string];
