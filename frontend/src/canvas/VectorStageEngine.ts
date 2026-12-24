import {
  matchesPageScope,
  type MissingGlyphBox,
  type PlacedBlockBox,
  type WritingRegion,
} from '../api/types';
import { telemetryBus } from '../stores/telemetryBus';
import {
  computeOverlayBoxes,
  hitTestOverlayBlocks,
  worldDeltaToOverlayNudge,
  type OverlayBlockBox,
} from './overlayHitTest';
import { hitTestRegionBody, hitTestRegionHandle } from './regionGeometry';
import { renderRulers } from './rulerRenderer';
import {
  renderAlignmentMarksLayer,
  renderDrawDraftLayer,
  renderFormBlanksLayer,
  renderMatBackgroundLayer,
  renderMissingGlyphsLayer,
  renderOverlayBoxesLayer,
  renderPaperSheetAndGuidesLayer,
  renderPenCrosshairLayer,
  renderPlacedObjectsLayer,
  renderProgressStrokesLayer,
  renderPulseHighlightLayer,
  renderTravelAndBboxLayer,
  renderWritingRegionsLayer,
  strokeAtProgress,
} from './stageLayers';
import {
  BASE_PX_PER_MM,
  HANDLE_CURSORS,
  type DragBlockState,
  type DrawDraftState,
  type PlacedImageDragState,
  type PulseHighlightState,
  type RegionDragState,
  type ResizeHandle,
  type StageEngineOptions,
  type StageSceneSnapshot,
} from './stageTypes';
import { prefersReducedMotion } from '../utils/motion';
import { paintStrokes } from './penPaint';
import { paintPageInk, StrokeLayerCache } from './strokeCache';
import { UnderlayImageCache } from './underlayCache';

export type { StageEngineOptions, StageSceneSnapshot } from './stageTypes';

interface Point {
  x: number;
  y: number;
}

interface Camera {
  zoom: number;
  panX: number;
  panY: number;
}

interface CameraTween {
  from: Camera;
  to: Camera;
  startMs: number;
  durationMs: number;
}

/** Rest after which the still part of the picture is drawn exactly and kept. */
const SETTLE_MS = 120;
const PAGE_FADE_MS = 180;
/** Time between two position reports of the machine. */
const PEN_GLIDE_MS = 100;
const PEN_FRAME_MS = 25;
/** A panel changes the stage by more than this in one step, a dragged window edge by less. */
const PANEL_STEP_PX = 60;

function glidePoint(glide: { from: Point; to: Point; startMs: number }, now: number): Point {
  const t = Math.max(0, Math.min(1, (now - glide.startMs) / PEN_GLIDE_MS));
  return {
    x: glide.from.x + (glide.to.x - glide.from.x) * t,
    y: glide.from.y + (glide.to.y - glide.from.y) * t,
  };
}

/**
 * Pure TypeScript 6-Layer Canvas 2D Vector Stage Engine with demand-driven RAF scheduling.
 */
export class VectorStageEngine {
  private mainCanvas: HTMLCanvasElement;
  private topRuler: HTMLCanvasElement;
  private leftRuler: HTMLCanvasElement;
  private opts: StageEngineOptions;

  private strokeCache = new StrokeLayerCache();
  private underlayCache = new UnderlayImageCache();

  // Camera state
  private zoom = 1;
  private panX = 40;
  private panY = 24;

  // Scene state pushed from React
  private scene: StageSceneSnapshot | null = null;
  private overlayBoxes: OverlayBlockBox[] = [];
  private hoveredBlockId: string | null = null;
  private cursorMm: { x: number; y: number } | null = null;

  // Interaction state
  private dragBlock: DragBlockState | null = null;
  private activeRegions: WritingRegion[] = [];
  private hoveredRegionId: string | null = null;
  private hoveredHandle: ResizeHandle | null = null;
  private drawDraft: DrawDraftState | null = null;
  private regionDrag: RegionDragState | null = null;
  private hoveredObjectId: string | null = null;
  private imageDrag: PlacedImageDragState | null = null;
  private pulseHighlight: PulseHighlightState | null = null;
  private cameraTween: CameraTween | null = null;
  private lastCursorStyle = '';

  // Frame trail history for FRAMING animation
  private penTrail: Array<{ x: number; y: number }> = [];

  // The machine reports its position ten times a second; the drawn pen glides between the reports
  private penTimer: number | null = null;
  private penGlide: { from: Point; to: Point; startMs: number } | null = null;

  /** The still part of the picture, reused while only the pen, the pointer or a highlight moves. */
  private baseCanvas: HTMLCanvasElement | null = null;
  private baseKey = '';
  /** Finished strokes already on the base; the next ones are added on top. */
  private baseStrokes = 0;
  private lastFrameKey = '';
  private sceneVersion = 0;
  private shownPageIndex = -1;
  private cameraMovedAt = -Infinity;
  private settleTimer: number | null = null;
  private pageFadeStart: number | null = null;
  private rulerKey = '';
  private refitToolbarHeight: number | null = null;

  // Demand-driven RAF handle
  private rafId: number | null = null;
  private destroyed = false;
  private unsubStatus: (() => void) | null = null;
  private unsubProgress: (() => void) | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private stageRect: { x: number; y: number; w: number; h: number } | null = null;
  private lastFit: { zoom: number; panX: number; panY: number; toolbarHeight: number } | null = null;

  constructor(opts: StageEngineOptions) {
    this.opts = opts;
    this.mainCanvas = opts.mainCanvas;
    this.topRuler = opts.topRuler;
    this.leftRuler = opts.leftRuler;

    this.unsubStatus = telemetryBus.subscribeStatus((st) => {
      if (st.machine_state === 'FRAMING') {
        const at = st.page_pos ?? st.wpos;
        this.penTrail.push({ x: at.x, y: at.y });
        if (this.penTrail.length > 80) this.penTrail.shift();
      } else if (this.penTrail.length > 0) {
        this.penTrail = [];
      }
      this.trackPen(st.machine_state === 'DISCONNECTED' ? null : (st.page_pos ?? st.wpos));
      this.scheduleRender();
    });

    this.unsubProgress = telemetryBus.subscribeProgress(() => {
      this.scheduleRender();
    });

    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(this.mainCanvas);
  }

  destroy(): void {
    this.destroyed = true;
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.settleTimer !== null) {
      window.clearTimeout(this.settleTimer);
      this.settleTimer = null;
    }
    if (this.penTimer !== null) {
      window.clearTimeout(this.penTimer);
      this.penTimer = null;
    }
    this.cameraTween = null;
    if (this.baseCanvas) this.baseCanvas.width = this.baseCanvas.height = 0;
    this.unsubStatus?.();
    this.unsubProgress?.();
    this.resizeObserver?.disconnect();
    this.strokeCache.destroy();
    this.underlayCache.destroy();
  }

  /** Side panels and the log drawer resize the stage: keep the sheet fitted, or at least centred. */
  private handleResize(): void {
    const { x, y } = this.mainCanvas.getBoundingClientRect();
    const w = this.mainCanvas.clientWidth;
    const h = this.mainCanvas.clientHeight;
    const prev = this.stageRect;
    this.stageRect = { x, y, w, h };
    if (prev && prev.w > 0 && w > 0 && (prev.w !== w || prev.h !== h)) {
      const f = this.lastFit;
      const goal = this.cameraTween?.to ?? this.getCamera();
      const wasFitted = f && f.zoom === goal.zoom && f.panX === goal.panX && f.panY === goal.panY;
      const toolbarHeight = this.refitToolbarHeight ?? (wasFitted ? f.toolbarHeight : null);
      this.refitToolbarHeight = null;

      // A panel that opens moves the stage in one step: hold the sheet where it was on the screen
      // and let it glide. While the window is being dragged the steps are small, so just follow.
      const glide = Math.abs(w - prev.w) + Math.abs(h - prev.h) > PANEL_STEP_PX;
      if (glide) {
        this.cameraTween = null;
        this.panX += prev.x - x;
        this.panY += prev.y - y;
      }
      const target =
        toolbarHeight !== null
          ? this.fitCamera(toolbarHeight)
          : {
              zoom: goal.zoom,
              panX: goal.panX + (w - prev.w) * 0.5,
              panY: goal.panY + (h - prev.h) * 0.5,
            };
      if (target) this.moveCamera(target, glide ? 240 : 0);
    }
    // Resizing clears nothing by itself, but the old picture would be shown stretched for a frame
    this.render();
  }

  /** The next resize, e.g. from a change of view, fits the page again wherever the camera is. */
  refitOnResize(toolbarHeight = 0): void {
    this.refitToolbarHeight = toolbarHeight;
  }

  private scheduleRender(): void {
    if (this.destroyed || this.rafId !== null) return;
    this.rafId = requestAnimationFrame(() => {
      this.rafId = null;
      if (!this.destroyed) {
        this.render();
      }
    });
  }

  updateScene(snapshot: StageSceneSnapshot): void {
    const prev = this.scene;
    if (prev?.paths && snapshot.paths && prev.paths !== snapshot.paths) {
      // Only a turned page fades in. An edited layout replaces the old one without flicker.
      if (this.shownPageIndex !== snapshot.pageIndex && !prefersReducedMotion()) {
        this.pageFadeStart = performance.now();
      }
    }
    if (snapshot.paths) this.shownPageIndex = snapshot.pageIndex;
    this.sceneVersion += 1;
    this.scene = snapshot;
    const pw = this.getPageWidthMm();
    const ph = this.getPageHeightMm();
    this.overlayBoxes = computeOverlayBoxes(
      snapshot.blocks,
      snapshot.templatePageIndex,
      snapshot.config.overlay,
      pw,
      ph,
    );
    this.activeRegions = (snapshot.config.regions || []).filter((r) =>
      matchesPageScope(r.page_scope, snapshot.templatePageIndex),
    );

    if (snapshot.underlayUrl) {
      this.underlayCache.ensureLoaded(snapshot.underlayUrl, () => {
        this.sceneVersion += 1;
        this.scheduleRender();
      });
    }

    this.scheduleRender();
  }

  private setCursorStyle(style: string): void {
    if (style !== this.lastCursorStyle) {
      this.lastCursorStyle = style;
      this.opts.onCursorStyleChange?.(style);
    }
  }

  /** Moves only the preview, without going through the rest of the scene. */
  setPlaybackProgress(progress: number): void {
    if (!this.scene || this.scene.playbackProgress === progress) return;
    this.scene.playbackProgress = progress;
    this.scheduleRender();
  }

  getCamera(): Camera {
    return { zoom: this.zoom, panX: this.panX, panY: this.panY };
  }

  /** `onCameraChange` reports where the camera is going, so quick clicks add up. */
  private moveCamera(to: Camera, durationMs: number): void {
    this.cameraMovedAt = performance.now();
    if (durationMs <= 0 || prefersReducedMotion()) {
      this.cameraTween = null;
      ({ zoom: this.zoom, panX: this.panX, panY: this.panY } = to);
    } else {
      this.cameraTween = { from: this.getCamera(), to, startMs: performance.now(), durationMs };
    }
    this.scheduleRender();
    this.opts.onCameraChange?.(to.zoom, to.panX, to.panY);
  }

  private stepCamera(now: number): void {
    const tw = this.cameraTween;
    if (!tw) return;
    const t = Math.max(0, Math.min(1, (now - tw.startMs) / tw.durationMs));
    const ease = 1 - Math.pow(1 - t, 3);
    this.cameraMovedAt = now;
    if (t >= 1) {
      // Exactly the target: a fitted page is recognised by comparing the camera
      ({ zoom: this.zoom, panX: this.panX, panY: this.panY } = tw.to);
      this.cameraTween = null;
      return;
    }
    this.zoom = tw.from.zoom + (tw.to.zoom - tw.from.zoom) * ease;
    this.panX = tw.from.panX + (tw.to.panX - tw.from.panX) * ease;
    this.panY = tw.from.panY + (tw.to.panY - tw.from.panY) * ease;
    this.scheduleRender();
  }

  private trackPen(pos: Point | null): void {
    if (!pos) {
      this.penGlide = null;
      return;
    }
    const now = performance.now();
    const prev = this.penGlide;
    if (prev && prev.to.x === pos.x && prev.to.y === pos.y) return;
    const from = prev && !prefersReducedMotion() ? glidePoint(prev, now) : pos;
    this.penGlide = { from, to: { x: pos.x, y: pos.y }, startMs: now };
  }

  focusWorldBox(
    bboxMm: [number, number, number, number],
    opts?: { color?: string; maxZoom?: number; durationMs?: number },
  ): void {
    const w = this.mainCanvas.clientWidth;
    const h = this.mainCanvas.clientHeight;
    if (w <= 0 || h <= 0) return;

    const [x0, y0, x1, y1] = bboxMm;
    const bw = Math.max(4, x1 - x0);
    const bh = Math.max(4, y1 - y0);
    const cx = (x0 + x1) * 0.5;
    const cy = (y0 + y1) * 0.5;

    const maxAllowedZoom = opts?.maxZoom ?? 2.4;
    const fitScaleX = (w * 0.52) / bw;
    const fitScaleY = (h * 0.42) / bh;
    const fitZoom = Math.min(fitScaleX, fitScaleY) / BASE_PX_PER_MM;
    const targetZoom = Math.max(0.55, Math.min(maxAllowedZoom, fitZoom));
    const targetScale = targetZoom * BASE_PX_PER_MM;
    const targetPanX = w * 0.5 - cx * targetScale;
    const targetPanY = h * 0.5 - cy * targetScale;

    this.pulseHighlight = {
      bboxMm,
      color: opts?.color,
      untilMs: performance.now() + 1250,
    };

    this.moveCamera(
      { zoom: targetZoom, panX: targetPanX, panY: targetPanY },
      opts?.durationMs ?? 260,
    );
  }

  /** `toolbarHeight`: px covered by the floating toolbar, so the page fits below it. */
  fitToViewport(toolbarHeight = 0): void {
    const first = this.lastFit === null;
    const target = this.fitCamera(toolbarHeight);
    if (target) this.moveCamera(target, first ? 0 : 240);
  }

  private fitCamera(toolbarHeight: number): Camera | null {
    const w = this.mainCanvas.clientWidth;
    const h = this.mainCanvas.clientHeight;
    if (w <= 0 || h <= 0) return null;
    const pw = this.getPageWidthMm();
    const ph = this.getPageHeightMm();

    const padX = 56;
    const padTop = Math.max(68, toolbarHeight + 26);
    const padBottom = 56;
    const availW = Math.max(120, w - padX * 2);
    const availH = Math.max(120, h - padTop - padBottom);

    const scale = Math.min(availW / pw, availH / ph);
    const zoom = Math.max(0.25, Math.min(4.5, scale / BASE_PX_PER_MM));
    const s = zoom * BASE_PX_PER_MM;
    const camera = {
      zoom,
      panX: (w - pw * s) * 0.5,
      panY: padTop + (availH - ph * s) * 0.5,
    };
    this.lastFit = { ...camera, toolbarHeight };
    return camera;
  }

  /** Zoom around a point of the stage. With a duration, steps taken in quick succession add up. */
  zoomAtScreenPoint(factor: number, sx: number, sy: number, durationMs = 0): void {
    const base = this.cameraTween?.to ?? this.getCamera();
    const zoom = Math.max(0.25, Math.min(5, base.zoom * factor));
    const k = zoom / base.zoom;
    this.moveCamera(
      { zoom, panX: sx - (sx - base.panX) * k, panY: sy - (sy - base.panY) * k },
      durationMs,
    );
  }

  panBy(dx: number, dy: number): void {
    // Dragging takes over from a movement that is still under way
    this.moveCamera({ zoom: this.zoom, panX: this.panX + dx, panY: this.panY + dy }, 0);
  }

  screenToWorld(sx: number, sy: number): { x: number; y: number } {
    const s = this.zoom * BASE_PX_PER_MM;
    return {
      x: (sx - this.panX) / s,
      y: (sy - this.panY) / s,
    };
  }

  handlePointerMove(sx: number, sy: number): void {
    const w = this.screenToWorld(sx, sy);
    this.cursorMm = w;
    this.opts.onCursorMove?.(w);

    const pw = this.getPageWidthMm();
    const ph = this.getPageHeightMm();

    if (this.drawDraft) {
      this.drawDraft.curX = Math.max(0, Math.min(pw, w.x));
      this.drawDraft.curY = Math.max(0, Math.min(ph, w.y));
      this.setCursorStyle('crosshair');
      this.scheduleRender();
      return;
    }

    if (this.imageDrag) {
      const dx = w.x - this.imageDrag.startX;
      const dy = w.y - this.imageDrag.startY;
      const [ox0, oy0, ox1, oy1] = this.imageDrag.origBox;
      const ow = Math.max(10, ox1 - ox0);
      const oh = Math.max(10, oy1 - oy0);
      const snap = (v: number) => Math.round(v * 2) / 2;

      if (this.imageDrag.mode === 'move') {
        const nx = Math.max(0, Math.min(pw - ow, snap(ox0 + dx)));
        const ny = Math.max(0, Math.min(ph - oh, snap(oy0 + dy)));
        this.imageDrag.curBox = [
          nx,
          ny,
          Number((nx + ow).toFixed(2)),
          Number((ny + oh).toFixed(2)),
        ];
        this.setCursorStyle('move');
      } else {
        const h = this.imageDrag.handle!;
        let x0 = ox0;
        let y0 = oy0;
        let x1 = ox1;
        let y1 = oy1;
        const minSize = 10;
        if (h.includes('w')) x0 = Math.max(0, Math.min(x1 - minSize, snap(ox0 + dx)));
        if (h.includes('e')) x1 = Math.min(pw, Math.max(x0 + minSize, snap(ox1 + dx)));
        if (h.includes('n')) y0 = Math.max(0, Math.min(y1 - minSize, snap(oy0 + dy)));
        if (h.includes('s')) y1 = Math.min(ph, Math.max(y0 + minSize, snap(oy1 + dy)));
        this.imageDrag.curBox = [
          Number(x0.toFixed(2)),
          Number(y0.toFixed(2)),
          Number(x1.toFixed(2)),
          Number(y1.toFixed(2)),
        ];
        this.setCursorStyle(HANDLE_CURSORS[h]);
      }
      this.scheduleRender();
      return;
    }

    if (this.regionDrag) {
      const dx = w.x - this.regionDrag.startX;
      const dy = w.y - this.regionDrag.startY;
      const orig = this.regionDrag.origRect;
      const snap = (v: number) => Math.round(v * 2) / 2;

      if (this.regionDrag.mode === 'move') {
        const nx = Math.max(0, Math.min(pw - orig.width_mm, snap(orig.x_mm + dx)));
        const ny = Math.max(0, Math.min(ph - orig.height_mm, snap(orig.y_mm + dy)));
        this.regionDrag.curRect = {
          x_mm: nx,
          y_mm: ny,
          width_mm: orig.width_mm,
          height_mm: orig.height_mm,
        };
        this.setCursorStyle('move');
      } else {
        const h = this.regionDrag.handle!;
        let x0 = orig.x_mm;
        let y0 = orig.y_mm;
        let x1 = orig.x_mm + orig.width_mm;
        let y1 = orig.y_mm + orig.height_mm;
        const minW = 5;
        const minH = 4;
        if (h.includes('w')) x0 = Math.max(0, Math.min(x1 - minW, snap(orig.x_mm + dx)));
        if (h.includes('e')) x1 = Math.min(pw, Math.max(x0 + minW, snap(orig.x_mm + orig.width_mm + dx)));
        if (h.includes('n')) y0 = Math.max(0, Math.min(y1 - minH, snap(orig.y_mm + dy)));
        if (h.includes('s')) y1 = Math.min(ph, Math.max(y0 + minH, snap(orig.y_mm + orig.height_mm + dy)));
        this.regionDrag.curRect = {
          x_mm: x0,
          y_mm: y0,
          width_mm: Number((x1 - x0).toFixed(2)),
          height_mm: Number((y1 - y0).toFixed(2)),
        };
        this.setCursorStyle(HANDLE_CURSORS[h]);
      }
      this.scheduleRender();
      return;
    }

    if (this.dragBlock && this.scene) {
      const dxWorld = w.x - this.dragBlock.startWorldX;
      const dyWorld = w.y - this.dragBlock.startWorldY;
      const [dnx, dny] = worldDeltaToOverlayNudge(this.scene.config.overlay, dxWorld, dyWorld);
      this.dragBlock.curNudgeX = Math.round((this.dragBlock.origNudgeX + dnx) * 2) / 2;
      this.dragBlock.curNudgeY = Math.round((this.dragBlock.origNudgeY + dny) * 2) / 2;
      this.setCursorStyle('move');
      this.scheduleRender();
      return;
    }

    if (this.scene && this.scene.stageTool !== 'pan') {
      this.hoveredRegionId = null;
      this.hoveredHandle = null;
      this.setCursorStyle('crosshair');
      this.scheduleRender();
      return;
    }

    if (this.formBlankAt(w.x, w.y) >= 0) {
      this.hoveredRegionId = null;
      this.hoveredHandle = null;
      this.setCursorStyle('pointer');
      this.scheduleRender();
      return;
    }

    if (this.scene?.showRegions && this.activeRegions.length > 0) {
      const s = this.zoom * BASE_PX_PER_MM;
      if (this.scene.selectedRegionId) {
        const selReg = this.activeRegions.find((r) => r.region_id === this.scene!.selectedRegionId);
        if (selReg) {
          const handle = hitTestRegionHandle(w.x, w.y, selReg, s);
          if (handle) {
            this.hoveredHandle = handle;
            this.hoveredRegionId = selReg.region_id;
            this.setCursorStyle(HANDLE_CURSORS[handle]);
            this.scheduleRender();
            return;
          }
        }
      }
      const hitReg = hitTestRegionBody(this.activeRegions, w.x, w.y);
      if (hitReg) {
        this.hoveredRegionId = hitReg.region_id;
        this.hoveredHandle = null;
        this.setCursorStyle('move');
        this.scheduleRender();
        return;
      }
    }
    this.hoveredRegionId = null;
    this.hoveredHandle = null;

    // Hit-test placed images (resize handles then body) & formulas for interactive affordances
    const s = this.zoom * BASE_PX_PER_MM;
    const placed = this.scene?.placedBlocks || [];
    const mediaBoxes = placed.filter((b) => b.block_type === 'figure' || b.block_type === 'chart');
    if (this.scene?.selectedObjectId) {
      const selMedia = mediaBoxes.find((b) => b.block_id === this.scene!.selectedObjectId);
      if (selMedia) {
        const [bx0, by0, bx1, by1] = selMedia.bbox_mm;
        const h = hitTestRegionHandle(
          w.x,
          w.y,
          { x_mm: bx0, y_mm: by0, width_mm: Math.max(4, bx1 - bx0), height_mm: Math.max(4, by1 - by0) },
          s,
        );
        if (h) {
          this.hoveredObjectId = selMedia.block_id;
          this.setCursorStyle(HANDLE_CURSORS[h]);
          this.scheduleRender();
          return;
        }
      }
    }
    const hitMedia = this.findHitBox(mediaBoxes, w.x, w.y, 1.5);
    if (hitMedia) {
      this.hoveredObjectId = hitMedia.block_id;
      this.hoveredBlockId = null;
      this.setCursorStyle('move');
      this.scheduleRender();
      return;
    }
    const formulaBoxes = this.orderedFormulaBoxes(placed);
    const hitFormula = this.findHitBox(formulaBoxes, w.x, w.y, 2.0);
    if (hitFormula) {
      this.hoveredObjectId = hitFormula.block_id;
      this.hoveredBlockId = null;
      this.setCursorStyle('pointer');
      this.scheduleRender();
      return;
    }

    if (this.scene?.showMissingGlyphs && this.scene.missingGlyphs.length > 0) {
      const hitMg = this.findHitMissingGlyph(this.scene.missingGlyphs, w.x, w.y, 1.4);
      if (hitMg) {
        this.hoveredObjectId = hitMg.block_id || null;
        this.hoveredBlockId = null;
        this.setCursorStyle('pointer');
        this.scheduleRender();
        return;
      }
    }

    const otherBoxes = placed.filter(
      (b) =>
        b.block_type !== 'figure' &&
        b.block_type !== 'chart' &&
        b.block_type !== 'formula_block' &&
        b.block_type !== 'formula_inline',
    );
    const hitOther = this.findHitBox(otherBoxes, w.x, w.y, 1.0);
    if (hitOther) {
      this.hoveredObjectId = hitOther.block_id;
      this.hoveredBlockId = null;
      this.setCursorStyle('pointer');
      this.scheduleRender();
      return;
    }
    this.hoveredObjectId = null;

    if (this.scene?.config.mode === 'overlay') {
      const hit = hitTestOverlayBlocks(this.overlayBoxes, w.x, w.y);
      const nextHover = hit ? hit.block.block_id : null;
      if (nextHover !== this.hoveredBlockId) {
        this.hoveredBlockId = nextHover;
      }
      this.setCursorStyle(hit ? 'move' : 'grab');
    } else {
      if (this.hoveredBlockId !== null) {
        this.hoveredBlockId = null;
      }
      this.setCursorStyle('grab');
    }

    this.scheduleRender();
  }

  handlePointerLeave(): void {
    this.cursorMm = null;
    this.hoveredBlockId = null;
    this.hoveredRegionId = null;
    this.hoveredHandle = null;
    this.hoveredObjectId = null;
    this.opts.onCursorMove?.(null);
    this.scheduleRender();
  }

  private orderedFormulaBoxes(placed: PlacedBlockBox[]): PlacedBlockBox[] {
    const inline = placed.filter((b) => b.block_type === 'formula_inline');
    const display = placed.filter((b) => b.block_type === 'formula_block');
    return [...display, ...inline];
  }

  private findHitBox(
    boxes: PlacedBlockBox[],
    wx: number,
    wy: number,
    tolMm: number,
  ): PlacedBlockBox | null {
    for (let i = boxes.length - 1; i >= 0; i--) {
      const b = boxes[i];
      const [x0, y0, x1, y1] = b.bbox_mm;
      if (wx >= x0 - tolMm && wx <= x1 + tolMm && wy >= y0 - tolMm && wy <= y1 + tolMm) {
        return b;
      }
    }
    return null;
  }

  private findHitMissingGlyph(
    boxes: MissingGlyphBox[],
    wx: number,
    wy: number,
    tolMm: number,
  ): MissingGlyphBox | null {
    for (let i = boxes.length - 1; i >= 0; i--) {
      const b = boxes[i];
      const [x0, y0, x1, y1] = b.bbox_mm;
      if (wx >= x0 - tolMm && wx <= x1 + tolMm && wy >= y0 - tolMm && wy <= y1 + tolMm) {
        return b;
      }
    }
    return null;
  }

  handleCanvasClick(sx: number, sy: number): boolean {
    const scene = this.scene;
    if (!scene) return false;
    const w = this.screenToWorld(sx, sy);

    if (scene.showMissingGlyphs && scene.missingGlyphs.length > 0) {
      const hitMg = this.findHitMissingGlyph(scene.missingGlyphs, w.x, w.y, 1.4);
      if (hitMg) {
        this.pulseHighlight = {
          bboxMm: hitMg.bbox_mm,
          color: '#DC2626',
          untilMs: performance.now() + 1250,
        };
        this.opts.onSelectMissingGlyph?.(hitMg);
        this.scheduleRender();
        return true;
      }
    }

    const placed = scene.placedBlocks || [];
    const formulaBoxes = this.orderedFormulaBoxes(placed);
    const hitF = this.findHitBox(formulaBoxes, w.x, w.y, 2.0);
    if (hitF) {
      this.opts.onSelectObject?.(hitF.block_id);
      this.opts.onLocateBlockInEditor?.(hitF.block_id);
      this.scheduleRender();
      return true;
    }

    const otherBoxes = placed.filter(
      (b) =>
        b.block_type !== 'figure' &&
        b.block_type !== 'chart' &&
        b.block_type !== 'formula_block' &&
        b.block_type !== 'formula_inline',
    );
    const hitOther = this.findHitBox(otherBoxes, w.x, w.y, 1.0);
    if (hitOther) {
      this.opts.onSelectObject?.(hitOther.block_id);
      this.opts.onLocateBlockInEditor?.(hitOther.block_id);
      this.scheduleRender();
      return true;
    }
    return false;
  }

  handleDoubleClick(sx: number, sy: number): boolean {
    const scene = this.scene;
    if (!scene) return false;
    const w = this.screenToWorld(sx, sy);
    const formulaBoxes = this.orderedFormulaBoxes(scene.placedBlocks || []);
    const hitF = this.findHitBox(formulaBoxes, w.x, w.y, 2.2);
    if (hitF) {
      this.opts.onSelectObject?.(hitF.block_id);
      this.opts.onDoubleClickFormula?.(hitF);
      this.scheduleRender();
      return true;
    }
    return false;
  }

  private formBlankAt(x: number, y: number): number {
    return (this.scene?.formBlanks ?? []).findIndex(
      ({ rect: r }) =>
        x >= r.x_mm && x <= r.x_mm + r.width_mm && y >= r.y_mm && y <= r.y_mm + r.height_mm,
    );
  }

  handlePointerDown(sx: number, sy: number): 'region' | 'object' | 'block' | 'none' {
    const scene = this.scene;
    if (!scene) return 'none';
    const w = this.screenToWorld(sx, sy);
    const pw = this.getPageWidthMm();
    const ph = this.getPageHeightMm();

    if (scene.stageTool === 'pick_mark') {
      if (w.x >= 0 && w.x <= pw && w.y >= 0 && w.y <= ph) {
        const snap = (v: number) => Math.round(v * 10) / 10;
        this.opts.onPickMark?.({ x: snap(w.x), y: snap(w.y) });
      }
      return 'none';
    }

    if (scene.stageTool === 'draw_region' || scene.stageTool === 'select') {
      const cx = Math.max(0, Math.min(pw, w.x));
      const cy = Math.max(0, Math.min(ph, w.y));
      this.drawDraft = { tool: scene.stageTool, startX: cx, startY: cy, curX: cx, curY: cy };
      this.scheduleRender();
      return 'region';
    }

    const blank = this.formBlankAt(w.x, w.y);
    if (blank >= 0) {
      this.opts.onToggleFormBlank?.(blank);
      return 'none';
    }

    if (scene.showRegions && scene.selectedRegionId) {
      const selReg = this.activeRegions.find((r) => r.region_id === scene.selectedRegionId);
      if (selReg) {
        const handle = hitTestRegionHandle(w.x, w.y, selReg, this.zoom * BASE_PX_PER_MM);
        if (handle) {
          const origRect = {
            x_mm: selReg.x_mm,
            y_mm: selReg.y_mm,
            width_mm: selReg.width_mm,
            height_mm: selReg.height_mm,
          };
          this.regionDrag = {
            regionId: selReg.region_id,
            mode: 'resize',
            handle,
            startX: w.x,
            startY: w.y,
            origRect,
            curRect: { ...origRect },
          };
          this.scheduleRender();
          return 'region';
        }
      }
    }

    if (scene.showRegions && this.activeRegions.length > 0) {
      const hitReg = hitTestRegionBody(this.activeRegions, w.x, w.y);
      if (hitReg) {
        this.opts.onSelectRegion?.(hitReg.region_id);
        this.opts.onSelectBlock?.(null);
        const origRect = {
          x_mm: hitReg.x_mm,
          y_mm: hitReg.y_mm,
          width_mm: hitReg.width_mm,
          height_mm: hitReg.height_mm,
        };
        this.regionDrag = {
          regionId: hitReg.region_id,
          mode: 'move',
          startX: w.x,
          startY: w.y,
          origRect,
          curRect: { ...origRect },
        };
        this.scheduleRender();
        return 'region';
      }
    }

    // Interactive figure/chart objects (handles first, then body move)
    const mediaBoxes = (scene.placedBlocks || []).filter(
      (b) => b.block_type === 'figure' || b.block_type === 'chart',
    );
    if (scene.selectedObjectId) {
      const selMedia = mediaBoxes.find((b) => b.block_id === scene.selectedObjectId);
      if (selMedia) {
        const [bx0, by0, bx1, by1] = selMedia.bbox_mm;
        const h = hitTestRegionHandle(
          w.x,
          w.y,
          { x_mm: bx0, y_mm: by0, width_mm: Math.max(4, bx1 - bx0), height_mm: Math.max(4, by1 - by0) },
          this.zoom * BASE_PX_PER_MM,
        );
        if (h) {
          this.imageDrag = {
            blockId: selMedia.block_id,
            pageIndex: selMedia.page_index,
            mode: 'resize',
            handle: h,
            startX: w.x,
            startY: w.y,
            origBox: [bx0, by0, bx1, by1],
            curBox: [bx0, by0, bx1, by1],
          };
          this.scheduleRender();
          return 'object';
        }
      }
    }
    const hitMedia = this.findHitBox(mediaBoxes, w.x, w.y, 1.5);
    if (hitMedia) {
      this.opts.onSelectRegion?.(null);
      this.opts.onSelectBlock?.(null);
      this.opts.onSelectObject?.(hitMedia.block_id);
      const [bx0, by0, bx1, by1] = hitMedia.bbox_mm;
      this.imageDrag = {
        blockId: hitMedia.block_id,
        pageIndex: hitMedia.page_index,
        mode: 'move',
        startX: w.x,
        startY: w.y,
        origBox: [bx0, by0, bx1, by1],
        curBox: [bx0, by0, bx1, by1],
      };
      this.scheduleRender();
      return 'object';
    }

    if (scene.config.mode === 'overlay') {
      const hit = hitTestOverlayBlocks(this.overlayBoxes, w.x, w.y);
      if (hit) {
        this.opts.onSelectRegion?.(null);
        this.opts.onSelectObject?.(null);
        this.opts.onSelectBlock?.(hit.block.block_id);
        this.dragBlock = {
          blockId: hit.block.block_id,
          startWorldX: w.x,
          startWorldY: w.y,
          origNudgeX: hit.nudgeX,
          origNudgeY: hit.nudgeY,
          curNudgeX: hit.nudgeX,
          curNudgeY: hit.nudgeY,
        };
        this.scheduleRender();
        return 'block';
      }
    }

    this.opts.onSelectRegion?.(null);
    this.opts.onSelectBlock?.(null);
    this.opts.onSelectObject?.(null);
    this.scheduleRender();
    return 'none';
  }

  handlePointerUp(): void {
    if (this.imageDrag) {
      const { blockId, pageIndex, origBox, curBox } = this.imageDrag;
      this.imageDrag = null;
      const moved =
        Math.abs(curBox[0] - origBox[0]) > 0.6 ||
        Math.abs(curBox[1] - origBox[1]) > 0.6 ||
        Math.abs(curBox[2] - origBox[2]) > 0.6 ||
        Math.abs(curBox[3] - origBox[3]) > 0.6;
      if (moved) {
        this.opts.onUpdatePlacedImageBox?.(blockId, pageIndex, curBox);
      }
      this.scheduleRender();
      return;
    }

    if (this.drawDraft) {
      const { tool, startX, startY, curX, curY } = this.drawDraft;
      this.drawDraft = null;
      if (tool === 'select') {
        const rect = {
          x0: Math.min(startX, curX),
          y0: Math.min(startY, curY),
          x1: Math.max(startX, curX),
          y1: Math.max(startY, curY),
        };
        // A mere click must not throw away what is selected
        if (Math.hypot(rect.x1 - rect.x0, rect.y1 - rect.y0) >= 1) this.opts.onSelectRect?.(rect);
        this.scheduleRender();
        return;
      }
      const snap = (v: number) => Math.round(v * 2) / 2;
      const x0 = snap(Math.min(startX, curX));
      const y0 = snap(Math.min(startY, curY));
      const x1 = snap(Math.max(startX, curX));
      const y1 = snap(Math.max(startY, curY));
      const w = Number((x1 - x0).toFixed(1));
      const h = Number((y1 - y0).toFixed(1));
      if (w >= 4.0 && h >= 3.0) {
        this.opts.onCreateRegion?.({ x_mm: x0, y_mm: y0, width_mm: w, height_mm: h });
      }
      this.scheduleRender();
      return;
    }

    if (this.regionDrag) {
      const { regionId, origRect, curRect } = this.regionDrag;
      this.regionDrag = null;
      if (
        Math.abs(curRect.x_mm - origRect.x_mm) > 0.05 ||
        Math.abs(curRect.y_mm - origRect.y_mm) > 0.05 ||
        Math.abs(curRect.width_mm - origRect.width_mm) > 0.05 ||
        Math.abs(curRect.height_mm - origRect.height_mm) > 0.05
      ) {
        this.opts.onUpdateRegionRect?.(regionId, curRect);
      }
      this.scheduleRender();
      return;
    }

    if (this.dragBlock) {
      const { blockId, origNudgeX, origNudgeY, curNudgeX, curNudgeY } = this.dragBlock;
      this.dragBlock = null;
      if (Math.abs(curNudgeX - origNudgeX) > 0.05 || Math.abs(curNudgeY - origNudgeY) > 0.05) {
        this.opts.onBlockDragEnd?.(blockId, curNudgeX, curNudgeY);
      }
      this.scheduleRender();
    }
  }

  private getPageWidthMm(): number {
    if (!this.scene) return 210;
    return this.scene.paths?.widthMm || this.scene.config.page.width_mm || 210;
  }

  private getPageHeightMm(): number {
    if (!this.scene) return 297;
    return this.scene.paths?.heightMm || this.scene.config.page.height_mm || 297;
  }

  private render(): void {
    const scene = this.scene;
    if (!scene) return;

    const w = this.mainCanvas.clientWidth;
    const h = this.mainCanvas.clientHeight;
    if (w <= 0 || h <= 0) return;

    const now = performance.now();
    this.stepCamera(now);

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pxW = Math.round(w * dpr);
    const pxH = Math.round(h * dpr);
    if (this.mainCanvas.width !== pxW || this.mainCanvas.height !== pxH) {
      this.mainCanvas.width = pxW;
      this.mainCanvas.height = pxH;
    }

    // The backdrop covers every pixel, so the browser need not blend the canvas with the page
    const ctx = this.mainCanvas.getContext('2d', { alpha: false });
    if (!ctx) return;

    const s = this.zoom * BASE_PX_PER_MM;
    const paths = scene.selectedPaths ?? scene.paths;
    const liveProgress = telemetryBus.latestProgress;
    const isLiveRunning =
      (scene.machineState === 'RUNNING' ||
        scene.machineState === 'HOLDING' ||
        scene.machineState === 'PAUSED' ||
        scene.machineState === 'PEN_CHANGE') &&
      liveProgress !== null &&
      liveProgress.page_index === scene.pageIndex;
    const isPartialMode = isLiveRunning || scene.playbackProgress < 0.999;
    const targetStroke =
      paths && isPartialMode
        ? strokeAtProgress(paths, scene.playbackProgress, isLiveRunning ? liveProgress : null)
        : 0;
    // A selection stands out from the faded page like strokes already written
    const dimmed = isPartialMode || scene.selectedPaths !== null;
    const finishedStrokes = isPartialMode
      ? Math.max(0, targetStroke - 1)
      : (scene.selectedPaths?.strokeCount ?? 0);

    let inkAlpha = 1;
    if (this.pageFadeStart !== null) {
      inkAlpha = Math.min(1, (now - this.pageFadeStart) / PAGE_FADE_MS);
      if (inkAlpha >= 1 || isPartialMode) {
        inkAlpha = 1;
        this.pageFadeStart = null;
      } else {
        this.scheduleRender();
      }
    }

    // A frame that differs from the last one in its still part is drawn directly. Once that part
    // repeats, it is kept, and following frames only add what moves.
    const frameKey = [this.sceneVersion, s, this.panX, this.panY, pxW, pxH, isPartialMode, inkAlpha].join();
    const moving = now - this.cameraMovedAt < SETTLE_MS;
    const canKeep = frameKey === this.lastFrameKey && !moving && inkAlpha === 1;
    this.lastFrameKey = frameKey;

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (canKeep && this.ensureBase(frameKey, scene, w, h, dpr, s, dimmed, finishedStrokes)) {
      ctx.drawImage(this.baseCanvas!, 0, 0);
    } else {
      this.paintBase(ctx, scene, w, h, dpr, s, dimmed, inkAlpha, false, moving);
      if (finishedStrokes > 0) this.paintFinished(ctx, scene, dpr, s, 0, finishedStrokes);
      this.scheduleSettle();
    }

    const penPos = this.penGlide && glidePoint(this.penGlide, now);
    if (this.penGlide && now - this.penGlide.startMs < PEN_GLIDE_MS) this.schedulePenFrame();

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.save();
    ctx.translate(this.panX, this.panY);
    ctx.scale(s, s);

    const simPenXY = renderProgressStrokesLayer(
      ctx,
      scene,
      paths,
      s,
      targetStroke,
      // The outline ends where the pen is drawn
      penPos && this.penTrail.length > 0 ? [...this.penTrail.slice(0, -1), penPos] : this.penTrail,
    );

    if (scene.placedBlocks.length > 0) {
      renderPlacedObjectsLayer(
        ctx,
        scene.placedBlocks,
        scene.selectedObjectId,
        this.hoveredObjectId,
        this.imageDrag,
        scene.colors,
        s,
      );
    }

    if (scene.showMissingGlyphs && scene.missingGlyphs.length > 0) {
      renderMissingGlyphsLayer(ctx, scene.missingGlyphs, scene.activeMissingGlyphId, s);
    }

    if (this.pulseHighlight) {
      const keepAnim = renderPulseHighlightLayer(ctx, this.pulseHighlight, scene.colors, s);
      if (keepAnim) {
        this.scheduleRender();
      } else {
        this.pulseHighlight = null;
      }
    }

    if (scene.config.mode === 'overlay' && this.overlayBoxes.length > 0) {
      renderOverlayBoxesLayer(
        ctx,
        this.overlayBoxes,
        scene.selectedBlockId,
        this.hoveredBlockId,
        this.dragBlock,
        scene.colors,
        s,
      );
    }

    if (scene.showRegions && this.activeRegions.length > 0) {
      renderWritingRegionsLayer(
        ctx,
        this.activeRegions,
        scene.selectedRegionId,
        this.hoveredRegionId,
        this.regionDrag,
        scene.colors,
        s,
      );
    }

    if (scene.formBlanks.length > 0) {
      renderFormBlanksLayer(ctx, scene.formBlanks, scene.colors, s);
    }

    if (this.drawDraft) {
      renderDrawDraftLayer(ctx, this.drawDraft, scene.colors, s);
    }

    renderAlignmentMarksLayer(ctx, scene.alignmentMarks, scene.colors, s);
    renderPenCrosshairLayer(ctx, scene.machineState, telemetryBus.latestStatus, penPos, simPenXY, scene.colors, s);

    ctx.restore();

    const cursor = this.cursorMm;
    const rulerKey = [
      s, this.panX, this.panY, pxW, pxH, cursor?.x, cursor?.y, scene.colors.rulerBg, scene.colors.rulerCursor,
    ].join();
    if (rulerKey === this.rulerKey) return;
    this.rulerKey = rulerKey;
    renderRulers({
      topCanvas: this.topRuler,
      leftCanvas: this.leftRuler,
      scalePxPerMm: s,
      offsetX: this.panX,
      offsetY: this.panY,
      cursorMm: cursor,
      colors: scene.colors,
    });
  }

  /** Half the frames are enough for the pen, and writing can go on for hours. */
  private schedulePenFrame(): void {
    if (this.penTimer !== null) return;
    this.penTimer = window.setTimeout(() => {
      this.penTimer = null;
      this.scheduleRender();
    }, PEN_FRAME_MS);
  }

  /** Draw once more after the last change, to swap the scaled raster for exact strokes. */
  private scheduleSettle(): void {
    if (this.settleTimer !== null) window.clearTimeout(this.settleTimer);
    this.settleTimer = window.setTimeout(() => {
      this.settleTimer = null;
      this.scheduleRender();
    }, SETTLE_MS);
  }

  private ensureBase(
    key: string,
    scene: StageSceneSnapshot,
    w: number,
    h: number,
    dpr: number,
    s: number,
    dimmed: boolean,
    finishedStrokes: number,
  ): boolean {
    this.baseCanvas ??= document.createElement('canvas');
    const base = this.baseCanvas;
    const ctx = base.getContext('2d', { alpha: false });
    if (!ctx) return false;

    if (this.baseKey !== key || finishedStrokes < this.baseStrokes) {
      if (base.width !== this.mainCanvas.width || base.height !== this.mainCanvas.height) {
        base.width = this.mainCanvas.width;
        base.height = this.mainCanvas.height;
      }
      this.paintBase(ctx, scene, w, h, dpr, s, dimmed, 1, true, false);
      this.baseKey = key;
      this.baseStrokes = 0;
    }
    if (finishedStrokes > this.baseStrokes) {
      this.paintFinished(ctx, scene, dpr, s, this.baseStrokes, finishedStrokes);
      this.baseStrokes = finishedStrokes;
    }
    return true;
  }

  /** Backdrop, sheet and ink. `exact` strokes the paths; otherwise a raster is scaled to fit. */
  private paintBase(
    ctx: CanvasRenderingContext2D,
    scene: StageSceneSnapshot,
    w: number,
    h: number,
    dpr: number,
    s: number,
    dimmed: boolean,
    inkAlpha: number,
    exact: boolean,
    moving: boolean,
  ): void {
    const pw = this.getPageWidthMm();
    const ph = this.getPageHeightMm();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    renderMatBackgroundLayer(ctx, w, h, this.panX, this.panY, s, scene.colors);

    ctx.save();
    ctx.translate(this.panX, this.panY);
    ctx.scale(s, s);
    renderPaperSheetAndGuidesLayer(ctx, scene, pw, ph, s, this.underlayCache.get(scene.underlayUrl));

    const paths = scene.paths;
    if (paths && paths.vertexCount > 0) {
      if (exact) {
        paintPageInk(ctx, paths, s, scene.inkColor, scene.penColors, dimmed);
      } else {
        ctx.globalAlpha = inkAlpha;
        ctx.drawImage(
          this.strokeCache.ensure(paths, s, scene.inkColor, scene.penColors, dimmed, moving),
          0,
          0,
          pw,
          ph,
        );
        ctx.globalAlpha = 1;
      }
      renderTravelAndBboxLayer(
        ctx,
        scene.selectedPaths ? { ...scene, showTravel: false } : scene,
        scene.selectedPaths ?? paths,
        scene.profile.workspace_mm.x,
        scene.profile.workspace_mm.y,
        s,
      );
    }
    ctx.restore();
  }

  private paintFinished(
    ctx: CanvasRenderingContext2D,
    scene: StageSceneSnapshot,
    dpr: number,
    s: number,
    from: number,
    to: number,
  ): void {
    const paths = scene.selectedPaths ?? scene.paths;
    if (!paths) return;
    ctx.save();
    ctx.setTransform(dpr * s, 0, 0, dpr * s, dpr * this.panX, dpr * this.panY);
    ctx.lineWidth = Math.max(0.4, 0.85 / s);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    paintStrokes(ctx, paths, from, to, scene.inkColor, scene.penColors);
    ctx.restore();
  }
}
