import React, { useRef, useState } from 'react';
import { finishStroke, toSvgPath, type InkPoint, type InkStroke } from '../../utils/inkStroke';

interface InkPadProps {
  /** Size of the coordinate system; the pad fills the available width */
  width: number;
  height: number;
  label: string;
  strokes: readonly InkStroke[];
  onStroke: (stroke: InkStroke) => void;
  disabled?: boolean;
  className?: string;
  /** Guide lines, in the same coordinates */
  children?: React.ReactNode;
}

/** Remembered while the page is open: whoever has a pen rests the hand on the screen. */
let penSeen = false;

/** Draw with a pen, a finger or the mouse. Strokes are reported one by one, in the order written. */
export const InkPad: React.FC<InkPadProps> = ({
  width, height, label, strokes, onStroke, disabled = false, className = '', children,
}) => {
  const svgRef = useRef<SVGSVGElement>(null);
  const rawRef = useRef<{ pointerId: number; line: InkPoint[] } | null>(null);
  const [live, setLive] = useState<InkStroke | null>(null);

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.pointerType === 'pen') penSeen = true;
    if (disabled || e.button !== 0 || (penSeen && e.pointerType === 'touch')) return;
    // A palm that touched down first gives way to the pen
    if (rawRef.current && e.pointerType !== 'pen') return;
    e.preventDefault();
    svgRef.current?.setPointerCapture(e.pointerId);
    const line = locate(svgRef.current!, width, height, [e]);
    rawRef.current = { pointerId: e.pointerId, line };
    setLive(line);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const raw = rawRef.current;
    if (raw?.pointerId !== e.pointerId) return;
    // Browsers report once per frame; the points in between make the curve
    const events = e.nativeEvent.getCoalescedEvents?.() ?? [];
    raw.line.push(...locate(svgRef.current!, width, height, events.length > 0 ? events : [e]));
    setLive([...raw.line]);
  };

  const end = (e: React.PointerEvent, keep: boolean) => {
    const raw = rawRef.current;
    if (raw?.pointerId !== e.pointerId) return;
    rawRef.current = null;
    setLive(null);
    if (keep) onStroke(finishStroke(raw.line, width, height));
  };

  return (
    <svg
      ref={svgRef}
      className={`ink-pad ${disabled ? 'is-disabled' : ''} ${className}`}
      // The box keeps the proportions of the coordinates, or the ink would not be under the pen
      style={{
        aspectRatio: `${width} / ${height}`,
        maxWidth: `max(240px, calc((100vh - 320px) * ${width / height}))`,
      }}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`${label}，已写 ${strokes.length} 笔`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={(e) => end(e, true)}
      onPointerCancel={(e) => end(e, false)}
      onContextMenu={(e) => e.preventDefault()}
    >
      {children}
      {strokes.map((s, i) => (
        <path key={i} className="ink-line" d={toSvgPath(s)} />
      ))}
      {live && <path className="ink-line" d={toSvgPath(live.length > 1 ? live : [live[0], live[0]])} />}
    </svg>
  );
};

function locate(
  svg: SVGSVGElement,
  width: number,
  height: number,
  events: ReadonlyArray<{ clientX: number; clientY: number }>,
): InkPoint[] {
  const rect = svg.getBoundingClientRect();
  return events.map((e) => [
    ((e.clientX - rect.left) / rect.width) * width,
    ((e.clientY - rect.top) / rect.height) * height,
  ]);
}
