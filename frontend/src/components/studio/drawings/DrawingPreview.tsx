import React from 'react';
import type { DrawingInfo } from '../../../api/types';
import { toSvgPath, unflatten } from '../../../utils/inkStroke';

const EDGE = 30;

export const DrawingPreview: React.FC<{ drawing: DrawingInfo; height: number }> = React.memo(
  ({ drawing, height }) => (
    <svg
      className="drawing-preview"
      height={height}
      viewBox={`${-EDGE} ${-EDGE} ${drawing.width + 2 * EDGE} ${drawing.height + 2 * EDGE}`}
      role="img"
      aria-label={drawing.name}
    >
      <path d={unflatten(drawing.strokes).map(toSvgPath).join('')} />
    </svg>
  ),
);
