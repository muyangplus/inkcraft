import type {
  DocBlock,
  LayoutConfig,
  MachineProfile,
  MachineState,
  MarginsMM,
  MissingGlyphBox,
  PlacedBlockBox,
  RuledConfig,
  WritingRegion,
} from '../api/types';
import type { StageColors } from '../theme/palette';
import type { DecodedPagePaths } from './f32PathDecoder';
import type { RectMm } from './strokeSelection';

export interface StageEngineOptions {
  mainCanvas: HTMLCanvasElement;
  topRuler: HTMLCanvasElement;
  leftRuler: HTMLCanvasElement;
  onCameraChange?: (zoom: number, panX: number, panY: number) => void;
  onCursorMove?: (mm: { x: number; y: number } | null) => void;
  onSelectBlock?: (blockId: string | null) => void;
  onBlockDragEnd?: (blockId: string, nudgeX: number, nudgeY: number) => void;
  onSelectRegion?: (regionId: string | null) => void;
  onCreateRegion?: (rect: { x_mm: number; y_mm: number; width_mm: number; height_mm: number }) => void;
  /** A frame drawn with the select tool. */
  onSelectRect?: (rect: RectMm) => void;
  onUpdateRegionRect?: (
    regionId: string,
    rect: { x_mm: number; y_mm: number; width_mm: number; height_mm: number },
  ) => void;
  onSelectObject?: (blockId: string | null) => void;
  onLocateBlockInEditor?: (blockId: string) => void;
  onSelectMissingGlyph?: (mg: MissingGlyphBox) => void;
  onDoubleClickFormula?: (box: PlacedBlockBox) => void;
  onUpdatePlacedImageBox?: (
    blockId: string,
    pageIndex: number,
    bboxMm: [number, number, number, number],
  ) => void;
  /** A blank found on the form was clicked while they are being reviewed. */
  onToggleFormBlank?: (index: number) => void;
  onPickMark?: (mm: { x: number; y: number }) => void;
  onCursorStyleChange?: (cursor: string) => void;
}

export interface AlignmentMarkView {
  index: number;
  x: number;
  y: number;
  recorded: boolean;
}

/** A blank found on the form, not a writing region yet. */
export interface FormBlankView {
  rect: RegionRect;
  name: string;
  checked: boolean;
}

export interface StageSceneSnapshot {
  theme: 'dark' | 'light';
  colors: StageColors;
  paths: DecodedPagePaths | null;
  /** Part of `paths` to write on its own; the rest is shown faded. */
  selectedPaths: DecodedPagePaths | null;
  config: LayoutConfig;
  profile: MachineProfile;
  blocks: DocBlock[];
  placedBlocks: PlacedBlockBox[];
  missingGlyphs: MissingGlyphBox[];
  pageIndex: number;
  /** Page whose blocks and regions apply; differs from pageIndex when a name list fills a template. */
  templatePageIndex: number;
  underlayUrl: string | null;
  underlayOpacity: number;
  underlayRectMm: { x: number; y: number; w: number; h: number };
  hasPageBackground: boolean;
  activeMargins: MarginsMM;
  activeRuled: RuledConfig;
  activeGridColPitchMm?: number | null;
  autoLinesPerPage?: number | null;
  showTravel: boolean;
  showBbox: boolean;
  showUnderlay: boolean;
  showRuled: boolean;
  showRegions: boolean;
  showMissingGlyphs: boolean;
  inkColor: string;
  stageTool: 'pan' | 'select' | 'draw_region' | 'pick_mark';
  /** Page points used to locate the sheet; empty while the guide is closed. */
  alignmentMarks: AlignmentMarkView[];
  /** Blanks under review; empty at all other times. */
  formBlanks: FormBlankView[];
  /** Colours of a multi-colour layout by pen index; null when `inkColor` applies to everything */
  penColors: string[] | null;
  selectedRegionId: string | null;
  selectedBlockId: string | null;
  selectedObjectId: string | null;
  activeMissingGlyphId: string | null;
  playbackProgress: number;
  machineState: MachineState;
}

export type ResizeHandle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w';

export const HANDLE_CURSORS: Record<ResizeHandle, string> = {
  nw: 'nwse-resize',
  se: 'nwse-resize',
  ne: 'nesw-resize',
  sw: 'nesw-resize',
  n: 'ns-resize',
  s: 'ns-resize',
  e: 'ew-resize',
  w: 'ew-resize',
};

export const BASE_PX_PER_MM = 2.85;

export interface RegionRect {
  x_mm: number;
  y_mm: number;
  width_mm: number;
  height_mm: number;
}

export interface DrawDraftState {
  tool: 'select' | 'draw_region';
  startX: number;
  startY: number;
  curX: number;
  curY: number;
}

export interface RegionDragState {
  regionId: string;
  mode: 'move' | 'resize';
  handle?: ResizeHandle;
  startX: number;
  startY: number;
  origRect: RegionRect;
  curRect: RegionRect;
}

export interface DragBlockState {
  blockId: string;
  startWorldX: number;
  startWorldY: number;
  origNudgeX: number;
  origNudgeY: number;
  curNudgeX: number;
  curNudgeY: number;
}

export interface PlacedImageDragState {
  blockId: string;
  pageIndex: number;
  mode: 'move' | 'resize';
  handle?: ResizeHandle;
  startX: number;
  startY: number;
  origBox: [number, number, number, number];
  curBox: [number, number, number, number];
}

export interface PulseHighlightState {
  bboxMm: [number, number, number, number];
  /** Defaults to the accent colour. */
  color?: string;
  untilMs: number;
}
