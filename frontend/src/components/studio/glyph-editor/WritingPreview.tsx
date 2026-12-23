import React from 'react';
import { toPath, type Strokes } from './geometry';

interface WritingPreviewProps {
  char: string;
  strokes: Strokes;
  /** Size of the glyph box on paper */
  sizeMm: number;
}

/** Width of the line on paper; a 0.5 mm gel pen leaves about 0.35 mm */
const LINES = [0.35, 0.5];
const ZOOM = 5;

const Sample: React.FC<WritingPreviewProps & { penMm: number; zoom: number }> = ({
  char, strokes, sizeMm, penMm, zoom,
}) => {
  const pen = (penMm / sizeMm) * 1000;
  return (
    <svg
      style={{ width: `${sizeMm * zoom}mm`, height: `${sizeMm * zoom}mm` }}
      viewBox="0 0 1000 1000"
      role="img"
      aria-label={`${char}，线宽 ${penMm} 毫米`}
    >
      <path d={strokes.map(toPath).join('')} strokeWidth={pen} />
    </svg>
  );
};

/** The glyph as the pen draws it: at the size of the text and with the width of a real line. */
export const WritingPreview: React.FC<WritingPreviewProps> = (props) => (
  <div className="glyph-editor-preview">
    <div className="autofill-label">书写效果（字号 {props.sizeMm.toFixed(1)} 毫米，左为放大，右为实际大小）</div>
    {LINES.map((penMm) => (
      <div key={penMm} className="glyph-editor-sample">
        <Sample {...props} penMm={penMm} zoom={ZOOM} />
        <Sample {...props} penMm={penMm} zoom={1} />
        <span>线宽 {penMm} 毫米</span>
      </div>
    ))}
  </div>
);
