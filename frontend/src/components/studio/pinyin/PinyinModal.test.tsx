import { act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { restClient } from '../../../api/restClient';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { button, click, render } from '../../../test/render';
import { PinyinModal } from './PinyinModal';

const char = (c: string, char_index: number, over: object = {}) => ({
  char: c, inline_index: 0, char_index, pinyin: '', options: [], fixed: false, ...over,
});
const line = (pinyin: string, fixed: boolean) => ({
  doc_id: 'd',
  sha256: '',
  blocks: [{
    block_id: 'p',
    chars: [
      char('银', 0, { pinyin: 'yín' }),
      char('行', 1, { pinyin, fixed, polyphonic: true, options: ['háng', 'xíng'] }),
      char('。', 2),
    ],
  }],
});

beforeEach(() => {
  vi.spyOn(restClient, 'getDocumentPinyin').mockResolvedValue(line('xíng', false));
  useViewportStore.setState({ activeModal: 'pinyin', toasts: [] });
  useDocumentLayoutStore.setState({
    currentDoc: { doc_id: 'd', source: { sha256: '' } } as never,
    blocks: [],
    composeNow: vi.fn(),
  });
});

describe('checking the pinyin', () => {
  it('changes the reading of the character that was picked, and shows the stored one', async () => {
    const save = vi.spyOn(restClient, 'setDocumentPinyin').mockResolvedValue({ sha256: 'x', markdown: '' } as never);
    const box = await render(<PinyinModal />);
    expect(box.textContent).toContain('共 1 处');
    await click(button(box, '行，读音 xíng'));
    vi.mocked(restClient.getDocumentPinyin).mockResolvedValue(line('háng', true));
    await click(button(box, 'háng'));
    expect(save).toHaveBeenCalledWith('d', {
      block_id: 'p', inline_index: 0, char_index: 1, char: '行', pinyin: 'háng',
    });
    await click(button(box, '行，读音 háng'));
    await click(button(box, '恢复自动'));
    expect(save).toHaveBeenLastCalledWith('d', expect.objectContaining({ pinyin: null }));
  });

  it('keeps the choice open when saving fails', async () => {
    vi.spyOn(restClient, 'setDocumentPinyin').mockRejectedValue(new Error('读音格式不对'));
    const box = await render(<PinyinModal />);
    await click(button(box, '行，读音 xíng'));
    await click(button(box, 'háng'));
    expect(button(box, 'xíng').getAttribute('aria-pressed')).toBe('true');
    expect(useViewportStore.getState().toasts[0].message).toContain('读音格式不对');
  });

  it('says when the pinyin cannot be read', async () => {
    vi.mocked(restClient.getDocumentPinyin).mockRejectedValue(new Error('断开'));
    const box = await render(<PinyinModal />);
    await act(async () => undefined);
    expect(box.textContent).toContain('读取拼音失败：断开');
  });
});
