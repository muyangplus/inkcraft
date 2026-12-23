import type { ReminderKind } from './reminders';

/** Notes as [frequency in Hz, start in s, length in s]. */
const PAPER: Array<[number, number, number]> = [
  [659, 0, 0.22],
  [880, 0.2, 0.4],
  [659, 0.9, 0.22],
  [880, 1.1, 0.5],
];

const CHIMES: Record<ReminderKind, Array<[number, number, number]>> = {
  paper: PAPER,
  flip: PAPER,
  pen: [
    [784, 0, 0.18],
    [784, 0.28, 0.35],
  ],
  done: [
    [523, 0, 0.22],
    [659, 0.18, 0.22],
    [784, 0.36, 0.22],
    [1047, 0.54, 0.7],
  ],
  fault: [
    [880, 0, 0.2],
    [587, 0.24, 0.28],
    [880, 0.7, 0.2],
    [587, 0.94, 0.28],
    [880, 1.4, 0.2],
    [587, 1.64, 0.45],
  ],
};

const PEAK_GAIN = 0.28;

let context: AudioContext | null = null;

/** Call from a click or key press: browsers keep audio locked until then. */
export function unlockAudio(): void {
  if (typeof AudioContext === 'undefined') return;
  context ??= new AudioContext();
  if (context.state !== 'running') void context.resume().catch(() => undefined);
}

/** Resolves to false when the browser has not allowed sound yet. */
export async function playChime(kind: ReminderKind): Promise<boolean> {
  if (typeof AudioContext === 'undefined') return false;
  context ??= new AudioContext();
  const ctx = context;
  if (ctx.state !== 'running') {
    // While audio is locked, resume() stays pending instead of failing.
    await Promise.race([
      ctx.resume().catch(() => undefined),
      new Promise((resolve) => window.setTimeout(resolve, 400)),
    ]);
  }
  // Re-read: resume() changes it behind the type checker's back.
  if ((ctx.state as AudioContextState) !== 'running') return false;

  const t0 = ctx.currentTime + 0.03;
  for (const [frequency, start, length] of CHIMES[kind]) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.value = frequency;
    // Ramps instead of steps, which would click.
    gain.gain.setValueAtTime(0.0001, t0 + start);
    gain.gain.exponentialRampToValueAtTime(PEAK_GAIN, t0 + start + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + start + length);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t0 + start);
    osc.stop(t0 + start + length + 0.02);
  }
  return true;
}
