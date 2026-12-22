import { create } from 'zustand';

export type LeftStudioTab = 'document' | 'paper' | 'writer' | 'refine';
export type ThemeMode = 'dark' | 'light';
/** What the user picked; `system` follows the operating system's light/dark setting. */
export type ThemePreference = ThemeMode | 'system';
export type AppMode = 'production' | 'demo';
export type StageTool = 'pan' | 'draw_region';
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
  | 'update'
  | 'shortcuts'
  | 'glyph-inspector'
  | 'machine-profile'
  | 'paper-change'
  | 'quick-text'
  | 'font-builder'
  | 'document-import';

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

const initialThemePreference = loadThemePreference();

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

export interface ViewportState {
  /** The theme on screen, with `system` already resolved. */
  theme: ThemeMode;
  themePreference: ThemePreference;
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

  // Drawers & Modals
  serialDrawerOpen: boolean;
  activeModal: ActiveModal;
  glyphInspectorChar: string;
  penChangeOpen: boolean;

  // Paper change modal context
  paperChangeNextPage: number;
  paperChangeCompletedPage: number;

  // Jog keyboard focus
  jogKeyboardActive: boolean;

  // Toasts
  toasts: ToastItem[];

  setThemePreference: (preference: ThemePreference) => void;
  toggleTheme: () => void;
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

  setSerialDrawerOpen: (open: boolean) => void;
  openModal: (modal: ActiveModal) => void;
  openGlyphInspector: (char?: string) => void;
  setGlyphInspectorChar: (char: string) => void;
  setPenChangeOpen: (open: boolean) => void;
  openPaperChangeModal: (nextPageIndex: number) => void;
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
  theme: resolveTheme(initialThemePreference),
  themePreference: initialThemePreference,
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

  serialDrawerOpen: false,
  activeModal: null,
  glyphInspectorChar: '永',
  penChangeOpen: false,

  paperChangeNextPage: 1,
  paperChangeCompletedPage: 0,

  jogKeyboardActive: false,
  toasts: [],

  setThemePreference: (themePreference) => {
    const theme = resolveTheme(themePreference);
    document.documentElement.setAttribute('data-theme', theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, themePreference);
    } catch {
      // ignore
    }
    set({ theme, themePreference });
  },

  toggleTheme: () => {
    const next: ThemeMode = get().theme === 'dark' ? 'light' : 'dark';
    get().setThemePreference(next);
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

  setSerialDrawerOpen: (serialDrawerOpen) => set({ serialDrawerOpen }),
  openModal: (activeModal) => set({ activeModal }),
  openGlyphInspector: (char) =>
    set((s) => ({
      activeModal: 'glyph-inspector',
      glyphInspectorChar: char || s.glyphInspectorChar || '永',
    })),
  setGlyphInspectorChar: (glyphInspectorChar) => set({ glyphInspectorChar }),
  setPenChangeOpen: (penChangeOpen) => set({ penChangeOpen }),
  openPaperChangeModal: (nextPageIndex) =>
    set({
      activeModal: 'paper-change',
      paperChangeNextPage: nextPageIndex,
      paperChangeCompletedPage: Math.max(0, nextPageIndex - 1),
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

systemDark.addEventListener('change', () => {
  const { themePreference, setThemePreference } = useViewportStore.getState();
  if (themePreference === 'system') setThemePreference('system');
});
