// Decides when the operator is called for. Free of browser globals so that it can be tested in Node.

export type ReminderKind = 'paper' | 'flip' | 'pen' | 'done' | 'fault';

export interface ReminderEvent {
  /** Unique per occurrence; the backend repeats it for as long as the cause stands. */
  id: string;
  kind: ReminderKind;
  message: string;
  age_s: number;
}

export interface ReminderPrefs {
  sound: boolean;
  desktop: boolean;
}

export const DEFAULT_PREFS: ReminderPrefs = { sound: true, desktop: false };

export const REMINDER_TITLE: Record<ReminderKind, string> = {
  paper: '请换纸',
  flip: '请翻面',
  pen: '请换笔',
  done: '书写完成',
  fault: '写字机需要处理',
};

/** A finished job is news only for a while; a browser opened hours later need not announce it. */
const DONE_STALE_S = 600;
const REMEMBERED_IDS = 20;

export function parsePrefs(raw: string | null): ReminderPrefs {
  try {
    const saved = JSON.parse(raw ?? 'null') as Partial<ReminderPrefs> | null;
    return {
      sound: typeof saved?.sound === 'boolean' ? saved.sound : DEFAULT_PREFS.sound,
      desktop: typeof saved?.desktop === 'boolean' ? saved.desktop : DEFAULT_PREFS.desktop,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

export type DesktopStatus = 'insecure' | 'unsupported' | NotificationPermission;

export function desktopStatus(env: {
  secure: boolean;
  permission: NotificationPermission | undefined;
}): DesktopStatus {
  // Browsers hide or refuse notifications on plain-HTTP pages, whatever the user picks.
  if (!env.secure) return 'insecure';
  return env.permission ?? 'unsupported';
}

export const DESKTOP_PROBLEM: Partial<Record<DesktopStatus, string>> = {
  insecure: '浏览器只允许本机地址或 HTTPS 页面发送通知。请在运行墨迹工坊的电脑上用 127.0.0.1 打开。',
  unsupported: '这个浏览器不支持桌面通知。',
  denied: '浏览器已禁止本页发送通知。请点地址栏左侧的图标，把「通知」改为允许，再打开此开关。',
};

export interface SeenStorage {
  read: () => string | null;
  write: (value: string) => void;
  /** Runs `fn` while no other tab does. */
  exclusive: <T>(fn: () => T) => Promise<T>;
}

/** Returns a function that is true only once per id, across reloads and tabs. */
export function createClaimer(storage: SeenStorage): (id: string) => Promise<boolean> {
  // Also kept in memory: storage may be blocked in private mode.
  const own = new Set<string>();
  return (id) =>
    storage.exclusive(() => {
      if (own.has(id)) return false;
      own.add(id);
      let seen: string[] = [];
      try {
        const parsed: unknown = JSON.parse(storage.read() ?? '[]');
        if (Array.isArray(parsed)) seen = parsed.filter((v): v is string => typeof v === 'string');
      } catch {
        // Unreadable: start over.
      }
      if (seen.includes(id)) return false;
      try {
        storage.write(JSON.stringify([...seen, id].slice(-REMEMBERED_IDS)));
      } catch {
        // Not persisted; this tab still remembers.
      }
      return true;
    });
}

export interface ReminderOutputs {
  prefs: () => ReminderPrefs;
  claim: (id: string) => Promise<boolean>;
  /** Resolves to false when the browser refuses to make a sound. */
  play: (kind: ReminderKind) => Promise<boolean>;
  notify: (event: ReminderEvent) => void;
  closeNotification: () => void;
  onSoundBlocked: () => void;
}

/** Feed it the current event (or null) whenever that changes or the connection comes back. */
export function createReminder(out: ReminderOutputs): (event: ReminderEvent | null) => Promise<void> {
  let currentId: string | null = null;
  return async (event) => {
    if (currentId !== (event?.id ?? null)) out.closeNotification();
    currentId = event?.id ?? null;
    if (!event || (event.kind === 'done' && event.age_s > DONE_STALE_S)) return;
    // Claimed even with everything switched off, so switching on later does not replay it.
    if (!(await out.claim(event.id)) || currentId !== event.id) return;
    const prefs = out.prefs();
    if (prefs.desktop) out.notify(event);
    if (prefs.sound && !(await out.play(event.kind))) out.onSoundBlocked();
  };
}
