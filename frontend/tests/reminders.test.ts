import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  createClaimer,
  createReminder,
  desktopStatus,
  parsePrefs,
  REMINDER_TITLE,
  type ReminderEvent,
  type ReminderPrefs,
} from '../src/utils/reminders.ts';

const PAPER: ReminderEvent = { id: 'a', kind: 'paper', message: '第 1 页已写完', age_s: 0 };

/** One browser: storage outlives the tabs opened on it. */
function browser(prefs: ReminderPrefs = { sound: true, desktop: true }, soundAllowed = true) {
  let stored: string | null = null;
  const log: string[] = [];
  const openTab = () =>
    createReminder({
      prefs: () => prefs,
      claim: createClaimer({
        read: () => stored,
        write: (v) => {
          stored = v;
        },
        exclusive: async (fn) => fn(),
      }),
      play: async (kind) => {
        log.push(`play ${kind}`);
        return soundAllowed;
      },
      notify: (ev) => log.push(`notify ${ev.id}`),
      closeNotification: () => log.push('close'),
      onSoundBlocked: () => log.push('blocked'),
    });
  const reminders = () => log.filter((l) => l !== 'close');
  return { openTab, log, reminders };
}

test('one event reminds once, however often it is reported', async () => {
  const b = browser();
  const tab = b.openTab();
  await tab(PAPER);
  await tab({ ...PAPER, age_s: 5 }); // reconnect
  assert.deepEqual(b.reminders(), ['notify a', 'play paper']);
});

test('a reload or a second tab does not repeat it, the next sheet does remind', async () => {
  const b = browser();
  await b.openTab()(PAPER);
  const reloaded = b.openTab();
  await reloaded(PAPER);
  assert.equal(b.reminders().length, 2);
  await reloaded(null);
  await reloaded({ ...PAPER, id: 'b' });
  assert.deepEqual(b.reminders().slice(2), ['notify b', 'play paper']);
});

test('turning the stack over has its own title and reminds once', async () => {
  const b = browser();
  const flip: ReminderEvent = { ...PAPER, id: 'f', kind: 'flip' };
  await b.openTab()(flip);
  await b.openTab()({ ...flip, age_s: 30 });
  assert.deepEqual(b.reminders(), ['notify f', 'play flip']);
  assert.equal(REMINDER_TITLE.flip, '请翻面');
});

test('each channel follows its own switch', async () => {
  for (const [prefs, expected] of [
    [{ sound: true, desktop: false }, ['play paper']],
    [{ sound: false, desktop: true }, ['notify a']],
    [{ sound: false, desktop: false }, []],
  ] as const) {
    const b = browser(prefs);
    await b.openTab()(PAPER);
    assert.deepEqual(b.reminders(), expected);
  }
});

test('switching on later does not replay an event that has passed', async () => {
  const prefs = { sound: false, desktop: false };
  const b = browser(prefs);
  const tab = b.openTab();
  await tab(PAPER);
  prefs.sound = true;
  await tab(PAPER);
  assert.deepEqual(b.reminders(), []);
});

test('the notification goes away once the event is dealt with', async () => {
  const b = browser();
  const tab = b.openTab();
  await tab(PAPER);
  b.log.length = 0;
  await tab(PAPER);
  assert.deepEqual(b.log, []);
  await tab(null);
  assert.deepEqual(b.log, ['close']);
});

test('an event that ends before the claim is granted stays silent', async () => {
  const b = browser();
  const tab = b.openTab();
  const pending = tab(PAPER);
  await tab(null);
  await pending;
  assert.deepEqual(b.reminders(), []);
});

test('a job finished long ago is not announced, a sheet still awaited is', async () => {
  const b = browser();
  await b.openTab()({ id: 'd', kind: 'done', message: '', age_s: 3600 });
  assert.deepEqual(b.reminders(), []);
  await b.openTab()({ ...PAPER, age_s: 3600 });
  assert.equal(b.reminders().length, 2);
});

test('blocked sound is reported', async () => {
  const b = browser({ sound: true, desktop: false }, false);
  await b.openTab()(PAPER);
  assert.deepEqual(b.reminders(), ['play paper', 'blocked']);
});

test('a tab still reminds once when storage is unusable', async () => {
  const fail = () => {
    throw new Error('denied');
  };
  const claim = createClaimer({ read: fail, write: fail, exclusive: async (fn) => fn() });
  assert.equal(await claim('a'), true);
  assert.equal(await claim('a'), false);
});

test('preferences and permission states', () => {
  assert.deepEqual(parsePrefs(null), { sound: true, desktop: false });
  assert.deepEqual(parsePrefs('{"sound":false}'), { sound: false, desktop: false });
  assert.deepEqual(parsePrefs('nonsense'), { sound: true, desktop: false });
  assert.equal(desktopStatus({ secure: false, permission: 'granted' }), 'insecure');
  assert.equal(desktopStatus({ secure: true, permission: undefined }), 'unsupported');
  assert.equal(desktopStatus({ secure: true, permission: 'denied' }), 'denied');
});
