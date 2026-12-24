import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { telemetrySocket } from '../api/telemetrySocket';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

beforeEach(() => {
  useViewportStore.setState({ toasts: [] });
  useMachineStore.setState({ machineState: 'RUNNING' });
});
afterEach(() => vi.restoreAllMocks());

it.each([
  [true, '没有收到急停的确认'],
  [false, '急停没有送达'],
])('an E-Stop nobody confirms is never shown as done (sent over the socket: %s)', async (sent, message) => {
  vi.spyOn(telemetrySocket, 'sendEstop').mockReturnValue(sent);
  vi.spyOn(restClient, 'estopMachine').mockRejectedValue(new Error('no answer'));
  await useMachineStore.getState().estop();
  expect(useMachineStore.getState().machineState).toBe('ERROR');
  expect(useViewportStore.getState().toasts[0].message).toContain(message);
});

it('a stop that failed on the server shows as an error', () => {
  useMachineStore.setState({ machineState: 'ESTOPPED' });
  useMachineStore.getState().handleAlarm({ code: 'STOP_FAILED', message: '急停没有完成', severity: 'critical' });
  expect(useMachineStore.getState().machineState).toBe('ERROR');
});
