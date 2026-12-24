import { create } from 'zustand';
import { restClient } from '../api/restClient';
import type { PhotoTextLine } from '../api/types';
import { rotateQuarterTurn } from '../utils/photoFiles';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

export interface ImportPhoto {
  id: number;
  name: string;
  blob: Blob;
  url: string;
  status: 'waiting' | 'running' | 'done' | 'error';
  lines: PhotoTextLine[];
  /** What the manuscript gets; the user may have changed it. */
  text: string;
  edited: boolean;
  sideways: boolean;
  error: string | null;
}

export const MAX_PHOTOS = 40;
const TITLE_CHARS = 20;

interface PhotoImportState {
  photos: ImportPhoto[];
  activeId: number | null;
  title: string;
  /** Null until asked. */
  available: boolean | null;
  reading: boolean;
  creating: boolean;

  /** Opens the dialog, adding the files if there are any. */
  open: (files?: File[]) => void;
  addFiles: (files: File[]) => Promise<void>;
  select: (id: number) => void;
  setTitle: (title: string) => void;
  setText: (id: number, text: string) => void;
  rotate: (id: number) => Promise<void>;
  retry: (id: number) => void;
  remove: (id: number) => void;
  createDocument: () => Promise<void>;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));
const isPdf = (file: File) => /\.pdf$/i.test(file.name) || file.type === 'application/pdf';

async function pdfPages(file: File, limit: number): Promise<{ pages: File[]; total: number }> {
  const preview = await restClient.previewDocument(file);
  try {
    const pages: File[] = [];
    for (let i = 0; i < Math.min(limit, preview.page_count); i++) {
      const res = await fetch(restClient.getPreviewThumbUrl(preview.preview_id, i, 200));
      if (!res.ok) throw new Error(`第 ${i + 1} 页无法读取`);
      const name = preview.page_count > 1 ? `${file.name} 第 ${i + 1} 页` : file.name;
      pages.push(new File([await res.blob()], name, { type: 'image/jpeg' }));
    }
    return { pages, total: preview.page_count };
  } finally {
    void restClient.cancelDocumentPreview(preview.preview_id).catch(() => undefined);
  }
}

let nextId = 1;
let recognizing = false;

export const usePhotoImportStore = create<PhotoImportState>((set, get) => {
  const toast = (message: string, tone: 'warn' | 'error') =>
    useViewportStore.getState().pushToast(message, tone);
  const update = (id: number, changes: Partial<ImportPhoto>) =>
    set((s) => ({ photos: s.photos.map((p) => (p.id === id ? { ...p, ...changes } : p)) }));

  /** One at a time: the server does not work on two at once either. */
  const recognizeWaiting = async () => {
    if (recognizing) return;
    recognizing = true;
    try {
      for (;;) {
        const photo = get().photos.find((p) => p.status === 'waiting');
        if (!photo) return;
        update(photo.id, { status: 'running', error: null });
        // Removed or turned meanwhile: the result belongs to a picture that is no longer there
        const isStale = () => get().photos.find((p) => p.id === photo.id)?.blob !== photo.blob;
        try {
          const res = await restClient.recognizePhotoText(new File([photo.blob], photo.name));
          if (isStale()) continue;
          update(photo.id, {
            status: 'done',
            lines: res.lines,
            text: res.text,
            edited: false,
            sideways: res.sideways,
          });
        } catch (err) {
          if (!isStale()) update(photo.id, { status: 'error', error: messageOf(err) });
        }
      }
    } finally {
      recognizing = false;
    }
  };

  const add = (files: File[]) => {
    const photos = files.map<ImportPhoto>((file) => ({
      id: nextId++,
      name: file.name,
      blob: file,
      url: URL.createObjectURL(file),
      status: 'waiting',
      lines: [],
      text: '',
      edited: false,
      sideways: false,
      error: null,
    }));
    set((s) => ({ photos: [...s.photos, ...photos], activeId: s.activeId ?? photos[0]?.id ?? null }));
    void recognizeWaiting();
  };

  return {
    photos: [],
    activeId: null,
    title: '',
    available: null,
    reading: false,
    creating: false,

    open: (files = []) => {
      useViewportStore.getState().openModal('photo-import');
      restClient.getPhotoTextStatus().then(
        (res) => set({ available: res.available }),
        (err: unknown) => toast(`无法确认文字识别是否可用：${messageOf(err)}`, 'error'),
      );
      if (files.length > 0) void get().addFiles(files);
    },

    addFiles: async (files) => {
      set({ reading: true });
      let left = 0;
      try {
        for (const file of files) {
          const room = MAX_PHOTOS - get().photos.length;
          if (isPdf(file)) {
            const { pages, total } = room > 0 ? await pdfPages(file, room) : { pages: [], total: 1 };
            add(pages);
            left += total - pages.length;
          } else if (room > 0) add([file]);
          else left += 1;
        }
      } catch (err) {
        toast(`读取文件失败：${messageOf(err)}`, 'error');
      } finally {
        set({ reading: false });
      }
      if (left > 0) toast(`一次最多导入 ${MAX_PHOTOS} 张，有 ${left} 张没有加入`, 'warn');
    },

    select: (activeId) => set({ activeId }),
    setTitle: (title) => set({ title }),
    setText: (id, text) => update(id, { text, edited: true }),

    rotate: async (id) => {
      const photo = get().photos.find((p) => p.id === id);
      if (!photo) return;
      try {
        const blob = await rotateQuarterTurn(photo.blob);
        // Pressed twice in a row, or removed
        if (get().photos.find((p) => p.id === id)?.blob !== photo.blob) return;
        URL.revokeObjectURL(photo.url);
        update(id, {
          blob,
          url: URL.createObjectURL(blob),
          status: 'waiting',
          lines: [],
          text: '',
          edited: false,
          sideways: false,
        });
        void recognizeWaiting();
      } catch (err) {
        toast(`无法旋转照片：${messageOf(err)}`, 'error');
      }
    },

    retry: (id) => {
      update(id, { status: 'waiting', error: null });
      void recognizeWaiting();
    },

    remove: (id) => {
      const { photos, activeId } = get();
      const at = photos.findIndex((p) => p.id === id);
      if (at < 0) return;
      URL.revokeObjectURL(photos[at].url);
      const rest = photos.filter((p) => p.id !== id);
      const next = rest[Math.min(at, rest.length - 1)]?.id ?? null;
      set({ photos: rest, activeId: activeId === id ? next : activeId });
    },

    createDocument: async () => {
      const { photos, title, creating } = get();
      const text = photos
        .map((p) => p.text.trim())
        .filter(Boolean)
        .join('\n\n');
      if (!text || creating) return;
      const firstLine = text.split('\n')[0].replace(/^#+\s*/, '');
      set({ creating: true });
      try {
        const name = title.trim() || firstLine.slice(0, TITLE_CHARS);
        if (!(await useDocumentLayoutStore.getState().createTextDocument(name, text, false))) return;
        get().photos.forEach((p) => URL.revokeObjectURL(p.url));
        set({ photos: [], activeId: null, title: '' });
        const vp = useViewportStore.getState();
        if (vp.activeModal === 'photo-import') vp.openModal(null);
      } finally {
        set({ creating: false });
      }
    },
  };
});
