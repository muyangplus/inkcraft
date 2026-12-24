import { act } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { PhotoImportModal } from '../components/studio/PhotoImportModal';
import { button, click, render } from '../test/render';
import * as photoFiles from '../utils/photoFiles';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { MAX_PHOTOS, usePhotoImportStore } from './usePhotoImportStore';
import { useViewportStore } from './useViewportStore';

const photo = (name: string) => new File(['x'], name, { type: 'image/jpeg' });
const read = (text: string, score = 0.99) => ({
  text,
  lines: [{ text, score, box: [0, 0, 1, 0.1] }],
  sideways: false,
});
const store = () => usePhotoImportStore.getState();
const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 0))));

beforeEach(async () => {
  vi.restoreAllMocks();
  URL.createObjectURL = vi.fn(() => 'blob:photo');
  URL.revokeObjectURL = vi.fn();
  usePhotoImportStore.setState({ photos: [], activeId: null, title: '', available: null, creating: false });
  useViewportStore.setState({ activeModal: null, toasts: [] });
  vi.spyOn(restClient, 'getPhotoTextStatus').mockResolvedValue({ available: true });
});

it('recognizes the photos one after another and joins them in order', async () => {
  let atOnce = 0;
  vi.spyOn(restClient, 'recognizePhotoText').mockImplementation(async (file) => {
    expect(++atOnce).toBe(1);
    await Promise.resolve();
    atOnce -= 1;
    return read(`${file.name}的字`);
  });
  const create = vi.fn(async () => true);
  useDocumentLayoutStore.setState({ createTextDocument: create });

  store().open([photo('甲'), photo('乙')]);
  const box = await render(<PhotoImportModal />);
  await settle();
  await click(button(box, '生成文稿'));
  expect(create).toHaveBeenCalledWith('甲的字', '甲的字\n\n乙的字', false);
  expect(store().photos).toEqual([]);
  expect(useViewportStore.getState().activeModal).toBeNull();
});

it('keeps the text if the manuscript could not be made', async () => {
  vi.spyOn(restClient, 'recognizePhotoText').mockResolvedValue(read('字'));
  useDocumentLayoutStore.setState({ createTextDocument: vi.fn(async () => false) });
  store().open([photo('甲')]);
  await settle();
  await act(() => store().createDocument());
  expect(store().photos[0].text).toBe('字');
  expect(useViewportStore.getState().activeModal).toBe('photo-import');
});

it('marks lines to check and tells about a failure without losing the others', async () => {
  vi.spyOn(restClient, 'recognizePhotoText')
    .mockResolvedValueOnce(read('不清楚', 0.5))
    .mockRejectedValueOnce(new Error('读不了'));
  store().open([photo('甲'), photo('乙')]);
  const box = await render(<PhotoImportModal />);
  await settle();
  expect(box.querySelectorAll('.photo-line.is-unsure')).toHaveLength(1);
  expect(box.textContent).toContain('有 1 行不太确定');
  expect(box.textContent).toContain('1 张识别失败，不会包含');
  expect(button(box, '生成文稿').disabled).toBe(false);
  await act(async () => store().select(store().photos[1].id));
  expect(box.textContent).toContain('读不了');
});

it('ignores the result of a photo that was turned meanwhile', async () => {
  let finish: (value: ReturnType<typeof read>) => void = () => undefined;
  vi.spyOn(restClient, 'recognizePhotoText')
    .mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    .mockResolvedValueOnce(read('正的'));
  vi.spyOn(photoFiles, 'rotateQuarterTurn').mockResolvedValue(new Blob(['turned']));
  store().open([photo('甲')]);
  await settle();
  await act(() => store().rotate(store().photos[0].id));
  finish(read('横的'));
  await settle();
  expect(store().photos[0]).toMatchObject({ status: 'done', text: '正的' });
});

it('says what does not fit', async () => {
  vi.spyOn(restClient, 'recognizePhotoText').mockResolvedValue(read('字'));
  await act(() => store().addFiles(Array.from({ length: MAX_PHOTOS + 2 }, (_, i) => photo(`${i}`))));
  await settle();
  expect(store().photos).toHaveLength(MAX_PHOTOS);
  expect(useViewportStore.getState().toasts[0].message).toContain('有 2 张没有加入');
});

it('explains a missing component', async () => {
  vi.mocked(restClient.getPhotoTextStatus).mockResolvedValue({ available: false });
  store().open();
  const box = await render(<PhotoImportModal />);
  await settle();
  expect(box.querySelector('[role=alert]')?.textContent).toContain('没有安装文字识别组件');
});
