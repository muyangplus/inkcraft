import { create } from 'zustand';
import { ApiError, restClient } from '../api/restClient';
import type { BackupChoice, BackupPreview } from '../api/types';
import {
  applyPreferences,
  backupFileName,
  comparePreferences,
  hasStorageRoom,
  readBackupFile,
  readPreferences,
  saveAsFile,
} from '../utils/settingsBackup';
import { readCustomPresets } from './slices/layoutConfigSlice';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

interface BackupStoreState {
  busy: 'export' | 'read' | 'import' | null;
  fileName: string;
  content: string;
  preview: BackupPreview | null;
  /** Only what the user picked; a conflict without an entry is still undecided. */
  choices: Record<string, BackupChoice>;
  useActiveProfile: boolean;
  withPreferences: boolean;
  /** Whether to take over the switch for cleaning up old layouts. */
  withAutoClean: boolean;
  error: string | null;

  exportFile: () => Promise<void>;
  /** Checks the file and opens the preview. Nothing is stored yet. */
  openFile: (file: File) => Promise<void>;
  /** Compares again, e.g. after the machine stopped or started. */
  refresh: () => Promise<void>;
  choose: (keys: string[], choice: BackupChoice) => void;
  setUseActiveProfile: (use: boolean) => void;
  setWithPreferences: (use: boolean) => void;
  setWithAutoClean: (use: boolean) => void;
  commit: () => Promise<void>;
  close: () => void;
}

const toast = (message: string, tone: 'success' | 'warn' | 'error') =>
  useViewportStore.getState().pushToast(message, tone);
const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

const storedTemplates = () => readCustomPresets().map((t) => ({ ...t }));

const CLOSED = {
  fileName: '',
  content: '',
  preview: null,
  choices: {},
  useActiveProfile: true,
  withPreferences: true,
  withAutoClean: true,
  error: null,
};

export const useBackupStore = create<BackupStoreState>((set, get) => ({
  busy: null,
  ...CLOSED,

  exportFile: async () => {
    set({ busy: 'export' });
    try {
      const { backup } = await restClient.exportBackup({
        custom_presets: storedTemplates(),
        preferences: readPreferences(),
      });
      const name = backupFileName();
      saveAsFile(name, JSON.stringify(backup, null, 2));
      toast(`已导出设置备份：${name}`, 'success');
    } catch (err) {
      toast(`导出失败：${messageOf(err)}`, 'error');
    } finally {
      set({ busy: null });
    }
  },

  openFile: async (file) => {
    set({ busy: 'read' });
    try {
      const content = await readBackupFile(file);
      const preview = await restClient.previewBackup({ content, custom_presets: storedTemplates() });
      set({ ...CLOSED, fileName: file.name, content, preview });
      useViewportStore.getState().openModal('backup-import');
    } catch (err) {
      toast(messageOf(err), 'error');
    } finally {
      set({ busy: null });
    }
  },

  refresh: async () => {
    const { content, preview, busy } = get();
    if (!preview || busy) return;
    try {
      const next = await restClient.previewBackup({ content, custom_presets: storedTemplates() });
      if (get().content === content) set({ preview: next });
    } catch {
      // The import itself is checked again by the server.
    }
  },

  choose: (keys, choice) =>
    set((s) => ({ choices: { ...s.choices, ...Object.fromEntries(keys.map((k) => [k, choice])) } })),
  setUseActiveProfile: (useActiveProfile) => set({ useActiveProfile }),
  setWithPreferences: (withPreferences) => set({ withPreferences }),
  setWithAutoClean: (withAutoClean) => set({ withAutoClean }),

  commit: async () => {
    const { content, preview, choices, useActiveProfile, withPreferences, withAutoClean, busy } = get();
    if (!preview || busy) return;
    const hasTemplates = preview.items.some((i) => i.kind === 'template' && i.status !== 'same');
    // The server stores its part first, so make sure beforehand that the browser can store its own
    if (hasTemplates && !hasStorageRoom(content.length)) {
      set({ error: '浏览器的存储空间不足或已被禁用，配置模板存不下。没有导入任何内容' });
      return;
    }
    set({ busy: 'import', error: null });
    try {
      const result = await restClient.importBackup({
        content,
        custom_presets: storedTemplates(),
        choices,
        use_active_profile: useActiveProfile && preview.active_profile !== null,
        use_auto_clean_layouts: withAutoClean && preview.auto_clean_layouts !== null,
      });
      const stored =
        !hasTemplates || useDocumentLayoutStore.getState().importCustomPresets(result.custom_presets);
      if (withPreferences) applyPreferences(comparePreferences(preview.preferences).changes);
      await Promise.all([
        useMachineStore.getState().fetchProfiles(),
        useDocumentLayoutStore.getState().fetchPresets(),
      ]);
      get().close();
      if (stored) {
        toast(
          `已导入：新增 ${result.created} 项，覆盖 ${result.overwritten} 项，跳过 ${result.skipped} 项`,
          'success',
        );
      } else {
        toast('机台档案已导入，但浏览器没能保存配置模板，请清理存储空间后再导入一次', 'error');
      }
    } catch (err) {
      set({
        error:
          err instanceof ApiError
            ? err.message
            : '没有收到后端的答复，可能已经导入，也可能没有。请重新选择备份文件核对',
      });
    } finally {
      set({ busy: null });
    }
  },

  close: () => {
    set(CLOSED);
    const vp = useViewportStore.getState();
    if (vp.activeModal === 'backup-import') vp.openModal(null);
  },
}));
