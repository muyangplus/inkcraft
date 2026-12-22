import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { UpdateSettings, UpdateStatus } from '../api/types';
import { useViewportStore } from './useViewportStore';

const DISMISSED_KEY = 'inkcraft.update.dismissed';

interface UpdateStoreState {
  status: UpdateStatus | null;
  /** The server is restarting to install the update this page asked for. */
  installing: boolean;
  dismissedVersion: string | null;

  applyStatus: (status: UpdateStatus) => void;
  sync: () => Promise<void>;
  saveSettings: (changes: Partial<UpdateSettings>) => Promise<boolean>;
  check: () => Promise<void>;
  download: () => Promise<void>;
  install: () => Promise<void>;
  dismiss: (version: string) => void;
}

const toast = (message: string, tone: 'info' | 'success' | 'warn' | 'error') =>
  useViewportStore.getState().pushToast(message, tone);
const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

export const useUpdateStore = create<UpdateStoreState>((set, get) => ({
  status: null,
  installing: false,
  dismissedVersion: localStorage.getItem(DISMISSED_KEY),

  applyStatus: (status) => set({ status }),

  sync: async () => {
    try {
      const status = await restClient.getUpdates();
      const { status: before, installing } = get();
      const replaced = before !== null && before.current_version !== status.current_version;
      if (installing && replaced) {
        window.location.reload(); // this page still runs the old version's code
        return;
      }
      if (replaced) toast('程序已更新，请刷新页面', 'warn');
      if (installing) toast(`更新没有完成：${status.last_result?.message || '仍在使用原版本'}`, 'error');
      set({ status, installing: false });
    } catch {
      // The next event or reconnect brings it back.
    }
  },

  saveSettings: async (changes) => {
    const { status } = get();
    if (!status) return false;
    try {
      set({ status: await restClient.putUpdateSettings({ ...status.settings, ...changes }) });
      return true;
    } catch (err) {
      toast(`设置未保存：${messageOf(err)}`, 'error');
      return false;
    }
  },

  check: async () => {
    try {
      const status = await restClient.checkUpdates();
      set({ status });
      if (!status.latest_version) toast('没有可用的新版本', 'success');
    } catch (err) {
      toast(messageOf(err), 'error');
    }
  },

  download: async () => {
    try {
      set({ status: await restClient.downloadUpdate() });
    } catch (err) {
      toast(messageOf(err), 'error');
    }
  },

  install: async () => {
    set({ installing: true });
    try {
      await restClient.installUpdate();
    } catch (err) {
      set({ installing: false });
      toast(messageOf(err), 'error');
    }
  },

  dismiss: (version) => {
    localStorage.setItem(DISMISSED_KEY, version);
    set({ dismissedVersion: version });
  },
}));
