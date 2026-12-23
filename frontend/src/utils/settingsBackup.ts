import { isPaletteChoice, useViewportStore, type ThemePreference } from '../stores/useViewportStore';
import { PALETTE_PRESETS } from '../theme/palette';

/** Keep in step with MAX_BACKUP_BYTES in backend/inkcraft/core/backup.py. */
const MAX_BACKUP_BYTES = 4 * 1024 * 1024;

/** An interface preference that is worth taking to another computer. */
interface Preference {
  key: string;
  label: string;
  /** `undefined` leaves it out of the backup. */
  read: () => unknown;
  /** How to show a value from a file, or null when it is not valid. */
  describe: (value: unknown) => string | null;
  apply: (value: unknown) => void;
}

const THEME_LABEL: Record<ThemePreference, string> = { system: '跟随系统', light: '浅色', dark: '深色' };

const isTheme = (value: unknown): value is ThemePreference =>
  typeof value === 'string' && Object.hasOwn(THEME_LABEL, value);

/**
 * Panel widths and visibility depend on the screen, and "seen" marks (updates, unfinished jobs)
 * on this computer, and reminders on what this browser allows, so none of them is listed here.
 */
const PREFERENCES: Preference[] = [
  {
    key: 'theme',
    label: '外观',
    read: () => useViewportStore.getState().themePreference,
    describe: (value) => (isTheme(value) ? THEME_LABEL[value] : null),
    apply: (value) => {
      if (isTheme(value)) useViewportStore.getState().setThemePreference(value);
    },
  },
  {
    key: 'palette',
    label: '配色',
    read: () => {
      const { paletteId, basePreset, customSeed } = useViewportStore.getState();
      return {
        paletteId,
        basePreset,
        customSeed: customSeed && {
          accent: customSeed.accent,
          surface: customSeed.surface,
          stage: customSeed.stage,
        },
      };
    },
    describe: (value) => {
      if (!isPaletteChoice(value)) return null;
      if (value.paletteId !== 'custom') {
        return PALETTE_PRESETS.find((p) => p.id === value.basePreset)?.label ?? null;
      }
      const { accent, surface, stage } = value.customSeed!;
      return `自定义 ${accent} / ${surface} / ${stage}`;
    },
    apply: (value) => {
      if (isPaletteChoice(value)) useViewportStore.getState().importPalette(value);
    },
  },
];

export function readPreferences(): Record<string, unknown> {
  return Object.fromEntries(
    PREFERENCES.map((p) => [p.key, p.read()]).filter(([, value]) => value !== undefined),
  );
}

export interface PreferenceChange {
  key: string;
  label: string;
  value: unknown;
  before: string | null;
  after: string;
}

/** Splits the preferences of a file into those that differ from now and those that cannot be used. */
export function comparePreferences(incoming: Record<string, unknown>): {
  changes: PreferenceChange[];
  unusable: string[];
} {
  const changes: PreferenceChange[] = [];
  const unusable: string[] = [];
  for (const [key, value] of Object.entries(incoming)) {
    const preference = PREFERENCES.find((p) => p.key === key);
    const after = preference?.describe(value) ?? null;
    if (!preference || after === null) {
      unusable.push(preference?.label ?? key);
      continue;
    }
    const now = preference.read();
    if (JSON.stringify(now) === JSON.stringify(value)) continue;
    changes.push({ key, label: preference.label, value, before: preference.describe(now), after });
  }
  return { changes, unusable };
}

export function applyPreferences(changes: PreferenceChange[]): void {
  for (const change of changes) {
    PREFERENCES.find((p) => p.key === change.key)?.apply(change.value);
  }
}

/** The text of a chosen file. The server checks what is in it. */
export async function readBackupFile(file: File): Promise<string> {
  if (file.size > MAX_BACKUP_BYTES) {
    throw new Error(`文件过大（${(file.size / 1024 / 1024).toFixed(1)} MB），请确认选对了备份文件`);
  }
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error('无法读取这个文件：它不是文本文件，或已损坏');
  }
}

/** Whether the browser can still store `size` more characters, found out by trying. */
export function hasStorageRoom(size: number): boolean {
  const key = 'inkcraft.backup.probe';
  try {
    window.localStorage.setItem(key, 'x'.repeat(size));
    return true;
  } catch {
    return false;
  } finally {
    try {
      window.localStorage.removeItem(key);
    } catch {
      // storage is switched off
    }
  }
}

export function saveAsFile(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function backupFileName(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
  return `inkcraft-settings-${date}-${pad(now.getHours())}${pad(now.getMinutes())}.json`;
}
