import { useCallback, useEffect, useRef, useState } from 'react';
import { restClient } from '../../../api/restClient';
import type { HandwritingCheck, HandwritingSession } from '../../../api/types';
import { flatten, unflatten, type InkStroke } from '../../../utils/inkStroke';
import { errorText } from '../../../utils/waitForTask';

/** Every repetition of a character, each with its strokes in the order written */
export type Samples = InkStroke[][];

const SAVE_DELAY_MS = 800;

/**
 * What was written in a session. Saves by itself shortly after the last stroke; what could not
 * be saved is kept and tried again with the next save.
 */
export function useSamples(session: HandwritingSession) {
  const { session_id: sessionId, repeats } = session;
  const cache = useRef(new Map<string, Samples>());
  const dirty = useRef(new Set<string>());
  const timer = useRef<number>(undefined);
  const saving = useRef<Promise<void>>(Promise.resolve());

  const [, redraw] = useState(0);
  const [written, setWritten] = useState(() => new Set(Object.keys(session.written)));
  const [checks, setChecks] = useState<Record<string, HandwritingCheck[]>>({});
  const [error, setError] = useState<string | null>(null);

  const get = (char: string): Samples | undefined =>
    cache.current.get(char) ?? (session.written[char] ? undefined : Array.from({ length: repeats }, () => []));

  const load = useCallback(
    async (char: string) => {
      if (cache.current.has(char)) return;
      const { samples } = await restClient.getHandwritingSamples(sessionId, char);
      if (cache.current.has(char)) return;
      cache.current.set(char, Array.from({ length: repeats }, (_, i) => unflatten(samples[i] ?? [])));
      redraw((n) => n + 1);
    },
    [sessionId, repeats],
  );

  /** Resolves with whether everything is saved. */
  const flush = useCallback((): Promise<boolean> => {
    window.clearTimeout(timer.current);
    saving.current = saving.current.then(async () => {
      for (const char of [...dirty.current]) {
        dirty.current.delete(char);
        const samples = cache.current.get(char)!.filter((s) => s.length > 0).map(flatten);
        try {
          const res = await restClient.saveHandwritingSamples(sessionId, char, samples);
          setChecks((all) => ({ ...all, [char]: res.checks }));
          setError(null);
        } catch (err) {
          dirty.current.add(char);
          setError(errorText(err));
          return;
        }
      }
    });
    return saving.current.then(() => dirty.current.size === 0);
  }, [sessionId]);

  const set = (char: string, samples: Samples) => {
    cache.current.set(char, samples);
    dirty.current.add(char);
    setWritten((all) => {
      const next = new Set(all);
      if (samples.some((s) => s.length > 0)) next.add(char);
      else next.delete(char);
      return next;
    });
    // The verdict was about the strokes before this change
    setChecks(({ [char]: _, ...rest }) => rest);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), SAVE_DELAY_MS);
  };

  useEffect(() => () => void flush(), [flush]);

  return { get, set, load, flush, written, checks, error };
}
