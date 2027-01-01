import { act } from 'react';
import { expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { render } from '../../test/render';
import { CalibrationModal } from './CalibrationModal';

it('drops the readings when other lines have been drawn', async () => {
  const axis = { steps: 80, default_mm: 150, max_mm: 190 };
  let drawn = { horizontal_mm: 150, vertical_mm: 200 };
  const state = () => ({ horizontal: axis, vertical: axis, previous_steps: null, drawn_lines: drawn });
  vi.spyOn(restClient, 'getCalibration').mockImplementation(async () => state() as never);
  vi.spyOn(restClient, 'previewSteps').mockResolvedValue({ corrections: [] } as never);
  useViewportStore.setState({ activeModal: 'calibration' });
  useMachineStore.setState({ machineState: 'IDLE', workZero: 'set' });
  const box = await render(<CalibrationModal />);
  const readings = () => Array.from(box.querySelectorAll<HTMLInputElement>('input')).map((i) => i.value);
  const last = Array.from(box.querySelectorAll<HTMLInputElement>('input')).at(-1)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(last, '198.5');
    last.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(readings()).toContain('198.5');
  drawn = { horizontal_mm: 100, vertical_mm: 100 };
  await act(async () => useMachineStore.setState({ workZero: 'unknown' as never }));
  expect(readings()).not.toContain('198.5');
});
