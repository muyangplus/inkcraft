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
export type MissingInLayout = Schemas['MissingInLayout'];
export type SupplementSheet = Schemas['SupplementSheet'];
export type SupplementOverview = Schemas['SupplementOverview'];
/** Result of a `font_supplement` task (see `_merge` in font_supplement.py). */
export type SupplementOutcome = {
  sheet_id: string;
  chars: Array<{
    char: string;
    status:
      | 'added'
      | 'exists'
      | 'blank'
      | 'not_scanned'
      | 'page_unreadable'
      | 'qc_failed'
      | 'ocr_failed';
    variants: number;
    detail: string;
    /** Took the place of an auto-generated character */
    replaced: boolean;
  }>;
  added: number;
  ocr_checked: boolean;
  writer_id: string;
  created_writer: boolean;
  merge_id: string | null;
};
export type HandwritingSummary = Schemas['HandwritingSummary'];
export type HandwritingSession = Schemas['HandwritingSession'];
export type HandwritingCheck = Schemas['HandwritingCheck'];
/** Result of the `font_supplement` task that finishes writing by hand (see handwriting.py). */
export type HandwritingOutcome = Pick<SupplementOutcome, 'chars' | 'added' | 'created_writer'> & {
  writer_id: string | null;
  writer_name: string | null;
};
export type AutofillOptions = Schemas['AutofillOptions'];
export type AutofillPreview = Schemas['AutofillPreview'];
/** Result of the `font_autofill` task that adds a preview (see font_autofill.py). */
export type AutofillOutcome = {
  added: string[];
  writer_id: string;
  writer_name: string;
  created_writer: boolean;
  merge_id: string;
};
export type FontBuildResponse = Schemas['FontBuildResponse'];
