import { useCallback, useState } from 'react';

interface History<T> {
  past: T[];
  present: T;
  future: T[];
}

const MAX_STEPS = 200;

export interface HistoryApi<T> {
  present: T;
  canUndo: boolean;
  canRedo: boolean;
  /** `merge` makes the change part of the previous step (a key held down). */
  commit: (next: T, merge?: boolean) => void;
  undo: () => void;
  redo: () => void;
  reset: (value: T) => void;
}

export function useHistory<T>(initial: T): HistoryApi<T> {
  const [state, setState] = useState<History<T>>({ past: [], present: initial, future: [] });

  const commit = useCallback(
    (next: T, merge = false) =>
      setState((s) => {
        if (next === s.present) return s;
        const past = merge && s.past.length > 0 ? s.past : [...s.past, s.present].slice(-MAX_STEPS);
        return { past, present: next, future: [] };
      }),
    [],
  );
  const undo = useCallback(
    () =>
      setState((s) =>
        s.past.length === 0
          ? s
          : { past: s.past.slice(0, -1), present: s.past[s.past.length - 1], future: [s.present, ...s.future] },
      ),
    [],
  );
  const redo = useCallback(
    () =>
      setState((s) =>
        s.future.length === 0
          ? s
          : { past: [...s.past, s.present], present: s.future[0], future: s.future.slice(1) },
      ),
    [],
  );
  const reset = useCallback((present: T) => setState({ past: [], present, future: [] }), []);

  return {
    present: state.present,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    commit,
    undo,
    redo,
    reset,
  };
}
