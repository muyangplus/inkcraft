import { create } from 'zustand';
import type { MachineAttention } from '../api/types';
import { playChime, unlockAudio } from '../utils/chime';
import { isJobLockedState } from '../utils/machineLabels';
import {
  DESKTOP_PROBLEM,
  REMINDER_TITLE,
  createClaimer,
  createReminder,
  desktopStatus,
  parsePrefs,
  type DesktopStatus,
  type ReminderPrefs,
} from '../utils/reminders';
import { useMachineStore } from './useMachineStore';
import { useViewportStore } from './useViewportStore';

const PREFS_KEY = 'inkcraft.reminders';
const SEEN_KEY = 'inkcraft.remindedEvents';

function readPrefs(): ReminderPrefs {
  try {
    return parsePrefs(window.localStorage.getItem(PREFS_KEY));
  } catch {
    return parsePrefs(null);
  }
}

function currentDesktopStatus(): DesktopStatus {
  return desktopStatus({
    secure: window.isSecureContext,
    permission: typeof Notification === 'undefined' ? undefined : Notification.permission,
  });
}

let shown: Notification | null = null;

function closeNotification(): void {
  shown?.close();
  shown = null;
}

/** Returns false where only service workers may notify, as in Chrome on Android. */
function showNotification(title: string, body: string, tag: string, sticky: boolean): boolean {
  try {
    const n = new Notification(title, { body, tag, requireInteraction: sticky });
    n.onclick = () => {
      window.focus();
      n.close();
    };
    closeNotification();
    shown = n;
    return true;
  } catch {
    return false;
  }
}

interface ReminderStoreState {
  prefs: ReminderPrefs;
  desktopStatus: DesktopStatus;
  /** Whether desktop notifications will really appear. */
  desktopOn: () => boolean;
  refreshDesktopStatus: () => void;
  setSound: (on: boolean) => void;
  /** Asks for permission when switching on, so call it only from the user's own click. */
  setDesktop: (on: boolean) => Promise<void>;
  test: () => Promise<void>;
  handleAttention: (attention: MachineAttention | null) => Promise<void>;
  /** After a reload nothing can sound until the page is clicked, so say so while a job runs. */
  warnIfSoundLocked: () => void;
  /** Installs the browser listeners; returns their removal. */
  start: () => () => void;
}

const toast = (message: string, tone: 'info' | 'success' | 'warn') =>
  useViewportStore.getState().pushToast(message, tone);

export const useReminderStore = create<ReminderStoreState>((set, get) => {
  const savePrefs = (prefs: ReminderPrefs) => {
    set({ prefs });
    try {
      window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {
      // Private mode: valid until the page closes.
    }
  };

  const remind = createReminder({
    prefs: () => ({ sound: get().prefs.sound, desktop: get().desktopOn() }),
    claim: createClaimer({
      read: () => window.localStorage.getItem(SEEN_KEY),
      write: (value) => window.localStorage.setItem(SEEN_KEY, value),
      exclusive: async (fn) =>
        // Absent on plain-HTTP pages; two tabs there may both remind.
        navigator.locks ? await navigator.locks.request(SEEN_KEY, async () => fn()) : fn(),
    }),
    play: playChime,
    notify: (ev) => {
      showNotification(REMINDER_TITLE[ev.kind], ev.message, ev.id, ev.kind !== 'done');
    },
    closeNotification,
    onSoundBlocked: () =>
      toast('浏览器拦住了提示音：点一下页面任意位置，之后的提醒就会出声', 'warn'),
  });

  return {
    prefs: readPrefs(),
    desktopStatus: currentDesktopStatus(),

    desktopOn: () => get().prefs.desktop && currentDesktopStatus() === 'granted',

    refreshDesktopStatus: () => set({ desktopStatus: currentDesktopStatus() }),

    setSound: (sound) => {
      savePrefs({ ...get().prefs, sound });
      if (sound) void playChime('pen');
    },

    setDesktop: async (on) => {
      if (!on) {
        savePrefs({ ...get().prefs, desktop: false });
        closeNotification();
        return;
      }
      let status = currentDesktopStatus();
      if (status === 'default' || status === 'denied') {
        await Notification.requestPermission().catch(() => undefined);
        status = currentDesktopStatus();
      }
      set({ desktopStatus: status });
      if (status !== 'granted') {
        toast(DESKTOP_PROBLEM[status] ?? '没有得到允许，桌面通知未开启。再次打开开关可重新询问。', 'warn');
        return;
      }
      if (!showNotification('桌面通知已开启', '换纸、写完或报警时会这样提醒你', 'inkcraft-test', false)) {
        set({ desktopStatus: 'unsupported' });
        toast(DESKTOP_PROBLEM.unsupported!, 'warn');
        return;
      }
      savePrefs({ ...get().prefs, desktop: true });
    },

    test: async () => {
      if (get().desktopOn()) {
        showNotification(REMINDER_TITLE.paper, '这是一条测试提醒', 'inkcraft-test', false);
      }
      if (get().prefs.sound && !(await playChime('paper'))) {
        toast('浏览器没有允许播放声音，请检查本站的声音权限', 'warn');
      }
    },

    handleAttention: remind,

    warnIfSoundLocked: () => {
      if (
        get().prefs.sound &&
        isJobLockedState(useMachineStore.getState().machineState) &&
        navigator.userActivation?.hasBeenActive === false
      ) {
        toast('页面刚刷新，浏览器要求先点一下页面，提示音才能响', 'warn');
      }
    },

    start: () => {
      const unlock = () => {
        if (get().prefs.sound) unlockAudio();
      };
      // Another tab changed the settings.
      const onStorage = (e: StorageEvent) => {
        if (e.key === PREFS_KEY) set({ prefs: readPrefs() });
      };
      window.addEventListener('pointerdown', unlock, true);
      window.addEventListener('keydown', unlock, true);
      window.addEventListener('storage', onStorage);
      return () => {
        window.removeEventListener('pointerdown', unlock, true);
        window.removeEventListener('keydown', unlock, true);
        window.removeEventListener('storage', onStorage);
      };
    },
  };
});
