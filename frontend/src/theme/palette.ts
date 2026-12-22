import {
  clamp,
  contrast,
  hexToOklch,
  isHexColor,
  oklchToHex,
  readableOn,
  withAlpha,
  type Oklch,
} from './color';

/** The three colours a palette is made of. Every other themed colour is derived from them. */
export interface PaletteSeed {
  /** Main buttons, selection and focus. */
  accent: string;
  /** Tint of the panels and bars. */
  surface: string;
  /** Backdrop of the canvas. */
  stage: string;
}

export type PresetId = 'paper-ink' | 'clear-blue' | 'plum' | 'graphite';
export type PaletteId = PresetId | 'custom';

export const PALETTE_PRESETS: ReadonlyArray<{ id: PresetId; label: string; seed: PaletteSeed }> = [
  { id: 'clear-blue', label: '晴蓝', seed: { accent: '#2F6BED', surface: '#FCFCFE', stage: '#E6E9F0' } },
  { id: 'paper-ink', label: '宣纸', seed: { accent: '#2C6B57', surface: '#FBF8F1', stage: '#E6DECD' } },
  { id: 'plum', label: '藕紫', seed: { accent: '#8445A8', surface: '#FCF9FD', stage: '#E6DDEA' } },
  { id: 'graphite', label: '石墨', seed: { accent: '#25272B', surface: '#FCFCFC', stage: '#E4E4E5' } },
];

export const DEFAULT_PALETTE: PresetId = 'clear-blue';

export function presetSeed(id: PresetId): PaletteSeed {
  return (PALETTE_PRESETS.find((p) => p.id === id) ?? PALETTE_PRESETS[0]).seed;
}

export function isPaletteSeed(value: unknown): value is PaletteSeed {
  const v = value as Partial<PaletteSeed> | null;
  return Boolean(v) && isHexColor(v?.accent) && isHexColor(v?.surface) && isHexColor(v?.stage);
}

/** Colours the canvas draws with, since it cannot read CSS variables. */
export interface StageColors {
  stage: string;
  gridMinor: string;
  gridMajor: string;
  rulerBg: string;
  rulerTick: string;
  rulerText: string;
  rulerCursor: string;
  paper: string;
  paperShadow: string;
  /** Accent for marks on the paper, which stays light in the dark theme. */
  accentOnPaper: string;
}

export interface ResolvedPalette {
  css: Record<string, string>;
  stage: StageColors;
}

const PAPER = { light: '#FFFEFA', dark: '#FAF8F2' };

// The E-STOP red sits at hue 29. An accent this close to it would make ordinary buttons look like it.
const ESTOP_HUES = { from: 5, to: 50 };

function awayFromEstopRed(color: Oklch): Oklch {
  const { from, to } = ESTOP_HUES;
  if (color.c < 0.05 || color.h <= from || color.h >= to) return color;
  return { ...color, h: color.h - from < to - color.h ? from : to };
}

export function resolvePalette(seed: PaletteSeed, mode: 'light' | 'dark'): ResolvedPalette {
  const light = mode === 'light';
  const pickedSurface = hexToOklch(seed.surface);
  const pickedStage = hexToOklch(seed.stage);
  const pickedAccent = awayFromEstopRed(hexToOklch(seed.accent));

  // Panels stay pale (or deep) and nearly grey, so text and the E-STOP stand out on any tint
  const surface: Oklch = light
    ? { ...pickedSurface, l: clamp(pickedSurface.l, 0.972, 1), c: Math.min(pickedSurface.c, 0.022) }
    : { ...pickedSurface, l: 0.215, c: clamp(pickedSurface.c * 1.2, 0, 0.022) };
  const tone = (delta: number, chromaScale = 1): string =>
    oklchToHex({
      l: clamp(surface.l + delta, 0, 1),
      c: surface.c * chromaScale,
      h: surface.h,
    });

  const shell = tone(0);
  const card = light ? tone(0.012, 0.6) : tone(0.025);
  const hover = light ? tone(-0.022, 1.2) : tone(0.07);
  const input = light ? tone(-0.02, 1.1) : tone(0.05);
  const subtle = light ? tone(-0.042, 1.3) : tone(0.085);
  const elevated = light ? card : tone(0.045);

  const accentSoft = oklchToHex(
    light
      ? { l: 0.95, c: Math.min(0.028, pickedAccent.c * 0.18), h: pickedAccent.h }
      : { l: 0.32, c: Math.min(0.06, pickedAccent.c * 0.4), h: pickedAccent.h },
  );

  const text = (l: number, ratio: number): string =>
    readableOn(
      { l, c: Math.min(0.02, 0.006 + surface.c * 0.6), h: surface.h },
      [shell, card, subtle, accentSoft],
      ratio,
      light ? 'darker' : 'lighter',
    );
  const textMuted = text(light ? 0.54 : 0.68, 4.5);

  const toneAccent = (paper: boolean): string => {
    if (paper) return readableOn(pickedAccent, [PAPER.light, PAPER.dark, '#F4F4F4'], 4.5, 'darker');
    if (light) return readableOn(pickedAccent, [shell, subtle, accentSoft], 4.5, 'darker');
    // A near-black accent turns near-white, so it stays the strongest colour on screen
    const l = pickedAccent.c < 0.03 ? Math.max(0.92, pickedAccent.l) : Math.max(0.75, pickedAccent.l);
    return readableOn(
      { ...pickedAccent, l, c: Math.min(pickedAccent.c, 0.13) },
      [elevated, subtle, accentSoft],
      4.5,
      'lighter',
    );
  };
  const accent = toneAccent(false);
  const accentOnPaper = toneAccent(true);
  const accentLch = hexToOklch(accent);
  const accentHover = oklchToHex({
    ...accentLch,
    // A near-black accent has no room to go darker
    l: light && accentLch.l > 0.35 ? accentLch.l - 0.06 : Math.min(1, accentLch.l + 0.07),
  });
  const deepText = oklchToHex({ l: 0.2, c: Math.min(0.03, accentLch.c), h: accentLch.h });
  const onAccent = contrast('#FFFFFF', accent) >= contrast(deepText, accent) ? '#FFFFFF' : deepText;

  const stage: Oklch = light
    ? { ...pickedStage, l: clamp(pickedStage.l, 0.72, 0.96), c: Math.min(pickedStage.c, 0.09) }
    : { ...pickedStage, l: 0.165, c: Math.min(pickedStage.c * 0.5, 0.012) };
  const stageHex = oklchToHex(stage);
  const gridStep = light ? -1 : 1;
  const rulerBg = light ? tone(-0.008) : tone(0.012);
  const shadowTint = oklchToHex({ l: 0.22, c: Math.min(0.03, stage.c), h: stage.h });
  const shadow = (alpha: number): string => (light ? withAlpha(shadowTint, alpha) : `rgba(0, 0, 0, ${alpha * 3})`);

  // The serial log is a terminal, so it stays dark in both themes
  const log = (l: number): string => oklchToHex({ l, c: Math.min(surface.c, 0.015), h: surface.h });
  const logRaised = log(0.27);

  return {
    css: {
      '--bg-stage': stageHex,
      '--bg-shell': shell,
      '--bg-panel': shell,
      '--bg-card': card,
      '--bg-card-hover': hover,
      '--bg-elevated': elevated,
      '--bg-input': input,
      '--bg-subtle': subtle,

      '--border-subtle': light ? tone(-0.05, 1.2) : tone(0.07),
      '--border-default': light ? tone(-0.09, 1.3) : tone(0.12),
      '--border-strong': light ? tone(-0.21, 1.4) : tone(0.24),
      '--border-focus': accent,

      '--shadow-sm': `0 1px 3px ${shadow(0.12)}`,
      '--shadow-md': `0 6px 20px ${shadow(0.14)}`,
      '--shadow-lg': `0 24px 60px ${shadow(0.22)}`,
      '--scrim': light ? withAlpha(shadowTint, 0.46) : 'rgba(4, 4, 6, 0.64)',

      '--text-primary': text(light ? 0.24 : 0.95, 12),
      '--text-secondary': text(light ? 0.43 : 0.8, 7),
      '--text-muted': textMuted,

      '--ruler-bg': rulerBg,
      '--ruler-text': textMuted,
      '--float-bg': elevated,
      '--float-border': light ? withAlpha(shadowTint, 0.13) : tone(0.15),
      '--paper-surface': PAPER[mode],

      '--primary-bg': accent,
      '--primary-hover': accentHover,
      '--on-primary': onAccent,
      '--accent-primary': accent,
      '--accent-hover': accentHover,
      '--on-accent': onAccent,
      '--accent-soft': accentSoft,
      '--accent-ring': withAlpha(accent, light ? 0.2 : 0.28),
      '--accent-on-paper': accentOnPaper,
      '--state-running': accent,

      '--log-bg': log(0.19),
      '--log-input': log(0.145),
      '--log-raised': logRaised,
      '--log-border': log(0.36),
      '--log-text': log(0.9),
      '--log-muted': log(0.7),
      '--log-accent': readableOn(
        { ...pickedAccent, l: Math.max(0.8, pickedAccent.l), c: Math.min(pickedAccent.c, 0.1) },
        [logRaised],
        4.5,
        'lighter',
      ),

      '--rule-a-bg': accentSoft,
      '--rule-a-border': withAlpha(accent, 0.4),
      '--rule-a-text': accent,
    },
    stage: {
      stage: stageHex,
      gridMinor: oklchToHex({ ...stage, l: stage.l + 0.03 * gridStep }),
      gridMajor: oklchToHex({ ...stage, l: stage.l + 0.075 * gridStep, c: stage.c * 1.15 }),
      rulerBg,
      rulerTick: light ? tone(-0.2, 1.4) : tone(0.17),
      rulerText: textMuted,
      rulerCursor: accent,
      paper: PAPER[mode],
      paperShadow: light ? withAlpha(shadowTint, 0.22) : 'rgba(0, 0, 0, 0.56)',
      accentOnPaper,
    },
  };
}
