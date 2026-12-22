import { ApiError } from '../api/restClient';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useViewportStore } from './useViewportStore';

/**
 * A layout that was not used for long may have been cleaned up while this page was still showing it.
 * Say so and make it again from the document and settings on screen; false for any other error.
 */
export function remakeCleanedLayout(err: unknown, layoutId: string): boolean {
  if (!(err instanceof ApiError) || err.code !== 'LAYOUT_CLEANED') return false;
  const { layout, composing, composeNow } = useDocumentLayoutStore.getState();
  if (layout?.layout_id !== layoutId) return false;
  if (!composing) {
    useViewportStore
      .getState()
      .pushToast('这份排版很久没用，文件已自动清理，正在重新排版，完成后请再操作一次', 'info');
    void composeNow(layout.writer_id === 'builtin' ? null : layout.writer_id);
  }
  return true;
}
