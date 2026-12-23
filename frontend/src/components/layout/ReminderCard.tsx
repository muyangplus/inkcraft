import React, { useEffect } from 'react';
import { BellRing, Volume2 } from 'lucide-react';
import { useReminderStore } from '../../stores/useReminderStore';
import { DESKTOP_PROBLEM } from '../../utils/reminders';

export const ReminderCard: React.FC = () => {
  const sound = useReminderStore((s) => s.prefs.sound);
  const desktopPref = useReminderStore((s) => s.prefs.desktop);
  const status = useReminderStore((s) => s.desktopStatus);
  const refresh = useReminderStore((s) => s.refreshDesktopStatus);
  const setSound = useReminderStore((s) => s.setSound);
  const setDesktop = useReminderStore((s) => s.setDesktop);
  const test = useReminderStore((s) => s.test);

  // The permission can be changed in the browser's own settings at any time
  useEffect(() => {
    refresh();
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [refresh]);

  const desktop = desktopPref && status === 'granted';
  const problem = DESKTOP_PROBLEM[status];

  return (
    <div className="about-switch-card reminder-card">
      <div className="reminder-head">
        <BellRing size={16} style={{ color: 'var(--text-muted)', marginTop: 2, flexShrink: 0 }} />
        <div style={{ flex: 1 }}>
          <div className="reminder-title">书写提醒</div>
          <div className="reminder-note">
            需要换纸或换笔、全部写完、写字机报警或出错时提醒你，每件事只提醒一次。工作台页面要保持打开，可以放在后台。
          </div>
        </div>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!sound && !desktop}
          onClick={() => void test()}
        >
          <Volume2 size={13} /> 试一下
        </button>
      </div>

      <div className="reminder-row">
        <span id="reminder-sound">声音</span>
        <label className="switch">
          <input
            type="checkbox"
            aria-labelledby="reminder-sound"
            checked={sound}
            onChange={(e) => setSound(e.target.checked)}
          />
          <span className="switch-slider" />
        </label>
      </div>

      <div className="reminder-row">
        <div>
          <span id="reminder-desktop">桌面通知</span>
          {problem && (
            <div className="reminder-note" role="status">
              {problem}页面内的提示不受影响。
            </div>
          )}
        </div>
        <label className="switch">
          <input
            type="checkbox"
            aria-labelledby="reminder-desktop"
            checked={desktop}
            disabled={status === 'insecure' || status === 'unsupported'}
            onChange={(e) => void setDesktop(e.target.checked)}
          />
          <span className="switch-slider" />
        </label>
      </div>
    </div>
  );
};
