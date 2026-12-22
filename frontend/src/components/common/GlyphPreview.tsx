import React from 'react';

interface GlyphPreviewProps {
  char: string;
  /** Flat [x0, y0, x1, y1, …] per stroke, in 0..1000 glyph units */
  strokes: number[][];
  size?: number;
}

function toPath(stroke: number[]): string {
  let d = '';
  for (let i = 0; i + 1 < stroke.length; i += 2) d += `${i ? 'L' : 'M'}${stroke[i]} ${stroke[i + 1]}`;
  return d;
}

export const GlyphPreview: React.FC<GlyphPreviewProps> = ({ char, strokes, size = 40 }) => (
  <svg className="glyph-preview" width={size} height={size} viewBox="0 0 1000 1000" role="img" aria-label={char}>
    <path d={strokes.map(toPath).join('')} />
  </svg>
);
