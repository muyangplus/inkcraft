import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type {
  BatchInfo,
  CreateBatchLayoutRequest,
  LayoutConfig,
  Roster,
  WritingRegion,
} from '../api/types';
import { isJobRunning } from './loadStoredLayout';
import {
  cancelPendingCompose,
  currentComposeSeq,
  nextComposeSeq,
  waitForLayoutTask,
} from './slices/storeTypes';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';
import { useWriterStore } from './useWriterStore';

/** What a layout was filled in with, kept so changed settings can be applied to the same list. */
export type BatchInput = Pick<CreateBatchLayoutRequest, 'source_name' | 'columns' | 'records'>;

/** Choice for a region that keeps the template's text. */
export const KEEP_TEXT = -1;
const GENERATE_TIMEOUT_MS = 15 * 60_000;
const LABEL_COLUMNS = ['姓名', '名字', '名称', '收件人', '收信人', '称呼', 'name'];

const normalized = (name: string) => name.replace(/[\s:：_-]/g, '').toLowerCase();

/** Regions a column can fill: enabled fields for text. */
export function fillableRegions(config: LayoutConfig): WritingRegion[] {
  return config.regions.filter((r) => r.enabled && r.role === 'field' && !r.drawing_id);
}

/** The column for each region: the person's choice, or else the column of the same name. */
export function columnChoices(
  roster: Roster,
  regions: WritingRegion[],
  chosen: Record<string, number>,
): Record<string, number> {
  const names = roster.columns.map(normalized);
  const result: Record<string, number> = {};
  for (const region of regions) {
    const wanted = [region.name, region.field_key].map(normalized).filter(Boolean);
    result[region.region_id] =
      chosen[region.region_id] ?? names.findIndex((name) => wanted.includes(name));
  }
  return result;
}

/** The column that names each record: the person's choice, a name column, or the first one filled in. */
export function labelColumnChoice(
  roster: Roster,
  columns: Record<string, number>,
  chosen: number | null,
): number {
  if (chosen !== null) return chosen;
  const byName = roster.columns.findIndex((c) => LABEL_COLUMNS.includes(normalized(c)));
  if (byName >= 0) return byName;
  return Math.max(0, Object.values(columns).find((c) => c >= 0) ?? 0);
}

function recordLabel(text: string, row: number): string {
  const label = text.replace(/\s+/g, ' ').trim();
  if (!label) return `第 ${row} 行`;
  return label.length > 24 ? `${label.slice(0, 24)}…` : label;
}

interface BatchStoreState {
  file: File | null;
  roster: Roster | null;
  reading: boolean;
  readError: string | null;
  /** Column index by region_id, only where the person chose one. */
  chosenColumns: Record<string, number>;
  chosenLabelColumn: number | null;

  /** What the layout on the canvas, or the last one before settings changed, was filled in with. */
  input: BatchInput | null;
  generating: boolean;
  progress: string;

  readFile: (file: File, sheet?: string) => Promise<void>;
  chooseColumn: (regionId: string, column: number) => void;
  chooseLabelColumn: (column: number) => void;
  /** Fill the template in with the list as mapped. Never moves the machine. */
  generate: () => Promise<boolean>;
  /** Apply the present settings to the list used last. */
  regenerate: () => Promise<boolean>;
  forget: () => void;
}

let readSeq = 0;

export const useBatchStore = create<BatchStoreState>((set, get) => {
  const fill = async (input: BatchInput): Promise<boolean> => {
    if (get().generating) return false;
    const vp = useViewportStore.getState();
    if (isJobRunning()) {
      vp.pushToast('写字机正在书写，请等书写结束后再生成', 'info');
      return false;
    }
    cancelPendingCompose();
    const mySeq = nextComposeSeq();
    const isCurrent = () => mySeq === currentComposeSeq();
    const { currentDoc, config } = useDocumentLayoutStore.getState();
    set({ generating: true, progress: '正在排版…' });
    useDocumentLayoutStore.setState({ composing: true });
    try {
      const created = await restClient.createBatchLayout({
        doc_id: currentDoc?.doc_id ?? null,
        writer_id: useWriterStore.getState().activeWriterId,
        config,
        ...input,
      });
      if (created.task_id) {
        await waitForLayoutTask(created.task_id, isCurrent, {
          timeoutMs: GENERATE_TIMEOUT_MS,
          onProgress: (progress) => set({ progress }),
        });
      }
      const layout = isCurrent() ? await restClient.getLayout(created.layout_id) : null;
      if (!layout || !isCurrent()) {
        vp.pushToast('版面在生成时有改动，名单没有填入，请重新生成', 'info');
        return false;
      }
      if (isJobRunning()) throw new Error('写字机已开始书写，请等书写结束后再生成');
      set({ input });
      useDocumentLayoutStore.setState({ layout, activePagePaths: null, currentPageIndex: 0 });
      vp.setWriteScope('all');
      await useDocumentLayoutStore.getState().setCurrentPageIndex(0);

      const records = layout.batch?.records ?? [];
      const toCheck = records.filter((r) => r.issues.length > 0).length;
      const skipped = records.filter((r) => r.first_page === null).length;
      vp.pushToast(
        `已填好 ${records.length - skipped} 份，共 ${layout.page_count} 页。` +
          (toCheck > 0 ? `有 ${toCheck} 份需要检查` : '没有发现超框或缺字') +
          (skipped > 0 ? `，其中 ${skipped} 份没有可写的内容，不会书写` : ''),
        toCheck > 0 ? 'info' : 'success',
      );
      return true;
    } catch (err) {
      vp.pushToast(`填写名单失败: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    } finally {
      set({ generating: false });
      if (isCurrent()) useDocumentLayoutStore.setState({ composing: false });
    }
  };

  return {
    file: null,
    roster: null,
    reading: false,
    readError: null,
    chosenColumns: {},
    chosenLabelColumn: null,
    input: null,
    generating: false,
    progress: '',

    readFile: async (file, sheet) => {
      const seq = ++readSeq;
      set({ file, reading: true, readError: null });
      try {
        const roster = await restClient.readRoster(file, sheet);
        if (seq === readSeq) set({ roster, chosenColumns: {}, chosenLabelColumn: null });
      } catch (err) {
        if (seq === readSeq) {
          set({ roster: null, readError: err instanceof Error ? err.message : String(err) });
        }
      } finally {
        if (seq === readSeq) set({ reading: false });
      }
    },

    chooseColumn: (regionId, column) =>
      set((s) => ({ chosenColumns: { ...s.chosenColumns, [regionId]: column } })),
    chooseLabelColumn: (column) => set({ chosenLabelColumn: column }),

    generate: async () => {
      const { roster, chosenColumns, chosenLabelColumn } = get();
      if (!roster) return false;
      const regions = fillableRegions(useDocumentLayoutStore.getState().config);
      const columns = columnChoices(roster, regions, chosenColumns);
      const labelColumn = labelColumnChoice(roster, columns, chosenLabelColumn);
      const mapped = Object.entries(columns).filter(([, column]) => column >= 0);
      return fill({
        source_name: roster.sheets.length > 1 ? `${roster.filename}（${roster.sheet}）` : roster.filename,
        columns: Object.fromEntries(mapped.map(([id, column]) => [id, roster.columns[column]])),
        records: roster.rows.map(({ row, cells }) => ({
          row,
          label: recordLabel(cells[labelColumn] ?? '', row),
          texts: Object.fromEntries(mapped.map(([id, column]) => [id, cells[column] ?? ''])),
        })),
      });
    },

    regenerate: async () => {
      const { input } = get();
      return input ? fill(input) : false;
    },

    forget: () => set({ input: null }),
  };
});

function inputOf(batch: BatchInfo): BatchInput {
  return {
    source_name: batch.source_name,
    columns: batch.columns,
    records: batch.records.map(({ row, label, texts }) => ({ row, label, texts })),
  };
}

// A layout from the writing history or a running job brings its list along.
useDocumentLayoutStore.subscribe((state, previous) => {
  const batch = state.layout?.batch;
  if (batch && state.layout !== previous.layout) useBatchStore.setState({ input: inputOf(batch) });
  // The list belongs to the form it was made for.
  else if (state.currentDoc?.doc_id !== previous.currentDoc?.doc_id && !batch) {
    useBatchStore.getState().forget();
  }
});
