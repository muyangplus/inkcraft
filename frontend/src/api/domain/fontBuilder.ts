// Font Builder (Local GPU/CPU & Google Colab Cloud) API types.

import type { Schemas } from '../contract';

export type FontBuilderModeId = FontBuilderModeInfo['id'];
export type FontBuilderEngine = 'auto' | 'local_gpu' | 'local_cpu';
export type SheetPreset = GenerateSheetRequest['preset'];
export type FontTargetPreset = 'quick' | 'standard' | 'full' | 'scanned_only';
export type FontBuilderModeInfo = Schemas['FontBuilderModeInfo'];
export type FontBuilderCapabilities = Schemas['FontBuilderCapabilities'];
export type GenerateSheetRequest = Schemas['GenerateSheetsRequest'];
export type GenerateSheetResponse = Schemas['GenerateSheetResponse'];
export type FontTrainingReport = {
  glyph_count: number;
  template_error_u: number;
  model_error_u: number;
  improvement_pct: number;
  applied: boolean;
};
export type FontBuildResponse = Schemas['FontBuildResponse'];
