import { create } from 'zustand';
import {
  DEFAULT_PALETTE,
  PALETTE_PRESETS,
  isPaletteSeed,
  presetSeed,
  resolvePalette,
  type PaletteId,
  type PaletteSeed,
  type PresetId,
  type StageColors,
} from '../theme/palette';
import type { SheetChange } from '../api/types';

export type LeftStudioTab = 'document' | 'paper' | 'writer' | 'form' | 'refine';
export type SettingsTab = 'general' | 'machine' | 'ai' | 'data' | 'about';
export type ThemeMode = 'dark' | 'light';
/** What the user picked; `system` follows the operating system's light/dark setting. */
export type ThemePreference = ThemeMode | 'system';
export type AppMode = 'production' | 'demo';
export type StageTool = 'pan' | 'select' | 'draw_region' | 'pick_mark';
export type WorkspaceView = 'canvas' | 'split' | 'editor';
export type EditorSubMode = 'visual' | 'markdown';

export interface CameraFocusRequest {
  nonce: number;
  pageIndex: number;
  bboxMm: [number, number, number, number];
  blockId?: string;
  missingId?: string;
  color?: string;
  maxZoom?: number;
}

export interface EditorScrollTarget {
  nonce: number;
  blockId: string;
}

export interface FormulaEditorTarget {
  docId: string;
  blockId: string;
  inlineIndex: number | null;
  initialLatex: string;
  assetName?: string | null;
}
export type ActiveModal =
  | null
  | 'about'
  | 'backup-import'
  | 'update'
  | 'ai-settings'
  | 'shortcuts'
  | 'history'
  | 'queue'
  | 'batch-fill'
  | 'glyph-inspector'
  | 'machine-profile'
  | 'calibration'
  | 'paper-change'
  | 'phone'
  | 'quick-text'
  | 'pinyin'
  | 'font-builder'
  | 'font-supplement'
  | 'font-autofill'
  | 'glyph-browser'
  | 'glyph-editor'
  | 'copybook'
  | 'handwriting'
  | 'drawing-pad'
  | 'document-import'
  | 'document-versions'
  | 'photo-import';

/** One variant of a character to adjust by hand */
export interface GlyphEditorTarget {
  writerId: string;
  char: string;
  variantNo: number;
}

export interface ToastItem {
  id: number;
  message: string;
  tone: 'info' | 'success' | 'warn' | 'error';
}

const THEME_STORAGE_KEY = 'handwrite_theme_v2';

const systemDark = window.matchMedia('(prefers-color-scheme: dark)');

function loadThemePreference(): ThemePreference {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
  } catch {
    // ignore storage errors
  }
  return 'system';
}

function resolveTheme(preference: ThemePreference): ThemeMode {
  if (preference !== 'system') return preference;
  return systemDark.matches ? 'dark' : 'light';
}

const PALETTE_STORAGE_KEY = 'inkcraft_palette_v1';

export interface PaletteChoice {
  paletteId: PaletteId;
  /** The preset in use before the custom colours, and the one to go back to. */
  basePreset: PresetId;
  /** Kept while a preset is in use, so switching back to custom restores it. */
  customSeed: PaletteSeed | null;
}

function isPresetId(value: unknown): value is PresetId {
  return PALETTE_PRESETS.some((p) => p.id === value);
}

export function isPaletteChoice(value: unknown): value is PaletteChoice {
  const v = value as Partial<PaletteChoice> | null;
  if (typeof v !== 'object' || v === null || !isPresetId(v.basePreset)) return false;
  if (v.customSeed !== null && !isPaletteSeed(v.customSeed)) return false;
  return v.paletteId === 'custom' ? v.customSeed !== null : v.paletteId === v.basePreset;
}

function loadPaletteChoice(): PaletteChoice {
  try {
    const saved = JSON.parse(window.localStorage.getItem(PALETTE_STORAGE_KEY) ?? 'null');
    if (saved && typeof saved === 'object') {
      const basePreset = isPresetId(saved.basePreset) ? saved.basePreset : DEFAULT_PALETTE;
      const customSeed = isPaletteSeed(saved.customSeed) ? saved.customSeed : null;
      return {
        paletteId: saved.paletteId === 'custom' && customSeed ? 'custom' : basePreset,
        basePreset,
        customSeed,
      };
    }
  } catch {
    // ignore storage errors
  }
  return { paletteId: DEFAULT_PALETTE, basePreset: DEFAULT_PALETTE, customSeed: null };
}

function savePaletteChoice({ paletteId, basePreset, customSeed }: PaletteChoice): void {
  try {
    window.localStorage.setItem(
      PALETTE_STORAGE_KEY,
      JSON.stringify({ paletteId, basePreset, customSeed }),
    );
  } catch {
    // ignore storage errors
  }
}

/** Puts the theme and palette on the page. Returns the colours for the canvas. */
function applyAppearance(theme: ThemeMode, choice: PaletteChoice): StageColors {
  const seed =
    choice.paletteId === 'custom' && choice.customSeed
      ? choice.customSeed
      : presetSeed(choice.basePreset);
  const { css, stage } = resolvePalette(seed, theme);
  const root = document.documentElement;
  root.setAttribute('data-theme', theme);
  for (const [name, value] of Object.entries(css)) root.style.setProperty(name, value);
  return stage;
}

const initialThemePreference = loadThemePreference();
const initialTheme = resolveTheme(initialThemePreference);
const initialPalette = loadPaletteChoice();
// Runs on import, before the first render, so the page never shows another palette first
const initialStageColors = applyAppearance(initialTheme, initialPalette);

const PANEL_STORAGE_KEY = 'inkcraft_panels_v1';
/** Below this width the side panels float over the stage, so only one is open at a time. */
export const COMPACT_WIDTH = 1100;
/** Below this width the text editor needs the inspector's room. */
const SPLIT_ROOMY_WIDTH = 1680;

interface PanelState {
  inspectorOpen: boolean;
  machinePanelOpen: boolean;
}

function loadInitialPanels(): PanelState {
  if (window.innerWidth <= COMPACT_WIDTH) {
    return { inspectorOpen: false, machinePanelOpen: false };
  }
  try {
    const saved = JSON.parse(window.localStorage.getItem(PANEL_STORAGE_KEY) ?? 'null');
    if (saved && typeof saved === 'object') {
      return {
        inspectorOpen: saved.inspectorOpen !== false,
        machinePanelOpen: saved.machinePanelOpen !== false,
      };
    }
  } catch {
    // ignore storage errors
  }
  return { inspectorOpen: true, machinePanelOpen: true };
}

function savePanels(panels: PanelState): void {
  if (window.innerWidth <= COMPACT_WIDTH) return;
  try {
    const { inspectorOpen, machinePanelOpen } = panels;
    window.localStorage.setItem(
      PANEL_STORAGE_KEY,
      JSON.stringify({ inspectorOpen, machinePanelOpen }),
    );
  } catch {
    // ignore storage errors
  }
}

export interface ViewportState extends PaletteChoice {
  /** The theme on screen, with `system` already resolved. */
  theme: ThemeMode;
  themePreference: ThemePreference;
  /** Canvas colours of the palette and theme on screen. */
  stageColors: StageColors;
  appMode: AppMode;
  leftTab: LeftStudioTab;
  inspectorOpen: boolean;
  machinePanelOpen: boolean;

  // Canvas view transform
  zoom: number;
  panX: number;
  panY: number;
  fitNonce: number;

  // Layer visibility toggles
  showTravel: boolean;
  showBbox: boolean;
  showUnderlay: boolean;
  showRuled: boolean;
  showRegions: boolean;
  showMissingGlyphs: boolean;
  inkColor: string;

  // Workspace view & Document/Object Editor state
  workspaceView: WorkspaceView;
  editorSubMode: EditorSubMode;
  selectedObjectId: string | null;
  formulaEditorTarget: FormulaEditorTarget | null;

  // Stage interaction tool & selections
  stageTool: StageTool;
  newRegionRole: 'field' | 'body';
  selectedRegionId: string | null;
  selectedBlockId: string | null;

  // Fallback & Missing Glyph highlight focus + cross-pane jump signals
  highlightFallbackChar: string | null;
  activeMissingGlyphId: string | null;
  cameraFocusRequest: CameraFocusRequest | null;
  editorScrollTarget: EditorScrollTarget | null;

  // Preview playback scrubber (0..1)
  playbackProgress: number;
  isPlayingPreview: boolean;
  playbackSpeed: 1 | 4 | 16;

  /** Whether "start" writes only the page on screen or continues to the last one. */
  writeScope: 'page' | 'all';
  /** Write all fronts first, turn the stack over, then the backs. Not kept over a reload. */
  duplex: boolean;

  // Drawers & Modals
  serialDrawerOpen: boolean;
  activeModal: ActiveModal;
  settingsTab: SettingsTab;
  /** Font offered first when starting to write by hand */
  handwritingWriterId: string | null;
  glyphInspectorChar: string;
  glyphEditorTarget: GlyphEditorTarget | null;
  /** Characters the supplement dialog was opened with, on top of those the layout lacks. */
  supplementChars: string;
  penChangeOpen: boolean;

  // Paper change modal context
  paperChangeNextPage: number;
  paperChangeCompletedPage: number;
  /** How to load the next sheet; null unless the job writes both sides. */
  paperChangeSheet: SheetChange | null;

  // Jog keyboard focus
  jogKeyboardActive: boolean;

  // Toasts
  toasts: ToastItem[];

  setThemePreference: (preference: ThemePreference) => void;
  toggleTheme: () => void;
  setPalette: (id: PaletteId) => void;
  /** Takes over a whole choice, custom colours included, that `isPaletteChoice` has accepted. */
  importPalette: (choice: PaletteChoice) => void;
  setCustomColor: (key: keyof PaletteSeed, color: string) => void;
  /** Drops the custom colours and goes back to the preset they started from. */
  resetCustomPalette: () => void;
  setAppMode: (mode: AppMode) => void;
  /** Shows a workflow step, opening the inspector if it is collapsed. */
  setLeftTab: (tab: LeftStudioTab) => void;
  setInspectorOpen: (open: boolean) => void;
  setMachinePanelOpen: (open: boolean) => void;
  setCamera: (zoom: number, panX: number, panY: number) => void;
  requestFit: () => void;
  setZoom100: () => void;
  zoomBy: (factor: number) => void;

  toggleTravel: () => void;
  toggleBbox: () => void;
  toggleUnderlay: () => void;
  setShowUnderlay: (v: boolean) => void;
  toggleRuled: () => void;
  toggleRegions: () => void;
  setShowRegions: (v: boolean) => void;
  toggleMissingGlyphs: () => void;
  setShowMissingGlyphs: (v: boolean) => void;
  setInkColor: (color: string) => void;

  setWorkspaceView: (view: WorkspaceView) => void;
  setEditorSubMode: (mode: EditorSubMode) => void;
  setSelectedObjectId: (id: string | null) => void;
  openFormulaEditor: (target: FormulaEditorTarget) => void;
  closeFormulaEditor: () => void;

  setStageTool: (tool: StageTool) => void;
  setNewRegionRole: (role: 'field' | 'body') => void;
  setSelectedRegionId: (id: string | null) => void;
  setSelectedBlockId: (id: string | null) => void;
  setHighlightFallbackChar: (ch: string | null) => void;
  setActiveMissingGlyphId: (id: string | null) => void;
  requestCameraFocus: (req: Omit<CameraFocusRequest, 'nonce'>) => void;
  clearCameraFocus: () => void;
  requestEditorScroll: (blockId: string) => void;
  clearEditorScrollTarget: () => void;

  setPlaybackProgress: (p: number) => void;
  setIsPlayingPreview: (playing: boolean) => void;
  setPlaybackSpeed: (speed: 1 | 4 | 16) => void;

  setWriteScope: (scope: 'page' | 'all') => void;
  setDuplex: (duplex: boolean) => void;

  setSerialDrawerOpen: (open: boolean) => void;
  openModal: (modal: ActiveModal) => void;
  /** Without `tab`, shows the one used last. */
  openSettings: (tab?: SettingsTab) => void;
  openSupplement: (chars?: string) => void;
  /** `writerId`: the font to write for; null for a new one. */
  openHandwriting: (writerId: string | null) => void;
  openGlyphInspector: (char?: string) => void;
  openGlyphEditor: (target: GlyphEditorTarget) => void;
  setGlyphInspectorChar: (char: string) => void;
  setPenChangeOpen: (open: boolean) => void;
  openPaperChangeModal: (
    nextPageIndex: number,
    completedPageIndex: number,
    sheet: SheetChange | null,
  ) => void;
  closePaperChangeModal: () => void;
  setJogKeyboardActive: (active: boolean) => void;

  pushToast: (message: string, tone?: ToastItem['tone']) => void;
  dismissToast: (id: number) => void;
}

// The split view collapsed the inspector itself, so leaving it brings the inspector back
let inspectorAutoClosed = false;

let nextToastId = 1;
let nextFocusNonce = 1;
let nextEditorScrollNonce = 1;

export const useViewportStore = create<ViewportState>((set, get) => ({
  theme: initialTheme,
  themePreference: initialThemePreference,
  ...initialPalette,
  stageColors: initialStageColors,
  appMode: 'production',
  leftTab: 'document',
  ...loadInitialPanels(),

  zoom: 1,
  panX: 0,
  panY: 0,
  fitNonce: 1,

  showTravel: false,
  showBbox: true,
  showUnderlay: true,
  showRuled: true,
  showRegions: true,
  showMissingGlyphs: true,
  inkColor: '#1B365D',

  workspaceView: 'canvas',
  editorSubMode: 'visual',
  selectedObjectId: null,
  formulaEditorTarget: null,

  stageTool: 'pan',
  newRegionRole: 'field',
  selectedRegionId: null,
  selectedBlockId: null,
  highlightFallbackChar: null,
  activeMissingGlyphId: null,
  cameraFocusRequest: null,
  editorScrollTarget: null,

  playbackProgress: 1,
  isPlayingPreview: false,
  playbackSpeed: 4,

  writeScope: 'all',
  duplex: false,

  serialDrawerOpen: false,
  activeModal: null,
  settingsTab: 'general',
  supplementChars: '',
  handwritingWriterId: null,
  glyphInspectorChar: '永',
  glyphEditorTarget: null,
  penChangeOpen: false,

  paperChangeNextPage: 1,
  paperChangeCompletedPage: 0,
  paperChangeSheet: null,

  jogKeyboardActive: false,
  toasts: [],

  setThemePreference: (themePreference) => {
    const theme = resolveTheme(themePreference);
    const stageColors = applyAppearance(theme, get());
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, themePreference);
    } catch {
      // ignore
    }
    set({ theme, themePreference, stageColors });
  },

  toggleTheme: () => {
    const next: ThemeMode = get().theme === 'dark' ? 'light' : 'dark';
    get().setThemePreference(next);
  },

  setPalette: (paletteId) => {
    const { basePreset, customSeed } = get();
    changePalette(
      paletteId === 'custom'
        ? { paletteId, basePreset, customSeed: customSeed ?? presetSeed(basePreset) }
        : { paletteId, basePreset: paletteId, customSeed },
    );
  },

  setCustomColor: (key, color) => {
    const { basePreset, customSeed } = get();
    const customSeedNext = { ...(customSeed ?? presetSeed(basePreset)), [key]: color };
    if (!isPaletteSeed(customSeedNext)) return;
    changePalette({ paletteId: 'custom', basePreset, customSeed: customSeedNext });
  },

  importPalette: ({ paletteId, basePreset, customSeed }) => {
    changePalette({ paletteId, basePreset, customSeed });
  },

  resetCustomPalette: () => {
    const { basePreset } = get();
    changePalette({ paletteId: basePreset, basePreset, customSeed: null });
  },

  setAppMode: (appMode) => set({ appMode }),

  setLeftTab: (leftTab) => {
    set({ leftTab });
    get().setInspectorOpen(true);
  },

  setInspectorOpen: (inspectorOpen) => {
    inspectorAutoClosed = false;
    set({ inspectorOpen });
    if (inspectorOpen && window.innerWidth <= COMPACT_WIDTH) get().setMachinePanelOpen(false);
    savePanels(get());
  },

  setMachinePanelOpen: (machinePanelOpen) => {
    // Keyboard jogging must never stay armed while its switch is out of sight
    set(machinePanelOpen ? { machinePanelOpen } : { machinePanelOpen, jogKeyboardActive: false });
    if (machinePanelOpen && window.innerWidth <= COMPACT_WIDTH) set({ inspectorOpen: false });
    savePanels(get());
  },

  setCamera: (zoom, panX, panY) =>
    set({
      zoom: Math.max(0.25, Math.min(5, zoom)),
      panX,
      panY,
    }),

  requestFit: () => set((s) => ({ fitNonce: s.fitNonce + 1 })),

  setZoom100: () => set({ zoom: 1 }),

  zoomBy: (factor) =>
    set((s) => ({
      zoom: Math.max(0.25, Math.min(5, s.zoom * factor)),
    })),

  toggleTravel: () => set((s) => ({ showTravel: !s.showTravel })),
  toggleBbox: () => set((s) => ({ showBbox: !s.showBbox })),
  toggleUnderlay: () => set((s) => ({ showUnderlay: !s.showUnderlay })),
  setShowUnderlay: (showUnderlay) => set({ showUnderlay }),
  toggleRuled: () => set((s) => ({ showRuled: !s.showRuled })),
  toggleRegions: () => set((s) => ({ showRegions: !s.showRegions })),
  setShowRegions: (showRegions) => set({ showRegions }),
  toggleMissingGlyphs: () => set((s) => ({ showMissingGlyphs: !s.showMissingGlyphs })),
  setShowMissingGlyphs: (showMissingGlyphs) => set({ showMissingGlyphs }),
  setInkColor: (inkColor) => set({ inkColor }),

  setWorkspaceView: (workspaceView) => {
    set({ workspaceView });
    if (workspaceView === 'canvas') {
      if (inspectorAutoClosed) set({ inspectorOpen: true });
      inspectorAutoClosed = false;
    } else if (get().inspectorOpen && window.innerWidth < SPLIT_ROOMY_WIDTH) {
      inspectorAutoClosed = true;
      set({ inspectorOpen: false });
    }
  },
  setEditorSubMode: (editorSubMode) => set({ editorSubMode }),
  setSelectedObjectId: (selectedObjectId) => set({ selectedObjectId }),
  openFormulaEditor: (formulaEditorTarget) => set({ formulaEditorTarget }),
  closeFormulaEditor: () => set({ formulaEditorTarget: null }),

  setStageTool: (stageTool) => set({ stageTool }),
  setNewRegionRole: (newRegionRole) => set({ newRegionRole }),
  setSelectedRegionId: (selectedRegionId) => set({ selectedRegionId }),
  setSelectedBlockId: (selectedBlockId) => set({ selectedBlockId }),
  setHighlightFallbackChar: (highlightFallbackChar) => set({ highlightFallbackChar }),
  setActiveMissingGlyphId: (activeMissingGlyphId) => set({ activeMissingGlyphId }),
  requestCameraFocus: (req) =>
    set({
      cameraFocusRequest: {
        ...req,
        nonce: nextFocusNonce++,
      },
    }),
  clearCameraFocus: () => set({ cameraFocusRequest: null }),
  requestEditorScroll: (blockId) =>
    set({
      selectedObjectId: blockId,
      editorScrollTarget: {
        nonce: nextEditorScrollNonce++,
        blockId,
      },
    }),
  clearEditorScrollTarget: () => set({ editorScrollTarget: null }),

  setPlaybackProgress: (playbackProgress) =>
    set({ playbackProgress: Math.max(0, Math.min(1, playbackProgress)) }),
  setIsPlayingPreview: (isPlayingPreview) => set({ isPlayingPreview }),
  setPlaybackSpeed: (playbackSpeed) => set({ playbackSpeed }),

  setWriteScope: (writeScope) => set({ writeScope }),
  setDuplex: (duplex) => set({ duplex }),

  setSerialDrawerOpen: (serialDrawerOpen) => set({ serialDrawerOpen }),
  // Other windows finish on their own time (an import, a build, an update check); none of them may
  // close or cover the paper change, which only the job itself ends.
  openModal: (activeModal) => set((s) => (s.activeModal === 'paper-change' ? s : { activeModal })),
  closePaperChangeModal: () => set((s) => (s.activeModal === 'paper-change' ? { activeModal: null } : s)),
  openSettings: (tab) =>
    set((s) =>
      s.activeModal === 'paper-change' ? s : { activeModal: 'about', settingsTab: tab ?? s.settingsTab },
    ),
  openSupplement: (chars = '') =>
    set((s) =>
      s.activeModal === 'paper-change' ? s : { activeModal: 'font-supplement', supplementChars: chars },
    ),
  openHandwriting: (handwritingWriterId) =>
    set((s) => (s.activeModal === 'paper-change' ? s : { activeModal: 'handwriting', handwritingWriterId })),
  openGlyphInspector: (char) =>
    set((s) =>
      s.activeModal === 'paper-change'
        ? s
        : { activeModal: 'glyph-inspector', glyphInspectorChar: char || s.glyphInspectorChar || '永' },
    ),
  openGlyphEditor: (glyphEditorTarget) =>
    set((s) => (s.activeModal === 'paper-change' ? s : { activeModal: 'glyph-editor', glyphEditorTarget })),
  setGlyphInspectorChar: (glyphInspectorChar) => set({ glyphInspectorChar }),
  setPenChangeOpen: (penChangeOpen) => set({ penChangeOpen }),
  openPaperChangeModal: (nextPageIndex, completedPageIndex, sheet) =>
    set({
      activeModal: 'paper-change',
      paperChangeNextPage: nextPageIndex,
      paperChangeCompletedPage: completedPageIndex,
      paperChangeSheet: sheet,
    }),
  setJogKeyboardActive: (jogKeyboardActive) => set({ jogKeyboardActive }),

  pushToast: (message, tone = 'info') => {
    const id = nextToastId++;
    // A repeated message replaces the one on screen instead of stacking up.
    // ToastStack removes it when its time is over.
    set((s) => ({
      toasts: [...s.toasts.filter((t) => t.message !== message).slice(-3), { id, message, tone }],
    }));
  },

  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

function changePalette(choice: PaletteChoice): void {
  const stageColors = applyAppearance(useViewportStore.getState().theme, choice);
  savePaletteChoice(choice);
  useViewportStore.setState({ ...choice, stageColors });
}

systemDark.addEventListener('change', () => {
  const { themePreference, setThemePreference } = useViewportStore.getState();
  if (themePreference === 'system') setThemePreference('system');
});
