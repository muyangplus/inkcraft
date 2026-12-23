import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { MachineState } from '../api/types';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';

export const GUIDE_STEPS = ['writer', 'document', 'simulate', 'connect'] as const;
export type GuideStep = (typeof GUIDE_STEPS)[number];

const STORAGE_KEY = 'inkcraft_guide_v1';
/** Everything this app ever stored in the browser starts with one of these. */
const APP_KEY = /^(handwrite_|inkcraft)/;
const NOT_CONNECTED: MachineState[] = ['DISCONNECTED', 'CONNECTING', 'ERROR', 'ESTOPPED'];

interface GuideRecord {
  open: boolean;
  /** Steps that really happened, in no particular order. */
  done: GuideStep[];
}

interface GuideState extends GuideRecord {
  /** Counts how often the user asked for it, so that it can take the focus then. */
  reopened: number;
  /** Shows the guide on a fresh installation. Must run before anything is stored in the browser. */
  begin: () => Promise<void>;
  reopen: () => void;
  close: () => void;
  complete: (step: GuideStep) => void;
}

function load(): GuideRecord | null {
  try {
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? 'null');
    if (saved === null || typeof saved !== 'object') return null;
    const done = Array.isArray(saved.done) ? saved.done : [];
    return { open: saved.open === true, done: GUIDE_STEPS.filter((step) => done.includes(step)) };
  } catch {
    return null;
  }
}

function save({ open, done }: GuideRecord): boolean {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ open, done }));
    return true;
  } catch {
    return false;
  }
}

function usedBefore(): boolean {
  return Object.keys(window.localStorage).some((key) => APP_KEY.test(key));
}

export const useGuideStore = create<GuideState>((set, get) => {
  const update = (record: Partial<GuideRecord>) => {
    set(record);
    save(get());
  };

  return {
    open: false,
    done: [],
    reopened: 0,

    begin: async () => {
      const saved = load();
      if (saved) {
        set(saved);
        checkSteps();
        return;
      }
      try {
        const fresh = !usedBefore() && !(await restClient.usage()).has_data;
        // Without storage, skipping could not be remembered and the guide would return every time
        if (save({ open: fresh, done: [] })) set({ open: fresh });
        checkSteps();
      } catch {
        // The server did not answer. Better no guide than one that bothers an existing user.
      }
    },

    reopen: () => {
      const finished = GUIDE_STEPS.every((step) => get().done.includes(step));
      update({ open: true, done: finished ? [] : get().done });
      set((s) => ({ reopened: s.reopened + 1 }));
      checkSteps();
    },

    close: () => update({ open: false }),

    complete: (step) => {
      const { open, done } = get();
      if (open && !done.includes(step)) update({ done: [...done, step] });
    },
  };
});

/** Ticks off what can be read from the current state. */
function checkSteps(): void {
  const { complete } = useGuideStore.getState();
  const { machineState, mock } = useMachineStore.getState();
  if (useDocumentLayoutStore.getState().currentDoc) complete('document');
  if (!mock && !NOT_CONNECTED.includes(machineState)) complete('connect');
}

/** Follows the user's real actions. Returns how to stop. */
export function watchGuideSteps(): () => void {
  const stopDocuments = useDocumentLayoutStore.subscribe((s, before) => {
    if (s.currentDoc !== before.currentDoc) checkSteps();
  });
  const stopMachine = useMachineStore.subscribe((s, before) => {
    if (s.machineState !== before.machineState || s.mock !== before.mock) checkSteps();
    if (s.mock && s.jobState === 'COMPLETED' && before.jobState !== 'COMPLETED') {
      useGuideStore.getState().complete('simulate');
    }
  });
  return () => {
    stopDocuments();
    stopMachine();
  };
}
