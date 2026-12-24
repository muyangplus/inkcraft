import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { JobHistoryItem } from '../api/types';
import { formatPageList } from '../utils/jobHistory';
import { isJobRunning, loadStoredLayout } from './loadStoredLayout';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useMachineStore } from './useMachineStore';
import { useSelectionStore } from './useSelectionStore';
import { useViewportStore } from './useViewportStore';

const PAGE_SIZE = 30;

interface HistoryStoreState {
  jobs: JobHistoryItem[];
  total: number;
  loading: boolean;
  error: string | null;
  rewritingJobId: string | null;

  /** Reload everything listed so far, or the first screenful. */
  refresh: () => Promise<void>;
  loadMore: () => Promise<void>;
  /** Load what a past job wrote. The person still zeroes the pen and presses start. */
  rewrite: (jobId: string) => Promise<void>;
}

let requestSeq = 0;

export const useHistoryStore = create<HistoryStoreState>((set, get) => {
  const load = async (count: number, offset: number) => {
    const seq = ++requestSeq;
    set({ loading: true });
    try {
      const res = await restClient.listJobs(count, offset);
      if (seq !== requestSeq) return;
      // A job started meanwhile shifts the list, so the next page may repeat an entry.
      const kept = offset > 0 ? get().jobs : [];
      const known = new Set(kept.map((j) => j.job_id));
      set({
        jobs: [...kept, ...res.jobs.filter((j) => !known.has(j.job_id))],
        total: res.total,
        error: null,
      });
    } catch (err) {
      if (seq === requestSeq) set({ error: err instanceof Error ? err.message : String(err) });
    } finally {
      if (seq === requestSeq) set({ loading: false });
    }
  };

  return {
    jobs: [],
    total: 0,
    loading: false,
    error: null,
    rewritingJobId: null,

    refresh: () => load(Math.min(100, Math.max(PAGE_SIZE, get().jobs.length)), 0),
    loadMore: () => load(PAGE_SIZE, get().jobs.length),

    rewrite: async (jobId) => {
      if (get().rewritingJobId) return;
      const vp = useViewportStore.getState();
      if (isJobRunning()) {
        vp.pushToast('写字机正在书写，请等书写结束后再重写', 'info');
        return;
      }
      set({ rewritingJobId: jobId });
      try {
        const job = await restClient.getJobRewrite(jobId);
        const pages = [...job.page_indices].sort((a, b) => a - b); // Duplex jobs list fronts first.
        const first = pages[0] ?? 0;
        await loadStoredLayout(job.layout_id, job.doc_id, first);

        // The start button writes either one page or everything from it to the end.
        const layoutPages = useDocumentLayoutStore.getState().layout?.page_count ?? pages.length;
        const toTheEnd = pages.length === layoutPages - first;
        if (layoutPages > 1) vp.setWriteScope(toTheEnd && pages.length > 1 ? 'all' : 'page');
        vp.setDuplex(job.duplex);
        useSelectionStore.getState().setSelection(job.layout_id, first, job.selection);
        vp.openModal(null);
        const name = job.document_name ? `「${job.document_name}」` : '那次的内容';
        vp.pushToast(
          `已载入${name}第 ${formatPageList(pages)} 页${job.duplex ? '（双面）' : ''}${job.selection ? '选中的部分' : ''}和当时的设置。写字机不会自动开始，请放好纸、对好零点，再点「开始书写」`,
          'success',
        );
        if (pages.length > 1 && !toTheEnd) {
          vp.pushToast('那次写的不是连续到末页，请逐页选择后书写', 'info');
        }
        if (job.source_changed) {
          vp.pushToast(
            '文稿、字库或软件在那之后有变化。画布上是当时的版面；一旦修改文稿或设置，会按现在的内容重新排版',
            'info',
          );
        }
        if (useMachineStore.getState().recoverableJob) {
          vp.pushToast('上次未写完的作业仍可在写字机面板续写；开始新的书写后，就不再提示续写', 'info');
        }
      } catch (err) {
        vp.pushToast(`无法重写: ${err instanceof Error ? err.message : String(err)}`, 'error');
        void get().refresh();
      } finally {
        set({ rewritingJobId: null });
      }
    },
  };
});
