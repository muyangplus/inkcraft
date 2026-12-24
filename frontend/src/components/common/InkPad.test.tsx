import { act } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, unmountAll } from '../../test/render';
import type { InkStroke } from '../../utils/inkStroke';
import { InkPad } from './InkPad';

beforeEach(() => {
  SVGSVGElement.prototype.setPointerCapture = () => undefined;
  SVGSVGElement.prototype.getBoundingClientRect = () => new DOMRect(0, 0, 100, 100);
});
afterEach(unmountAll);

const send = (pad: Element, type: string, x: number, y: number, pointerType: string, pointerId: number) =>
  act(async () => {
    const e = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 });
    Object.assign(e, { pointerType, pointerId });
    pad.dispatchEvent(e);
  });

it('reports finished strokes, gives the pen priority over the palm and drops cancelled ones', async () => {
  const onStroke = vi.fn<(s: InkStroke) => void>();
  const box = await render(<InkPad width={1000} height={1000} label="板" strokes={[]} onStroke={onStroke} />);
  const pad = box.querySelector('svg')!;

  // Fingers write as long as no pen was used
  await send(pad, 'pointerdown', 10, 10, 'touch', 1);
  await send(pad, 'pointermove', 50, 10, 'touch', 1);
  await send(pad, 'pointerup', 50, 10, 'touch', 1);
  expect(onStroke.mock.calls).toEqual([[[[100, 100], [500, 100]]]]);

  // The palm touches first, then the pen writes
  await send(pad, 'pointerdown', 90, 90, 'touch', 2);
  await send(pad, 'pointerdown', 20, 20, 'pen', 3);
  await send(pad, 'pointermove', 20, 60, 'pen', 3);
  await send(pad, 'pointerup', 90, 90, 'touch', 2);
  await send(pad, 'pointerup', 20, 60, 'pen', 3);
  expect(onStroke).toHaveBeenCalledTimes(2);
  expect(onStroke.mock.calls[1]).toEqual([[[200, 200], [200, 600]]]);

  await send(pad, 'pointerdown', 40, 40, 'touch', 4);
  await send(pad, 'pointerup', 40, 40, 'touch', 4);
  await send(pad, 'pointerdown', 20, 20, 'pen', 5);
  await send(pad, 'pointercancel', 20, 20, 'pen', 5);
  expect(onStroke).toHaveBeenCalledTimes(2);
});
