import { create } from 'zustand';
import { templatePageIndex } from '../api/types';
import { createComposeSlice } from './slices/composeSlice';
import { createDocumentSlice } from './slices/documentSlice';
import { createLayoutConfigSlice } from './slices/layoutConfigSlice';
import type { DocumentLayoutStoreState } from './slices/storeTypes';

/** The page whose rules, regions and underlay apply to what is on the canvas. */
export const selectTemplatePageIndex = (s: DocumentLayoutStoreState): number =>
  templatePageIndex(s.layout, s.currentPageIndex);

export type { DocumentLayoutStoreState } from './slices/storeTypes';

export const useDocumentLayoutStore = create<DocumentLayoutStoreState>((...args) => ({
  ...createDocumentSlice(...args),
  ...createLayoutConfigSlice(...args),
  ...createComposeSlice(...args),
}));
