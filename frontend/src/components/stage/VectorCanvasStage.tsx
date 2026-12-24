import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { FileInput, SquareDashedMousePointer, Type } from 'lucide-react';
import { restClient } from '../../api/restClient';
import {
  effectiveAutoFontRatio,
  resolveDirectedTypography,
  resolvePageRuleForIndex,
  underlaySource,
} from '../../api/types';
import { VectorStageEngine } from '../../canvas/VectorStageEngine';
import { alignmentMarkViews, useAlignmentStore } from '../../stores/useAlignmentStore';
import { isJobRunning } from '../../stores/loadStoredLayout';
import { useFormFieldsStore, useShownFormFields } from '../../stores/useFormFieldsStore';
import { layoutPens } from '../../utils/pens';
import { selectTemplatePageIndex, useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { usePageSelection, useSelectionStore, type SelectMode } from '../../stores/useSelectionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { CanvasImageToolbar } from './CanvasImageToolbar';
import { MissingGlyphNavigator } from './MissingGlyphNavigator';
import { PageFilmstrip } from './PageFilmstrip';
import { SelectionBar } from './SelectionBar';
import { StageFloatingBar } from './StageFloatingBar';
import { StageZoomBar } from './StageZoomBar';

const PARSE_STAGES = [
  'upload',
  'convert',
  'mineru_layout',
  'mineru_ocr',
  'mineru_formula',
  'mineru_table',
  'assemble',
];

export const VectorCanvasStage: React.FC = () => {
  const mainCanvasRef = useRef<HTMLCanvasElement>(null);
  const topStackRef = useRef<HTMLDivElement>(null);
  const topRulerRef = useRef<HTMLCanvasElement>(null);
  const leftRulerRef = useRef<HTMLCanvasElement>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const cursorHudRef = useRef<HTMLSpanElement>(null);
  const engineRef = useRef<VectorStageEngine | null>(null);
  const panStartRef = useRef<{ x: number; y: number } | null>(null);
  /** Set by a key held when the frame was finished; otherwise the mode chosen in the bar applies. */
  const selectModeRef = useRef<SelectMode | undefined>(undefined);
  const clickCandidateRef = useRef<{ x: number; y: number; sx: number; sy: number } | null>(null);

  const [spacePressed, setSpacePressed] = useState(false);
  const [isPanning, setIsPanning] = useState(false);
  const [hoverCursor, setHoverCursor] = useState<string>('grab');

  const theme = useViewportStore((s) => s.theme);
  const colors = useViewportStore((s) => s.stageColors);
  const lastSyncedZoomRef = useRef<number>(useViewportStore.getState().zoom);
  const fitNonce = useViewportStore((s) => s.fitNonce);
  const showTravel = useViewportStore((s) => s.showTravel);
  const showBbox = useViewportStore((s) => s.showBbox);
  const showUnderlay = useViewportStore((s) => s.showUnderlay);
  const showRuled = useViewportStore((s) => s.showRuled);
  const showRegions = useViewportStore((s) => s.showRegions);
  const showMissingGlyphs = useViewportStore((s) => s.showMissingGlyphs);
  const inkColor = useViewportStore((s) => s.inkColor);
  const stageTool = useViewportStore((s) => s.stageTool);
  const workspaceView = useViewportStore((s) => s.workspaceView);
  const selectedRegionId = useViewportStore((s) => s.selectedRegionId);
  const selectedBlockId = useViewportStore((s) => s.selectedBlockId);
  const selectedObjectId = useViewportStore((s) => s.selectedObjectId);
  const activeMissingGlyphId = useViewportStore((s) => s.activeMissingGlyphId);
  const cameraFocusRequest = useViewportStore((s) => s.cameraFocusRequest);
  const clearCameraFocus = useViewportStore((s) => s.clearCameraFocus);

  const currentDoc = useDocumentLayoutStore((s) => s.currentDoc);
  const blocks = useDocumentLayoutStore((s) => s.blocks);
  const config = useDocumentLayoutStore((s) => s.config);
  const backgrounds = useDocumentLayoutStore((s) => s.backgrounds);
  const layout = useDocumentLayoutStore((s) => s.layout);
  const currentPageIndex = useDocumentLayoutStore((s) => s.currentPageIndex);
  const templatePage = useDocumentLayoutStore(selectTemplatePageIndex);
  const activePagePaths = useDocumentLayoutStore((s) => s.activePagePaths);
  const selectedPaths = usePageSelection()?.paths ?? null;
  const composing = useDocumentLayoutStore((s) => s.composing);
  const parseTask = useDocumentLayoutStore((s) => s.parseTask);
  const setOverlayBlockNudge = useDocumentLayoutStore((s) => s.setOverlayBlockNudge);
  const addRegion = useDocumentLayoutStore((s) => s.addRegion);
  const updateRegion = useDocumentLayoutStore((s) => s.updateRegion);

  const openImportPreview = useDocumentLayoutStore((s) => s.openImportPreview);
  const openModal = useViewportStore((s) => s.openModal);

  // Calibration drawings do not follow the page outline, so do not light it up for them.
  const machineState = useMachineStore((s) =>
    s.machineState === 'FRAMING' && s.framingKind !== 'frame' ? 'IDLE' : s.machineState,
  );
  const profiles = useMachineStore((s) => s.profiles);
  const activeProfileId = useMachineStore((s) => s.activeProfileId);
  const profile =
    profiles.find((p) => p.profile_id === activeProfileId) ??
    useMachineStore.getState().getActiveProfile();

  const alignmentOpen = useAlignmentStore((s) => s.open);
  const alignmentPoints = useAlignmentStore((s) => s.points);
  const alignmentState = useAlignmentStore((s) => s.state);
  const pickIndex = useAlignmentStore((s) => s.pickIndex);
  const alignmentMarks = useMemo(
    () => (alignmentOpen ? alignmentMarkViews(alignmentPoints, alignmentState) : []),
    [alignmentOpen, alignmentPoints, alignmentState],
  );

  const formBlanks = useShownFormFields();

  // Mount VectorStageEngine once
  useEffect(() => {
    if (!mainCanvasRef.current || !topRulerRef.current || !leftRulerRef.current) return;
    const engine = new VectorStageEngine({
      mainCanvas: mainCanvasRef.current,
      topRuler: topRulerRef.current,
      leftRuler: leftRulerRef.current,
      onCameraChange: (z, px, py) => {
        lastSyncedZoomRef.current = z;
        useViewportStore.getState().setCamera(z, px, py);
      },
      onCursorMove: (mm) => {
        if (cursorHudRef.current) {
          cursorHudRef.current.textContent = mm
            ? `X ${mm.x.toFixed(1)} · Y ${mm.y.toFixed(1)} mm`
            : 'X --.- · Y --.- mm';
        }
      },
      onSelectBlock: (blockId) => {
        useViewportStore.getState().setSelectedBlockId(blockId);
      },
      onBlockDragEnd: (blockId, nx, ny) => {
        useDocumentLayoutStore.getState().setOverlayBlockNudge(blockId, nx, ny);
      },
      onSelectRegion: (regionId) => {
        useViewportStore.getState().setSelectedRegionId(regionId);
      },
      onCreateRegion: (rect) => {
        const vp = useViewportStore.getState();
        const docState = useDocumentLayoutStore.getState();
        const role = vp.newRegionRole;
        const countSame = docState.config.regions.filter((r) => r.role === role).length + 1;
        const created = docState.addRegion({
          name: role === 'body' ? `正文区域 #${countSame}` : `字段 #${countSame}`,
          role,
          field_key: role === 'field' ? `field_${countSame}` : '',
          text: '',
          page_scope: String(selectTemplatePageIndex(docState) + 1),
          x_mm: rect.x_mm,
          y_mm: rect.y_mm,
          width_mm: rect.width_mm,
          height_mm: rect.height_mm,
          single_line: role === 'field',
          valign: role === 'field' ? 'middle' : 'top',
        });
        vp.setStageTool('pan');
        vp.setLeftTab('form');
        vp.pushToast(`已划定「${created.name}」(${rect.width_mm}×${rect.height_mm} mm)`, 'success');
      },
      onSelectRect: (rect) => {
        useSelectionStore.getState().selectRect(rect, selectModeRef.current);
      },
      onUpdateRegionRect: (regionId, rect) => {
        useDocumentLayoutStore.getState().updateRegion(regionId, rect, true);
      },
      onSelectObject: (blockId) => {
        useViewportStore.getState().setSelectedObjectId(blockId);
      },
      onLocateBlockInEditor: (blockId) => {
        const vp = useViewportStore.getState();
        if (vp.workspaceView === 'canvas') {
          vp.setWorkspaceView('split');
        }
        vp.requestEditorScroll(blockId);
      },
      onSelectMissingGlyph: (mg) => {
        void useDocumentLayoutStore.getState().focusMissingGlyph(mg);
      },
      onDoubleClickFormula: (box) => {
        const docState = useDocumentLayoutStore.getState();
        const docId = docState.currentDoc?.doc_id;
        if (!docId) return;
        const blk = docState.blocks.find((b) => b.block_id === box.block_id);
        let initLatex = box.latex ?? blk?.latex ?? '';
        if (box.inline_index !== null && box.inline_index !== undefined && blk?.inlines) {
          const inl = blk.inlines[box.inline_index];
          if (inl && inl.t === 'math') initLatex = inl.latex;
        }
        useViewportStore.getState().openFormulaEditor({
          docId,
          blockId: box.block_id,
          inlineIndex: box.inline_index ?? null,
          initialLatex: initLatex,
          assetName: blk?.asset_name ?? null,
        });
      },
      onUpdatePlacedImageBox: (blockId, pageIdx, bboxMm) => {
        void useDocumentLayoutStore.getState().patchDocumentBlock(blockId, {
          placement: 'float',
          page_index: pageIdx,
          float_box_mm: bboxMm,
        });
      },
      onToggleFormBlank: (index) => {
        useFormFieldsStore.getState().toggle(index);
      },
      onPickMark: (mm) => {
        useAlignmentStore.getState().setPoint(mm);
      },
      onCursorStyleChange: (c) => {
        setHoverCursor(c);
      },
    });
    engineRef.current = engine;
    const fitRaf = requestAnimationFrame(() => {
      if (!useViewportStore.getState().cameraFocusRequest) {
        engine.fitToViewport(topStackRef.current?.offsetHeight);
      }
    });
    return () => {
      cancelAnimationFrame(fitRaf);
      engine.destroy();
      engineRef.current = null;
    };
  }, [addRegion, updateRegion]);

  // Push scene snapshots to engine (resolving per-page background_id & underlay physical rect!)
  useEffect(() => {
    const engine = engineRef.current;
    if (!engine) return;

    const pageSummary = layout?.pages[currentPageIndex];
    const resolvedRule = resolvePageRuleForIndex(config.page_rules, templatePage);
    const sheet = underlaySource(config, currentDoc, layout, currentPageIndex);
    const effectiveBgId = sheet.backgroundId;
    const effectiveBgOpacity =
      typeof pageSummary?.background_opacity === 'number'
        ? pageSummary.background_opacity
        : resolvedRule?.background_opacity ?? 0.72;

    const pdfUnderlayUrl = sheet.docId ? restClient.getPageImageUrl(sheet.docId, templatePage) : null;

    const underlayUrl =
      config.mode === 'overlay' && pdfUnderlayUrl
        ? pdfUnderlayUrl
        : effectiveBgId
          ? restClient.getBackgroundImageUrl(effectiveBgId)
          : null;

    const underlayOpacity =
      config.mode === 'overlay' && pdfUnderlayUrl
        ? config.overlay.underlay_opacity
        : effectiveBgOpacity;

    const hasPageBackground = Boolean(
      effectiveBgId && !(config.mode === 'overlay' && pdfUnderlayUrl),
    );

    const activeMargins = resolvedRule?.margins_mm ?? config.page.margins_mm;
    const rawRuled = resolvedRule?.ruled ?? config.text.ruled;
    const pageW = activePagePaths?.widthMm || config.page.width_mm || 210;
    const pageH = activePagePaths?.heightMm || config.page.height_mm || 297;
    const effLinesPerPage =
      resolvedRule?.lines_per_page !== null && resolvedRule?.lines_per_page !== undefined
        ? resolvedRule.lines_per_page
        : config.text.lines_per_page;
    const effCharsPerLine =
      resolvedRule?.chars_per_line !== null && resolvedRule?.chars_per_line !== undefined
        ? resolvedRule.chars_per_line
        : config.text.chars_per_line;
    const stageResolved = resolveDirectedTypography(config.text.writing_direction, {
      areaW: Math.max(10, pageW - activeMargins.left - activeMargins.right),
      areaH: Math.max(10, pageH - activeMargins.top - activeMargins.bottom),
      fontSizeMm: resolvedRule?.font_size_mm ?? config.text.font_size_mm,
      lineSpacing: resolvedRule?.line_spacing ?? config.text.line_spacing,
      lineSpacingMm: resolvedRule?.line_spacing_mm ?? config.text.line_spacing_mm,
      charSpacing: config.text.char_spacing,
      charScaleX: config.text.char_scale_x,
      charScaleY: config.text.char_scale_y,
      ruledStyle: rawRuled.style,
      ruledPitchMm: rawRuled.pitch_mm,
      linesPerPage: effLinesPerPage,
      charsPerLine: effCharsPerLine,
      autoFontSize: resolvedRule?.auto_font_size ?? config.text.auto_font_size,
      autoFontRatio: effectiveAutoFontRatio(config),
    });
    const activeRuled =
      rawRuled.style !== 'none' && effLinesPerPage !== null
        ? { ...rawRuled, pitch_mm: stageResolved.ruled_pitch_mm }
        : rawRuled;
    const ox = config.page.underlay_offset_x_mm || 0;
    const oy = config.page.underlay_offset_y_mm || 0;

    let underlayRectMm = { x: ox, y: oy, w: pageW, h: pageH };
    if (config.mode === 'overlay' && pdfUnderlayUrl) {
      underlayRectMm = { x: 0, y: 0, w: pageW, h: pageH };
    } else if (config.page.underlay_fit === 'custom') {
      underlayRectMm = {
        x: ox,
        y: oy,
        w: config.page.underlay_width_mm ?? pageW,
        h: config.page.underlay_height_mm ?? pageH,
      };
    } else if (config.page.underlay_fit === 'contain' && effectiveBgId) {
      const bg = backgrounds.find((b) => b.background_id === effectiveBgId);
      if (bg && bg.width_mm > 0 && bg.height_mm > 0) {
        const s = Math.min(pageW / bg.width_mm, pageH / bg.height_mm);
        const rw = bg.width_mm * s;
        const rh = bg.height_mm * s;
        underlayRectMm = {
          x: (pageW - rw) * 0.5 + ox,
          y: (pageH - rh) * 0.5 + oy,
          w: rw,
          h: rh,
        };
      }
    }

    const pens = layoutPens(layout);
    engine.updateScene({
      theme,
      colors,
      paths: activePagePaths,
      selectedPaths,
      config,
      profile,
      blocks,
      placedBlocks: pageSummary?.placed_blocks ?? [],
      missingGlyphs: pageSummary?.missing_glyphs ?? [],
      pageIndex: currentPageIndex,
      templatePageIndex: templatePage,
      underlayUrl,
      underlayOpacity,
      underlayRectMm,
      hasPageBackground,
      activeMargins,
      activeRuled,
      activeGridColPitchMm: stageResolved.grid_col_pitch_mm,
      autoLinesPerPage: effLinesPerPage,
      showTravel,
      showBbox,
      showUnderlay,
      showRuled,
      showRegions,
      showMissingGlyphs,
      inkColor,
      penColors: pens.length > 0 ? pens.map((p) => p.color) : null,
      stageTool,
      selectedRegionId,
      selectedBlockId,
      selectedObjectId,
      activeMissingGlyphId,
      playbackProgress: useViewportStore.getState().playbackProgress,
      machineState,
      alignmentMarks,
      formBlanks,
    });
  }, [
    theme,
    colors,
    activePagePaths,
    selectedPaths,
    config,
    backgrounds,
    layout,
    profile,
    blocks,
    currentDoc,
    currentPageIndex,
    templatePage,
    showTravel,
    showBbox,
    showUnderlay,
    showRuled,
    showRegions,
    showMissingGlyphs,
    inkColor,
    stageTool,
    selectedRegionId,
    selectedBlockId,
    selectedObjectId,
    activeMissingGlyphId,
    machineState,
    alignmentMarks,
    formBlanks,
  ]);

  // Fit-to-viewport requests
  useEffect(() => {
    if (useViewportStore.getState().cameraFocusRequest) return;
    engineRef.current?.fitToViewport(topStackRef.current?.offsetHeight);
  }, [fitNonce, config.page.width_mm, config.page.height_mm]);

  // Before the stage reports its new size
  useLayoutEffect(() => {
    engineRef.current?.refitOnResize(topStackRef.current?.offsetHeight);
  }, [workspaceView]);

  // Focus world box tween on Editor <-> Canvas or Missing Glyph jump (waits until new page paths are loaded)
  useEffect(() => {
    if (!cameraFocusRequest) return;
    if (cameraFocusRequest.pageIndex !== currentPageIndex) return;
    if (!activePagePaths || !engineRef.current) return;
    const req = cameraFocusRequest;
    const raf = requestAnimationFrame(() => {
      engineRef.current?.focusWorldBox(req.bboxMm, {
        color: req.color,
        maxZoom: req.maxZoom,
      });
      clearCameraFocus();
    });
    return () => cancelAnimationFrame(raf);
  }, [cameraFocusRequest, currentPageIndex, activePagePaths, clearCameraFocus]);

  // Zoom buttons and the stroke preview change on every frame, so they bypass React
  useEffect(
    () =>
      useViewportStore.subscribe((s) => {
        const engine = engineRef.current;
        const canvas = mainCanvasRef.current;
        if (!engine || !canvas) return;
        engine.setPlaybackProgress(s.playbackProgress);

        const last = lastSyncedZoomRef.current;
        if (Math.abs(s.zoom - last) < 1e-4) return;
        lastSyncedZoomRef.current = s.zoom;
        engine.zoomAtScreenPoint(s.zoom / last, canvas.clientWidth * 0.5, canvas.clientHeight * 0.5, 160);
      }),
    [],
  );

  // Global keyboard shortcuts (Space = pan, arrows = nudge/jog)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target?.tagName === 'INPUT' ||
        target?.tagName === 'TEXTAREA' ||
        target?.tagName === 'SELECT' ||
        target?.isContentEditable;

      const ms = useMachineStore.getState().machineState;

      if (e.key === 'Escape') {
        // E-STOP and closing dialogs live in useGlobalShortcuts
        if (e.defaultPrevented) return;
        const vp = useViewportStore.getState();
        if (!vp.activeModal && !vp.formulaEditorTarget) {
          if (vp.stageTool !== 'pan') {
            vp.setStageTool('pan');
          } else if (vp.selectedRegionId) {
            vp.setSelectedRegionId(null);
          } else if (vp.selectedBlockId) {
            vp.setSelectedBlockId(null);
          } else if (!isJobRunning()) {
            useSelectionStore.getState().clear();
          }
        }
        return;
      }

      if (inInput) return;
      if (useViewportStore.getState().activeModal || useViewportStore.getState().formulaEditorTarget) return;

      if (e.altKey && (e.key === '[' || e.key === ']')) {
        e.preventDefault();
        const docStore = useDocumentLayoutStore.getState();
        const vp = useViewportStore.getState();
        const allMg = (docStore.layout?.pages ?? []).flatMap((p) => p.missing_glyphs ?? []);
        if (allMg.length > 0) {
          const curIdx = allMg.findIndex((m) => m.id === vp.activeMissingGlyphId);
          const base =
            curIdx >= 0
              ? curIdx
              : Math.max(0, allMg.findIndex((m) => m.page_index >= docStore.currentPageIndex));
          const next = (base + (e.key === '[' ? -1 : 1) + allMg.length) % allMg.length;
          void docStore.focusMissingGlyph(allMg[next]);
        }
        return;
      }

      if (e.ctrlKey || e.metaKey || e.altKey) return;

      if (e.code === 'Space') {
        if (e.shiftKey) return; // pause/resume, see useGlobalShortcuts
        // Let Space activate a button reached with the keyboard
        if (target?.tagName === 'BUTTON' && target.matches(':focus-visible')) return;
        e.preventDefault();
        setSpacePressed(true);
        return;
      }

      const vp = useViewportStore.getState();
      const docStore = useDocumentLayoutStore.getState();

      if (e.key === '0') {
        vp.requestFit();
      } else if (e.key === '1') {
        vp.setZoom100();
      } else if (e.key === '=' || e.key === '+') {
        vp.zoomBy(1.15);
      } else if (e.key === '-') {
        vp.zoomBy(0.87);
      } else if (e.key === 'r' || e.key === 'R') {
        if (vp.stageTool === 'draw_region') {
          vp.setStageTool('pan');
        } else {
          vp.setShowRegions(true);
          vp.setStageTool('draw_region');
        }
      } else if (e.key === 'm' || e.key === 'M') {
        vp.setStageTool(vp.stageTool === 'select' ? 'pan' : 'select');
      } else if (e.key === 'v' || e.key === 'V') {
        vp.setStageTool('pan');
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && vp.selectedRegionId) {
        e.preventDefault();
        docStore.removeRegion(vp.selectedRegionId);
      } else if (e.key === 't' || e.key === 'T') {
        vp.toggleTravel();
      } else if (e.key === 'b' || e.key === 'B') {
        vp.toggleBbox();
      } else if (e.key === 'u' || e.key === 'U') {
        vp.toggleUnderlay();
      } else if (e.key === 'k' || e.key === 'K') {
        vp.setIsPlayingPreview(!vp.isPlayingPreview);
      } else if (e.key === '[') {
        void docStore.setCurrentPageIndex(docStore.currentPageIndex - 1);
      } else if (e.key === ']') {
        void docStore.setCurrentPageIndex(docStore.currentPageIndex + 1);
      } else if (
        vp.selectedBlockId &&
        docStore.config.mode === 'overlay' &&
        ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)
      ) {
        e.preventDefault();
        const step = e.shiftKey ? 2.0 : 0.5;
        const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0;
        const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0;
        docStore.nudgeOverlayBlock(vp.selectedBlockId, dx, dy);
      } else if (
        vp.jogKeyboardActive &&
        ms === 'IDLE' &&
        ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'w', 'a', 's', 'd', 'W', 'A', 'S', 'D', 'p', 'P'].includes(e.key)
      ) {
        e.preventDefault();
        const m = useMachineStore.getState();
        if (e.key === 'p' || e.key === 'P') {
          void m.setPen(m.pen === 'up' ? 'down' : 'up');
          return;
        }
        const st = m.jogStepMm;
        const dx =
          e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A'
            ? -st
            : e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D'
              ? st
              : 0;
        const dy =
          e.key === 'ArrowUp' || e.key === 'w' || e.key === 'W'
            ? -st
            : e.key === 'ArrowDown' || e.key === 's' || e.key === 'S'
              ? st
              : 0;
        if (dx !== 0 || dy !== 0) {
          void m.jog(dx, dy);
        }
      }
    };

    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code === 'Space') {
        setSpacePressed(false);
        setIsPanning(false);
        panStartRef.current = null;
      }
    };

    const onBlur = () => {
      setSpacePressed(false);
      setIsPanning(false);
      panStartRef.current = null;
      engineRef.current?.handlePointerUp();
    };

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('blur', onBlur);
    };
  }, [setOverlayBlockNudge]);

  // Attach native non-passive wheel listener so e.preventDefault() reliably prevents page scroll
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const onNativeWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = mainCanvasRef.current?.getBoundingClientRect();
      if (!rect || !engineRef.current) return;
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      // A mouse wheel turns in coarse notches, a touchpad sends many small steps
      const px = e.deltaMode === WheelEvent.DOM_DELTA_LINE ? e.deltaY * 33 : e.deltaY;
      const isNotch = !e.ctrlKey && Math.abs(px) >= 50;
      const step = isNotch ? Math.sign(px) * 0.115 : px * (e.ctrlKey ? 0.01 : 0.0025);
      engineRef.current.zoomAtScreenPoint(
        Math.exp(-Math.max(-0.25, Math.min(0.25, step))),
        sx,
        sy,
        isNotch ? 120 : 0,
      );
    };
    el.addEventListener('wheel', onNativeWheel, { passive: false });
    return () => {
      el.removeEventListener('wheel', onNativeWheel);
    };
  }, []);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.target !== mainCanvasRef.current) return;
    const rect = mainCanvasRef.current?.getBoundingClientRect();
    if (!rect || !engineRef.current) return;
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;

    if (spacePressed || e.button === 1) {
      e.preventDefault();
      setIsPanning(true);
      panStartRef.current = { x: e.clientX, y: e.clientY };
      e.currentTarget.setPointerCapture(e.pointerId);
      return;
    }

    if (e.button === 0) {
      const hit = engineRef.current.handlePointerDown(sx, sy);
      if (hit === 'region' || hit === 'block' || hit === 'object') {
        clickCandidateRef.current = null;
        e.currentTarget.setPointerCapture(e.pointerId);
      } else if (stageTool === 'pan') {
        clickCandidateRef.current = { x: e.clientX, y: e.clientY, sx, sy };
        setIsPanning(true);
        panStartRef.current = { x: e.clientX, y: e.clientY };
        e.currentTarget.setPointerCapture(e.pointerId);
      }
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (isPanning && panStartRef.current && engineRef.current) {
      const dx = e.clientX - panStartRef.current.x;
      const dy = e.clientY - panStartRef.current.y;
      panStartRef.current = { x: e.clientX, y: e.clientY };
      engineRef.current.panBy(dx, dy);
      return;
    }
    const rect = mainCanvasRef.current?.getBoundingClientRect();
    if (!rect || !engineRef.current) return;
    engineRef.current.handlePointerMove(e.clientX - rect.left, e.clientY - rect.top);
  };

  const handlePointerUp = (e?: React.PointerEvent<HTMLDivElement>) => {
    if (e && e.currentTarget.hasPointerCapture?.(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (isPanning) {
      setIsPanning(false);
      panStartRef.current = null;
      const cand = clickCandidateRef.current;
      clickCandidateRef.current = null;
      if (e && cand && Math.hypot(e.clientX - cand.x, e.clientY - cand.y) <= 5) {
        engineRef.current?.handleCanvasClick(cand.sx, cand.sy);
      }
    }
    selectModeRef.current = e?.shiftKey ? 'add' : e?.altKey ? 'remove' : undefined;
    engineRef.current?.handlePointerUp();
  };

  const activeStageIndex = parseTask
    ? Math.max(0, PARSE_STAGES.indexOf(parseTask.stage))
    : -1;

  // Nothing chosen yet: greet in the middle of the paper. Otherwise stay out of the way.
  const isUntouched =
    !currentDoc &&
    stageTool === 'pan' &&
    config.regions.length === 0 &&
    !resolvePageRuleForIndex(config.page_rules, templatePage)?.background_id;

  return (
    <main
      className="stage-wrap"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        const f = e.dataTransfer.files?.[0];
        if (f) void openImportPreview(f);
      }}
    >
      <div className="ruler-corner mono">mm</div>
      <canvas ref={topRulerRef} className="ruler-top" />
      <canvas ref={leftRulerRef} className="ruler-left" />

      <div
        ref={viewportRef}
        className={`canvas-viewport ${
          isPanning
            ? 'panning'
            : spacePressed
              ? 'space-ready'
              : stageTool !== 'pan'
                ? 'draw-region'
                : ''
        }`}
        style={{
          cursor: isPanning
            ? 'grabbing'
            : spacePressed
              ? 'grab'
              : stageTool !== 'pan'
                ? 'crosshair'
                : hoverCursor || 'grab',
        }}
        onPointerDown={handlePointerDown}
        onDoubleClick={(e) => {
          const rect = mainCanvasRef.current?.getBoundingClientRect();
          if (!rect || !engineRef.current) return;
          engineRef.current.handleDoubleClick(e.clientX - rect.left, e.clientY - rect.top);
        }}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onPointerLeave={() => {
          handlePointerUp();
          engineRef.current?.handlePointerLeave();
        }}
      >
        <canvas ref={mainCanvasRef} className="stage-canvas" />
        {composing && <div className="stage-busy" />}

        <CanvasImageToolbar />
        <div className="stage-top-stack">
          <div ref={topStackRef} className="stage-toolbar-slot">
            <StageFloatingBar />
          </div>
          <MissingGlyphNavigator />
        </div>

        {parseTask && (
          <div className="parse-toast">
            <div className="row-between">
              <span style={{ fontWeight: 700, fontSize: 12.5 }}>
                正在解析文稿 · {parseTask.stage}
              </span>
              <span className="mono" style={{ color: 'var(--accent-primary)', fontWeight: 700 }}>
                {Math.round(parseTask.pct)}%
              </span>
            </div>
            <div className="stage-steps">
              {PARSE_STAGES.map((st, idx) => (
                <div
                  key={st}
                  className={`stage-step ${
                    idx < activeStageIndex ? 'done' : idx === activeStageIndex ? 'active' : ''
                  }`}
                  title={st}
                />
              ))}
            </div>
            <div className="row-between" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <span>{parseTask.message || '正在处理页面…'}</span>
              {parseTask.page_count ? (
                <span className="mono">
                  {(parseTask.page ?? 0) + 1}/{parseTask.page_count} 页
                </span>
              ) : null}
            </div>
          </div>
        )}

        {!activePagePaths && !parseTask && (
          <div className={`stage-empty ${isUntouched ? 'is-welcome' : ''}`}>
            {isUntouched && (
              <>
                <h2>从一份文稿开始</h2>
                <p>把 Word、PDF 或 Markdown 文件拖到这里，或者直接输入要写的文字。</p>
              </>
            )}
            <div className="stage-empty-actions">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => importRef.current?.click()}
              >
                <FileInput size={15} /> 导入文件
              </button>
              <button type="button" className="btn" onClick={() => openModal('quick-text')}>
                <Type size={15} /> 输入文字
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  const vp = useViewportStore.getState();
                  vp.setShowRegions(true);
                  vp.setStageTool('draw_region');
                }}
              >
                <SquareDashedMousePointer size={15} /> 画书写区域
              </button>
            </div>
            <input
              ref={importRef}
              type="file"
              accept=".docx,.pdf,.txt,.md"
              style={{ display: 'none' }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void openImportPreview(f);
                e.target.value = '';
              }}
            />
          </div>
        )}

        {stageTool === 'draw_region' && (
          <div className="stage-tip" role="status">
            在纸上按住左键拖出区域，按 Esc 退出
          </div>
        )}

        <SelectionBar />

        {stageTool === 'pick_mark' && (
          <div className="stage-tip" role="status">
            点一下表格上的第 {pickIndex + 1} 个对位点，滚轮可放大，按 Esc 退出
          </div>
        )}

        <PageFilmstrip />
        <StageZoomBar cursorRef={cursorHudRef} />
      </div>
    </main>
  );
};
