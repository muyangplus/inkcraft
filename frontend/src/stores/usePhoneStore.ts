import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { PhoneActionData, PhonePairing, PhoneStatus } from '../api/types';
import { useViewportStore } from './useViewportStore';

interface PhoneStoreState {
  status: PhoneStatus | null;
  /** Links for the QR code, until a phone has used them or they expire. */
  pairing: PhonePairing | null;
  /** When `pairing` expires, on the clock of `Date.now()`. */
  expiresAt: number;
  busy: boolean;

  sync: () => Promise<void>;
  applyStatus: (status: PhoneStatus) => void;
  announce: (action: PhoneActionData) => void;
  open: () => Promise<void>;
  close: () => Promise<void>;
  newPairing: () => Promise<void>;
  removePhone: (deviceId: string) => Promise<void>;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

export const usePhoneStore = create<PhoneStoreState>((set, get) => {
  const run = async (failure: string, work: () => Promise<void>) => {
    if (get().busy) return;
    set({ busy: true });
    try {
      await work();
    } catch (err) {
      useViewportStore.getState().pushToast(`${failure}：${messageOf(err)}`, 'error');
    } finally {
      set({ busy: false });
    }
  };

  const loadPairing = async () => {
    const pairing = await restClient.createPhonePairing();
    set({ pairing, expiresAt: Date.now() + pairing.expires_in_s * 1000 });
  };

  return {
    status: null,
    pairing: null,
    expiresAt: 0,
    busy: false,

    sync: async () => {
      try {
        get().applyStatus(await restClient.getPhoneStatus());
      } catch {
        // Only this computer may ask; anywhere else the card stays hidden.
      }
    },

    applyStatus: (status) => set(status.open ? { status } : { status, pairing: null }),

    announce: ({ action, device }) => {
      const { pushToast } = useViewportStore.getState();
      if (action === 'paired') {
        set({ pairing: null }); // that link has been used up
        pushToast(`已配对手机：${device}`, 'success');
      } else {
        pushToast(action === 'estop' ? `急停来自手机：${device}` : `已从手机暂停：${device}`, 'warn');
      }
    },

    open: () =>
      run('没有开启', async () => {
        get().applyStatus(await restClient.openPhoneAccess());
        await loadPairing();
      }),

    close: () =>
      run('没有关闭', async () => get().applyStatus(await restClient.closePhoneAccess())),

    newPairing: () => run('没有生成二维码', loadPairing),

    removePhone: (deviceId) =>
      run('没有移除', async () => {
        await restClient.removePhone(deviceId);
        await get().sync();
      }),
  };
});
