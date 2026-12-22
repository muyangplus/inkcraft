// Pure writing-area typography solver mirroring backend `inkcraft.layout.compose.area_typography`.

export interface ResolvedAreaTypography {
  font_size_mm: number;
  line_pitch_mm: number;
  line_spacing_mm: number | null;
  char_spacing: number;
  ruled_pitch_mm: number;
  grid_col_pitch_mm: number | null;
  estimated_lines: number;
  estimated_chars_per_line: number;
  auto_line_pitch: boolean;
  auto_font_size: boolean;
  auto_char_spacing: boolean;
}

export interface AreaTypographyParams {
  areaW: number;
  areaH: number;
  fontSizeMm: number;
  lineSpacing: number;
  lineSpacingMm: number | null;
  charSpacing: number;
  charScaleX?: number;
  charScaleY?: number;
  ruledStyle?: 'none' | 'lines' | 'grid';
  ruledPitchMm?: number;
  linesPerPage?: number | null;
  charsPerLine?: number | null;
  autoFontSize?: boolean;
  autoFontRatio?: number;
  cjkAdvanceRatio?: number;
}

/** Vertical text: "lines" are columns, so the two sides of the area and of the characters swap. */
export function resolveDirectedTypography(
  direction: 'horizontal' | 'vertical',
  params: AreaTypographyParams,
): ResolvedAreaTypography {
  if (direction !== 'vertical') return resolveWritingAreaTypography(params);
  return resolveWritingAreaTypography({
    ...params,
    areaW: params.areaH,
    areaH: params.areaW,
    charScaleX: params.charScaleY,
    charScaleY: params.charScaleX,
  });
}

export function resolveWritingAreaTypography(params: AreaTypographyParams): ResolvedAreaTypography {
  const w = Math.max(4, Number(params.areaW) || 10);
  const h = Math.max(3, Number(params.areaH) || 10);
  const sx = Math.max(0.3, params.charScaleX ?? 1.0);
  const sy = Math.max(0.3, params.charScaleY ?? 1.0);
  const adv = Math.max(0.55, Math.min(1.25, params.cjkAdvanceRatio ?? 1.0));
  const ratio = Math.max(0.35, Math.min(0.98, params.autoFontRatio ?? 0.68));
  const lpp =
    params.linesPerPage !== null && params.linesPerPage !== undefined && params.linesPerPage >= 1
      ? Math.round(params.linesPerPage)
      : null;
  const cpl =
    params.charsPerLine !== null && params.charsPerLine !== undefined && params.charsPerLine >= 1
      ? Math.round(params.charsPerLine)
      : null;

  const targetPitch = lpp !== null ? Math.max(1.2, h / lpp) : null;
  const safeW = w > 6 ? Math.max(2, w - 0.15) : w;
  const targetCellW = cpl !== null ? Math.max(1.2, safeW / cpl) : null;

  let effFont = Math.max(1.5, Math.min(40, params.fontSizeMm));
  let usedAutoFont = false;
  if (params.autoFontSize && (targetPitch !== null || targetCellW !== null)) {
    const candidates: number[] = [];
    if (targetPitch !== null) {
      candidates.push((targetPitch * ratio) / sy);
    }
    if (targetCellW !== null) {
      if (targetPitch !== null) {
        candidates.push((targetCellW * 0.92) / (sx * adv));
      } else {
        candidates.push(targetCellW / (sx * adv * Math.max(0.7, 1 + params.charSpacing)));
      }
    }
    if (candidates.length > 0) {
      effFont = Math.max(1.5, Math.min(40, Math.min(...candidates)));
      usedAutoFont = true;
    }
  }

  let effCharSpacing = params.charSpacing;
  let usedAutoCspace = false;
  if (targetCellW !== null) {
    const denom = Math.max(0.3, effFont * sx * adv);
    effCharSpacing = Math.max(-0.3, Math.min(1.5, targetCellW / denom - 1));
    usedAutoCspace = true;
  }

  const ruledStyle = params.ruledStyle ?? 'none';
  const ruledActive = ruledStyle === 'lines' || ruledStyle === 'grid';
  const effRuledPitch =
    ruledActive && targetPitch !== null
      ? Math.max(2, targetPitch)
      : Math.max(2, params.ruledPitchMm ?? 9);
  const gridColPitch =
    ruledStyle === 'grid' ? (targetCellW !== null ? Math.max(2, targetCellW) : effRuledPitch) : null;

  let effLineSpacingMm: number | null;
  let effPitch: number;
  if (targetPitch !== null) {
    effLineSpacingMm = targetPitch;
    effPitch = Math.max(0.8, targetPitch);
  } else {
    effLineSpacingMm = params.lineSpacingMm;
    const rawPitch =
      effLineSpacingMm !== null
        ? effLineSpacingMm > 0
          ? effLineSpacingMm
          : effFont * sy + effLineSpacingMm
        : params.lineSpacing > 0
          ? effFont * params.lineSpacing * sy
          : effFont * (1 + params.lineSpacing) * sy;
    effPitch = Math.max(0.8, ruledActive ? Math.max(rawPitch, effRuledPitch) : rawPitch);
  }

  const estLines = Math.max(1, Math.floor((h + 0.05) / Math.max(0.8, effPitch)));
  const charAdvMm =
    gridColPitch !== null
      ? gridColPitch
      : Math.max(0.2 * effFont, effFont * sx * adv * (1 + effCharSpacing));
  const estChars = Math.max(1, Math.floor((w + 0.05) / Math.max(0.8, charAdvMm)));

  return {
    font_size_mm: Number(effFont.toFixed(4)),
    line_pitch_mm: Number(effPitch.toFixed(4)),
    line_spacing_mm: effLineSpacingMm !== null ? Number(effLineSpacingMm.toFixed(4)) : null,
    char_spacing: Number(effCharSpacing.toFixed(4)),
    ruled_pitch_mm: Number(effRuledPitch.toFixed(4)),
    grid_col_pitch_mm: gridColPitch !== null ? Number(gridColPitch.toFixed(4)) : null,
    estimated_lines: estLines,
    estimated_chars_per_line: estChars,
    auto_line_pitch: targetPitch !== null,
    auto_font_size: usedAutoFont,
    auto_char_spacing: usedAutoCspace,
  };
}
