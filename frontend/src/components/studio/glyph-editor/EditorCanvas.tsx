import React, { useRef, useState } from 'react';
import {
  boxOf,
  hitPoint,
  hitStroke,
  insertPoint,
  mapStrokes,
  movePoint,
  moveStrokes,
  rotateAround,
  scaleAround,
  simplify,
  toPath,
  UPM,
  type Pt,
  type Strokes,
} from './geometry';

export type Tool = 'move' | 'points' | 'draw';

export interface Selection {
  /** A stroke, or the whole character */
  stroke: number | 'all' | null;
  point: number | null;
}

interface EditorCanvasProps {
  char: string;
  strokes: Strokes;
  /** Drawn faintly below, for comparison */
  under: Strokes | null;
  template: Strokes | null;
  baselineY: number;
  tool: Tool;
  selection: Selection;
  reach: number;
  showOrder: boolean;
  onSelect: (selection: Selection) => void;
  onChange: (strokes: Strokes) => void;
}

const PAD = 50;
const HANDLE = 15;
const ROTATE_GAP = 55;

type Drag =
  | { kind: 'move'; from: Pt; start: Strokes; chosen: Set<number> }
  | { kind: 'scale'; cx: number; cy: number; dist: number; start: Strokes; chosen: Set<number> }
  | { kind: 'rotate'; cx: number; cy: number; angle: number; start: Strokes; chosen: Set<number> }
  | { kind: 'point'; from: Pt; start: Strokes; stroke: number; point: number }
  | { kind: 'draw'; line: Pt[] };

export const chosenStrokes = (strokes: Strokes, stroke: Selection['stroke']): Set<number> =>
  new Set(stroke === 'all' ? strokes.keys() : stroke === null ? [] : [stroke]);

export const EditorCanvas: React.FC<EditorCanvasProps> = ({
  char, strokes, under, template, baselineY, tool, selection, reach, showOrder, onSelect, onChange,
}) => {
  const svgRef = useRef<SVGSVGElement>(null);
  const dragRef = useRef<Drag | null>(null);
  // What the drag would give, shown until the pointer is released
  const [live, setLive] = useState<Strokes | null>(null);
  const [line, setLine] = useState<Pt[] | null>(null);

  const shown = live ?? strokes;
  const chosen = chosenStrokes(shown, selection.stroke);
  const box = tool === 'move' ? boxOf(shown.filter((_, i) => chosen.has(i))) : null;
  const rotateY = box && (box.y0 - ROTATE_GAP > -PAD + HANDLE ? box.y0 - ROTATE_GAP : box.y1 + ROTATE_GAP);

  const locate = (e: React.PointerEvent | React.MouseEvent): { p: Pt; within: number } => {
    const rect = svgRef.current!.getBoundingClientRect();
    const k = (UPM + 2 * PAD) / rect.width;
    const p: Pt = [(e.clientX - rect.left) * k - PAD, (e.clientY - rect.top) * k - PAD];
    const touch = 'pointerType' in e && e.pointerType === 'touch';
    return { p, within: (touch ? 24 : 12) * k };
  };

  const begin = (p: Pt, within: number): Drag | null => {
    if (tool === 'draw') return { kind: 'draw', line: [p] };

    if (tool === 'points') {
      if (typeof selection.stroke === 'number') {
        const point = hitPoint(strokes[selection.stroke], p, within);
        if (point >= 0) {
          onSelect({ stroke: selection.stroke, point });
          return { kind: 'point', from: p, start: strokes, stroke: selection.stroke, point };
        }
      }
      const hit = hitStroke(strokes, p, within);
      onSelect({ stroke: hit?.stroke ?? null, point: null });
      return null;
    }

    if (box && rotateY !== null) {
      const cx = (box.x0 + box.x1) / 2;
      const cy = (box.y0 + box.y1) / 2;
      if (Math.hypot(p[0] - cx, p[1] - rotateY) < within + HANDLE) {
        return { kind: 'rotate', cx, cy, angle: Math.atan2(p[1] - cy, p[0] - cx), start: strokes, chosen };
      }
      for (const [x, y] of corners(box)) {
        if (Math.hypot(p[0] - x, p[1] - y) < within + HANDLE / 2) {
          // The opposite corner stays where it is
          const ox = box.x0 + box.x1 - x;
          const oy = box.y0 + box.y1 - y;
          return { kind: 'scale', cx: ox, cy: oy, dist: Math.hypot(x - ox, y - oy), start: strokes, chosen };
        }
      }
    }
    const inBox = box && p[0] > box.x0 && p[0] < box.x1 && p[1] > box.y0 && p[1] < box.y1;
    if (selection.stroke === 'all' && inBox) return { kind: 'move', from: p, start: strokes, chosen };
    const hit = hitStroke(strokes, p, within);
    if (!hit) {
      onSelect({ stroke: null, point: null });
      return null;
    }
    onSelect({ stroke: hit.stroke, point: null });
    return { kind: 'move', from: p, start: strokes, chosen: new Set([hit.stroke]) };
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0 || !e.isPrimary) return;
    const { p, within } = locate(e);
    dragRef.current = begin(p, within);
    if (dragRef.current) svgRef.current?.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const drag = dragRef.current;
    if (!drag || !e.isPrimary) return;
    const { p } = locate(e);
    switch (drag.kind) {
      case 'move':
        setLive(moveStrokes(drag.start, drag.chosen, p[0] - drag.from[0], p[1] - drag.from[1]));
        break;
      case 'scale': {
        const k = Math.max(0.05, Math.hypot(p[0] - drag.cx, p[1] - drag.cy) / Math.max(drag.dist, 1));
        // At the edge of the box the last size that fits stays
        setLive((prev) => mapStrokes(drag.start, drag.chosen, scaleAround(drag.cx, drag.cy, k)) ?? prev);
        break;
      }
      case 'rotate': {
        const turn = Math.atan2(p[1] - drag.cy, p[0] - drag.cx) - drag.angle;
        setLive((prev) => mapStrokes(drag.start, drag.chosen, rotateAround(drag.cx, drag.cy, turn)) ?? prev);
        break;
      }
      case 'point':
        setLive(
          movePoint(drag.start, drag.stroke, drag.point, p[0] - drag.from[0], p[1] - drag.from[1], reach),
        );
        break;
      case 'draw': {
        const q: Pt = [
          Math.round(Math.min(UPM, Math.max(0, p[0]))),
          Math.round(Math.min(UPM, Math.max(0, p[1]))),
        ];
        drag.line.push(q);
        setLine([...drag.line]);
        break;
      }
    }
  };

  const finish = (keep: boolean) => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (keep && drag?.kind === 'draw') {
      const pts = simplify(drag.line.slice(1), 5);
      const length = pts.reduce(
        (sum, q, i) => (i ? sum + Math.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) : 0), 0,
      );
      if (length >= 15) {
        onChange([...strokes, pts]);
        onSelect({ stroke: strokes.length, point: null });
      }
    } else if (keep && live) {
      onChange(live);
    }
    setLive(null);
    setLine(null);
  };

  const onDoubleClick = (e: React.MouseEvent) => {
    if (tool !== 'points') return;
    const { p, within } = locate(e);
    const hit = hitStroke(strokes, p, within);
    if (!hit || hitPoint(strokes[hit.stroke], p, within / 2) >= 0) return;
    onChange(insertPoint(strokes, hit.stroke, hit.segment, hit.at));
    onSelect({ stroke: hit.stroke, point: hit.segment + 1 });
  };

  return (
    <svg
      ref={svgRef}
      className={`glyph-editor-canvas is-${tool}`}
      viewBox={`${-PAD} ${-PAD} ${UPM + 2 * PAD} ${UPM + 2 * PAD}`}
      role="img"
      aria-label={`「${char}」的笔画，共 ${shown.length} 笔`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={() => finish(true)}
      onPointerCancel={() => finish(false)}
      onDoubleClick={onDoubleClick}
    >
      <rect className="ge-box" width={UPM} height={UPM} />
      <path className="ge-guide" d={`M0 500H1000M500 0V1000M0 ${baselineY}H1000`} />
      {template && <path className="ge-template" d={template.map(toPath).join('')} />}
      {under && <path className="ge-under" d={under.map(toPath).join('')} />}
      {shown.map((s, i) => (
        <path key={i} className={`ge-stroke ${chosen.has(i) ? 'is-chosen' : ''}`} d={toPath(s)} />
      ))}
      {line && <path className="ge-stroke is-chosen" d={toPath(line)} />}

      {showOrder &&
        shown.map((s, i) => {
          const [ax, ay] = s[s.length - 2];
          const [ex, ey] = s[s.length - 1];
          const deg = (Math.atan2(ey - ay, ex - ax) * 180) / Math.PI;
          return (
            <g key={i} className={`ge-order ${chosen.has(i) ? 'is-chosen' : ''}`}>
              <path d="M0 0L-26 -13V13Z" transform={`translate(${ex} ${ey}) rotate(${deg})`} />
              <circle cx={s[0][0]} cy={s[0][1]} r={19} />
              <text x={s[0][0]} y={s[0][1]} dy="0.36em">
                {i + 1}
              </text>
            </g>
          );
        })}

      {tool === 'points' &&
        typeof selection.stroke === 'number' &&
        shown[selection.stroke]?.map(([x, y], i) => (
          <circle
            key={i}
            className={`ge-point ${selection.point === i ? 'is-chosen' : ''}`}
            cx={x}
            cy={y}
            r={selection.point === i ? 13 : 9}
          />
        ))}

      {box && rotateY !== null && (
        <g className="ge-handles">
          <rect className="ge-frame" x={box.x0} y={box.y0} width={box.x1 - box.x0} height={box.y1 - box.y0} />
          {corners(box).map(([x, y], i) => (
            <rect key={i} x={x - HANDLE} y={y - HANDLE} width={HANDLE * 2} height={HANDLE * 2} />
          ))}
          <circle cx={(box.x0 + box.x1) / 2} cy={rotateY} r={HANDLE + 2} />
        </g>
      )}
    </svg>
  );
};

function corners(box: { x0: number; y0: number; x1: number; y1: number }): Pt[] {
  return [
    [box.x0, box.y0],
    [box.x1, box.y0],
    [box.x1, box.y1],
    [box.x0, box.y1],
  ];
}
