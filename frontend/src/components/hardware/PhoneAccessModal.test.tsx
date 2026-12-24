import { act } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { restClient } from '../../api/restClient';
import type { PhoneStatus } from '../../api/types';
import { usePhoneStore } from '../../stores/usePhoneStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { button, click, render } from '../../test/render';
import { PhoneAccessModal } from './PhoneAccessModal';

const CLOSED: PhoneStatus = { open: false, port: null, wsl: false, devices: [] };
const OPEN: PhoneStatus = { ...CLOSED, open: true, port: 8766 };
const PHONE = { device_id: 'ph_1', name: 'iPhone', paired_at: '', idle_s: 0.4 };
const LINKS = {
  links: ['192.168.1.5', '10.0.0.2'].map((address) => ({ address, url: `http://${address}:8766/#code=x` })),
  expires_in_s: 180,
};

beforeEach(() => {
  vi.useFakeTimers();
  usePhoneStore.setState({ status: CLOSED, pairing: null, expiresAt: 0, busy: false });
  useViewportStore.setState({ activeModal: 'phone', toasts: [] });
  vi.spyOn(restClient, 'getPhoneStatus').mockImplementation(async () => usePhoneStore.getState().status!);
  vi.spyOn(restClient, 'openPhoneAccess').mockResolvedValue(OPEN);
  vi.spyOn(restClient, 'createPhonePairing').mockResolvedValue(LINKS);
});
afterEach(() => {
  vi.useRealTimers();
});

const qr = (box: HTMLElement) => box.querySelector('.qr-code path')?.getAttribute('d');

it('opens the access only when asked to, then shows a code', async () => {
  const box = await render(<PhoneAccessModal />);
  expect(restClient.openPhoneAccess).not.toHaveBeenCalled();
  expect(qr(box)).toBeUndefined();

  await click(button(box, '开启手机查看'));
  const first = qr(box);
  expect(first).toBeTruthy();

  const select = box.querySelector('select')!;
  await act(async () => {
    select.value = '10.0.0.2';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect(qr(box)).not.toBe(first);
});

it('replaces an expired code only on request', async () => {
  const box = await render(<PhoneAccessModal />);
  await click(button(box, '开启手机查看'));
  await act(async () => vi.advanceTimersByTime(181_000));
  expect(qr(box)).toBeUndefined();
  await click(button(box, '重新生成'));
  expect(qr(box)).toBeTruthy();
});

it('takes a used code away and lists the phone, which can be removed', async () => {
  const remove = vi.spyOn(restClient, 'removePhone').mockResolvedValue({ deleted: true });
  const box = await render(<PhoneAccessModal />);
  await click(button(box, '开启手机查看'));
  act(() => {
    usePhoneStore.getState().announce({ action: 'paired', device: 'iPhone' });
    usePhoneStore.getState().applyStatus({ ...OPEN, devices: [PHONE] });
  });
  expect(qr(box)).toBeUndefined();
  expect(box.querySelector('.phone-list')!.textContent).toContain('正在查看');

  await click(button(box, '移除'));
  expect(remove).not.toHaveBeenCalled();
  await click(button(box, '再点一次移除'));
  expect(remove).toHaveBeenCalledWith('ph_1');
});

it('says so when the computer is in no local network', async () => {
  vi.spyOn(restClient, 'createPhonePairing').mockResolvedValue({ links: [], expires_in_s: 180 });
  const box = await render(<PhoneAccessModal />);
  await click(button(box, '开启手机查看'));
  expect(box.querySelector('[role="alert"]')!.textContent).toContain('没有找到局域网地址');
});

it('tells who stopped the machine', () => {
  usePhoneStore.getState().announce({ action: 'estop', device: 'iPhone' });
  expect(useViewportStore.getState().toasts.map((t) => t.message)).toEqual(['急停来自手机：iPhone']);
});
