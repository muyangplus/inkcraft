import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { ReleaseNotesEntry, UpdateSettings, UpdateStatus } from '../api/types';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

const LAST_VERSION_KEY = 'inkcraft.update.lastVersion';
const DISMISSED_KEY = 'inkcraft.update.dismissed';

interface UpdateStoreState {
  status: UpdateStatus | null;
  /** The server is restarting to install the update this page asked for. */
  installing: boolean;
  dismissedVersion: string | null;
  /** Notes of versions already installed, shown by the update window instead of the offer. */
  installedNotes: { from: string | null; releases: ReleaseNotesEntry[] } | null;

  applyStatus: (status: UpdateStatus) => void;
  sync: () => Promise<void>;
  saveSettings: (changes: Partial<UpdateSettings>) => Promise<boolean>;
  check: () => Promise<void>;
  download: () => Promise<void>;
  install: () => Promise<void>;
  dismiss: (version: string) => void;
  openOffer: () => void;
  openInstalledNotes: () => Promise<void>;
  /** After an update, show once what changed since the version this browser saw last. */
  announceInstalled: () => Promise<void>;
}

const toast = (message: string, tone: 'info' | 'success' | 'warn' | 'error') =>
  useViewportStore.getState().pushToast(message, tone);

// Reading or writing throws where the browser blocks site data
function readStored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}
function store(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Then it only lasts until the page is reloaded.
  }
}
const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

export const useUpdateStore = create<UpdateStoreState>((set, get) => ({
  status: null,
  installing: false,
  dismissedVersion: readStored(DISMISSED_KEY),
  installedNotes: null,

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
      if (!status.latest_version) {
        toast('没有可用的新版本', 'success');
        return;
      }
      // The check may take a while; a window opened since then may hold unsaved input
      const { activeModal } = useViewportStore.getState();
      if (activeModal === null || activeModal === 'about') get().openOffer();
      else toast(`发现新版本 ${status.latest_version}，可在设置里查看`, 'info');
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
    store(DISMISSED_KEY, version);
    set({ dismissedVersion: version });
  },

  openOffer: () => {
    set({ installedNotes: null });
    useViewportStore.getState().openModal('update');
  },

  openInstalledNotes: async () => {
    try {
      const { releases } = await restClient.getChangelog();
      set({ installedNotes: { from: null, releases: releases.slice(0, 1) } });
      useViewportStore.getState().openModal('update');
    } catch (err) {
      toast(messageOf(err), 'error');
    }
  },

  announceInstalled: async () => {
    const { status } = get();
    if (!status) return;
    const from = readStored(LAST_VERSION_KEY);
    const current = status.current_version;
    store(LAST_VERSION_KEY, current);
    if (!from || from === current) return;
    try {
      const { releases } = await restClient.getChangelog(from);
      if (releases.length === 0) return; // an older version was installed
      const canShow =
        status.settings.show_notes &&
        useViewportStore.getState().activeModal === null &&
        useMachineStore.getState().activeJobId === null;
      if (!canShow) {
        toast(`已更新到 ${current}`, 'success');
        return;
      }
      set({ installedNotes: { from, releases } });
      useViewportStore.getState().openModal('update');
    } catch {
      // Only a courtesy; the notes stay available in the settings.
    }
  },
}));
