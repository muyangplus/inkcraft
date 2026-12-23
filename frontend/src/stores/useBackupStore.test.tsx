import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, restClient } from '../api/restClient';
import { DEFAULT_LAYOUT_CONFIG, type BackupItem, type BackupPreview } from '../api/types';
import { BackupImportModal } from '../components/layout/BackupImportModal';
import { button, click, render } from '../test/render';
import { applyPreferences, comparePreferences, readBackupFile } from '../utils/settingsBackup';
import { useBackupStore } from './useBackupStore';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

const TEMPLATES_KEY = 'handwrite_custom_presets_v1';

const template = (preset_id: string, name: string) => ({
  preset_id,
  name,
  description: '',
  created_at: '',
  config: { ...DEFAULT_LAYOUT_CONFIG, preset_id },
});

const item = (over: Partial<BackupItem>): BackupItem => ({
  key: 'profile:a',
  kind: 'profile',
  name: '舵机',
  status: 'conflict',
  existing_name: '舵机',
  changes: [{ field: 'feed_draw', before: 2400, after: 1800 }],
  notes: [],
  ...over,
});

const TEMPLATE_ITEM = item({
  key: 'template:t',
  kind: 'template',
  name: '周报',
  status: 'new',
  existing_name: null,
  changes: [],
});

const preview = (over: Partial<BackupPreview> = {}): BackupPreview => ({
  app_version: '2.1.0',
  created_at: '2026-12-22T08:00:00+00:00',
  items: [item({}), TEMPLATE_ITEM],
  preferences: { theme: 'dark' },
  ignored: [],
  active_profile: null,
  auto_clean_layouts: null,
  blocked: null,
  ...over,
});

const file = (text = '{}') => new File([text], '备份.json');
const stored = () => JSON.parse(localStorage.getItem(TEMPLATES_KEY) ?? '[]').map((t: { name: string }) => t.name);
const toasts = () => useViewportStore.getState().toasts.map((t) => t.message).join('\n');

beforeEach(() => {
  useBackupStore.getState().close();
  useViewportStore.setState({ toasts: [], activeModal: 'about' });
  useViewportStore.getState().setThemePreference('system');
  useMachineStore.setState({ machineState: 'DISCONNECTED' });
  vi.spyOn(restClient, 'listProfiles').mockResolvedValue({ active_profile_id: '', profiles: [] });
  vi.spyOn(restClient, 'listLayoutPresets').mockResolvedValue({ presets: [] });
});

async function open(over: Partial<BackupPreview> = {}): Promise<HTMLElement> {
  vi.spyOn(restClient, 'previewBackup').mockResolvedValue(preview(over));
  await act(() => useBackupStore.getState().openFile(file()));
  return render(<BackupImportModal />);
}

describe('export', () => {
  it('sends the templates and preferences that only this browser has', async () => {
    localStorage.setItem(TEMPLATES_KEY, JSON.stringify([template('t', '周报')]));
    localStorage.setItem('inkcraft.dismissedRecoverableJob', 'job_1');
    const send = vi.spyOn(restClient, 'exportBackup').mockResolvedValue({ backup: {} as never });
    URL.createObjectURL = vi.fn(() => 'blob:x');
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await useBackupStore.getState().exportFile();
    const body = send.mock.calls[0][0];
    expect(body.custom_presets?.map((t) => t.name)).toEqual(['周报']);
    expect(body.preferences).toEqual({
      theme: 'system',
      palette: { paletteId: 'clear-blue', basePreset: 'clear-blue', customSeed: null },
    });
    expect(toasts()).toContain('已导出设置备份');
  });
});

describe('import', () => {
  it('writes nothing before the user has decided every conflict and confirmed', async () => {
    const send = vi.spyOn(restClient, 'importBackup').mockResolvedValue({
      created: 1,
      overwritten: 1,
      skipped: 0,
      custom_presets: [template('t', '周报')],
    });
    const box = await open();
    expect(box.textContent).toContain('还有 1 项冲突需要选择');
    expect(button(box, '导入（新增 1，覆盖 0）').disabled).toBe(true);

    await click(button(box, '覆盖'));
    await click(button(box, '导入（新增 1，覆盖 1）'));
    expect(send).not.toHaveBeenCalled();
    expect(stored()).toEqual([]);
    expect(useViewportStore.getState().themePreference).toBe('system');

    await click(button(box, '会覆盖 1 项，再点一次确认'));
    expect(send.mock.calls[0][0].choices).toEqual({ 'profile:a': 'overwrite' });
    expect(stored()).toEqual(['周报']);
    expect(useDocumentLayoutStore.getState().customPresets.map((t) => t.name)).toEqual(['周报']);
    expect(useViewportStore.getState().themePreference).toBe('dark');
    expect(useViewportStore.getState().activeModal).toBeNull();
  });

  it('names the change of the cleanup switch and leaves it out when unticked', async () => {
    const send = vi.spyOn(restClient, 'importBackup').mockRejectedValue(new ApiError(409, 'X', '写字机正在动作'));
    const box = await open({ auto_clean_layouts: false, items: [], preferences: {} });
    expect(box.textContent).toContain('自动清理旧排版改为「关闭」（现在是「开启」）');
    await click(button(box, '导入（新增 0，覆盖 0）'));
    expect(send.mock.calls[0][0].use_auto_clean_layouts).toBe(true);

    await click(box.querySelector<HTMLInputElement>('.backup-check input')!);
    expect(button(box, '导入（新增 0，覆盖 0）').disabled).toBe(true);
  });

  it('does not touch the cleanup switch when the file says nothing about it', async () => {
    const send = vi.spyOn(restClient, 'importBackup').mockRejectedValue(new ApiError(409, 'X', '写字机正在动作'));
    const box = await open({ items: [TEMPLATE_ITEM] });
    expect(box.textContent).not.toContain('自动清理旧排版');
    await click(button(box, '导入（新增 1，覆盖 0）'));
    expect(send.mock.calls[0][0].use_auto_clean_layouts).toBe(false);
  });

  it('keeps the templates and preferences when the server refuses', async () => {
    localStorage.setItem(TEMPLATES_KEY, JSON.stringify([template('mine', '原有')]));
    vi.spyOn(restClient, 'importBackup').mockRejectedValue(new ApiError(409, 'X', '写字机正在动作'));
    const box = await open();
    await click(button(box, '保留两份'));
    await click(button(box, '导入（新增 2，覆盖 0）'));
    expect(box.querySelector('[role=alert]')?.textContent).toBe('写字机正在动作');
    expect(stored()).toEqual(['原有']);
    expect(useViewportStore.getState().themePreference).toBe('system');
  });

  it('does not start when the browser could not store the templates', async () => {
    const send = vi.spyOn(restClient, 'importBackup');
    const box = await open();
    await click(button(box, '不导入'));
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    await click(button(box, '导入（新增 1，覆盖 0）'));
    expect(send).not.toHaveBeenCalled();
    expect(box.textContent).toContain('没有导入任何内容');
  });

  it('is blocked while the machine works, and checks again when its state changes', async () => {
    const box = await open({ blocked: '写字机有正在进行或暂停的作业', items: [TEMPLATE_ITEM] });
    expect(button(box, '导入（新增 1，覆盖 0）').disabled).toBe(true);
    vi.mocked(restClient.previewBackup).mockResolvedValue(preview({ items: [TEMPLATE_ITEM] }));
    await act(async () => useMachineStore.setState({ machineState: 'IDLE' }));
    expect(button(box, '导入（新增 1，覆盖 0）').disabled).toBe(false);
  });

  it('shows the reason when a file is refused', async () => {
    vi.spyOn(restClient, 'previewBackup').mockRejectedValue(new ApiError(422, 'BACKUP_TOO_NEW', '请先更新墨迹工坊'));
    await useBackupStore.getState().openFile(file());
    expect(toasts()).toContain('请先更新墨迹工坊');
    expect(useViewportStore.getState().activeModal).toBe('about');
  });
});

describe('files and preferences', () => {
  it('refuses files that are too large or not text', async () => {
    await expect(readBackupFile(new File([new Uint8Array(4 * 1024 * 1024 + 1)], 'a'))).rejects.toThrow('过大');
    await expect(readBackupFile(new File([new Uint8Array([0xff, 0xfe, 0xd0])], 'a'))).rejects.toThrow('不是文本');
  });

  it('separates changed, equal and unusable preferences', () => {
    expect(comparePreferences({ theme: 'system' })).toEqual({ changes: [], unusable: [] });
    expect(comparePreferences({ theme: 'dark' }).changes[0]).toMatchObject({ before: '跟随系统', after: '深色' });
    expect(comparePreferences({ theme: 'toString', future: 1 })).toEqual({ changes: [], unusable: ['外观', 'future'] });
  });

  it('takes a palette over with its custom colours, and only a complete one', () => {
    const custom = {
      paletteId: 'custom',
      basePreset: 'plum',
      customSeed: { accent: '#112233', surface: '#FFFFFF', stage: '#EEEEEE' },
    };
    const { changes } = comparePreferences({ palette: custom });
    expect(changes[0]).toMatchObject({ before: '晴蓝', after: '自定义 #112233 / #FFFFFF / #EEEEEE' });
    applyPreferences(changes);
    expect(useViewportStore.getState()).toMatchObject(custom);
    expect(JSON.parse(localStorage.getItem('inkcraft_palette_v1')!)).toEqual(custom);
    expect(comparePreferences({ palette: custom }).changes).toEqual([]);
    useViewportStore.getState().setPalette('clear-blue');

    for (const palette of [
      { ...custom, customSeed: null },
      { ...custom, customSeed: { accent: 'red' } },
      { paletteId: 'neon', basePreset: 'neon', customSeed: null },
    ]) {
      expect(comparePreferences({ palette }).unusable).toEqual(['配色']);
    }
  });
});
