import { act } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { restClient } from '../api/restClient';
import { DEFAULT_LAYOUT_CONFIG, type FormFieldItem, type LayoutConfig } from '../api/types';
import type { DecodedPagePaths } from '../canvas/f32PathDecoder';
import { FormFieldsCard } from '../components/studio/regions/FormFieldsCard';
import { button, click, render } from '../test/render';
import { useDocumentLayoutStore } from './useDocumentLayoutStore';
import { useFormFieldsStore } from './useFormFieldsStore';

const blank = (name: string, x_mm: number): FormFieldItem => ({
  kind: 'cell',
  name,
  rows: 1,
  columns: 1,
  region: {
    x_mm,
    y_mm: 20,
    width_mm: 30,
    height_mm: 9,
    single_line: true,
    align: 'center',
    valign: 'middle',
    lines_per_page: null,
    paragraph_spacing_mm: null,
    box_columns: null,
    box_rows: 1,
  },
});

const onForm = (background_id: string | null): LayoutConfig => {
  const config = structuredClone(DEFAULT_LAYOUT_CONFIG);
  config.page_rules.uniform.background_id = background_id;
  return config;
};

const regions = () => useDocumentLayoutStore.getState().config.regions;

beforeEach(() => {
  useFormFieldsStore.getState().discard();
  useDocumentLayoutStore.setState({ currentDoc: null, layout: null, currentPageIndex: 0, activePagePaths: null, config: onForm('form') });
  vi.spyOn(restClient, 'findFormFields').mockResolvedValue({
    fields: [blank('姓名', 20), blank('', 60)],
    skew_deg: 1.4,
    truncated: false,
    has_text: true,
  });
});

it('creates regions only for the chosen blanks', async () => {
  const box = await render(<FormFieldsCard />);
  await click(button(box, '识别当前底稿'));
  expect(box.textContent).toContain('找到 2 处空位');
  expect(box.textContent).toContain('1.4°');
  expect(regions()).toHaveLength(0);

  await act(async () => useFormFieldsStore.getState().toggle(0));
  await click(button(box, '生成 1 个书写区域'));
  expect(regions()).toHaveLength(1);
  expect(regions()[0]).toMatchObject({ name: '空位 2', role: 'field', page_scope: '1', x_mm: 60, align: 'center' });
});

it('does not suggest a blank twice', async () => {
  const box = await render(<FormFieldsCard />);
  await click(button(box, '识别当前底稿'));
  await click(button(box, '生成 2 个书写区域'));
  await click(button(box, '识别当前底稿'));
  expect(button(box, '生成 0 个书写区域').disabled).toBe(true);
});

it('hides the blanks once another form lies under the page', async () => {
  const box = await render(<FormFieldsCard />);
  await click(button(box, '识别当前底稿'));
  // Composing alone must not end the review, even if it rounds the page size
  const activePagePaths = { widthMm: 209.9, heightMm: 297 } as DecodedPagePaths;
  await act(async () => useDocumentLayoutStore.setState({ activePagePaths }));
  expect(box.textContent).toContain('找到 2 处空位');

  await act(async () => useDocumentLayoutStore.setState({ config: onForm('other') }));
  expect(box.textContent).not.toContain('处空位。');
  expect(button(box, '识别当前底稿')).toBeTruthy();
});
