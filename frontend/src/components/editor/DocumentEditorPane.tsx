import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Code2,
  Download,
  FileText,
  ImagePlus,
  PenLine,
  Save,
  Sigma,
  Sparkles,
  Table2,
  X,
} from 'lucide-react';
import { restClient } from '../../api/restClient';
import {
  applyTableStylePreset,
  TABLE_STYLE_OPTIONS,
  type DocBlock,
  type TableBorderStyle,
} from '../../api/types';
import { useAiWritingStore } from '../../stores/useAiWritingStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMarkdownDraftStore } from '../../stores/useMarkdownDraftStore';
import { useVersionStore } from '../../stores/useVersionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import type { TextRange } from '../../utils/aiEdit';
import { ConfirmButton } from '../common/ConfirmButton';
import { AiWritingPanel } from './AiWritingPanel';
import { InlineFigureBlock } from './InlineFigureBlock';
import { InlineFormulaBlock } from './InlineFormulaBlock';
import { InlineTableBlock } from './InlineTableBlock';
import { textInline } from './inlineFormat';
import {
  buildDocumentSegments,
  createBlock,
  createCell,
  insertBlockAfter,
  replaceTextRun,
} from './unifiedDocUtils';
import { UndoButtons } from './UndoButtons';
import { UnifiedTextSegment } from './UnifiedTextSegment';

function createStarterTableBlock(readingOrder: number): DocBlock {
  const headers = ['项目', '实测值', '单位'];
  const cells = [];
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 3; c++) {
      cells.push(createCell(r, c, [textInline(r === 0 ? headers[c] : '')]));
    }
  }
  return createBlock({
    block_id: `tbl-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 5)}`,
    page_index: 0,
    type: 'table',
    reading_order: readingOrder,
    level: 1,
    bbox_mm: [20, 40, 185, 85],
    table: {
      rows: 3,
      cols: 3,
      col_widths_mm: [55, 55, 55],
      row_heights_mm: [],
      cells,
      border_style: null,
      width_ratio: null,
      align: null,
    },
  });
}

const PAGE_META_TYPES: ReadonlySet<string> = new Set(['header', 'footer', 'page_number', 'discarded']);
const isPageMeta = (b: DocBlock) => PAGE_META_TYPES.has(b.type);

export const DocumentEditorPane: React.FC = () => {
  const imgInputRef = useRef<HTMLInputElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const mdTextareaRef = useRef<HTMLTextAreaElement>(null);
  const pendingImgAfterRef = useRef<number | null>(null);
  const lastHandledScrollNonceRef = useRef<number>(0);

  const currentDoc = useDocumentLayoutStore((s) => s.currentDoc);
  const blocks = useDocumentLayoutStore((s) => s.blocks);
  const markdown = useDocumentLayoutStore((s) => s.markdown);
  const savingDoc = useDocumentLayoutStore((s) => s.savingDoc);
  const config = useDocumentLayoutStore((s) => s.config);
  const updateConfig = useDocumentLayoutStore((s) => s.updateConfig);
  const saveDocumentMarkdown = useDocumentLayoutStore((s) => s.saveDocumentMarkdown);
  const saveDocumentBlocks = useDocumentLayoutStore((s) => s.saveDocumentBlocks);
  const patchDocumentBlock = useDocumentLayoutStore((s) => s.patchDocumentBlock);
  const applyGlobalImageStyle = useDocumentLayoutStore((s) => s.applyGlobalImageStyle);
  const uploadDocumentAsset = useDocumentLayoutStore((s) => s.uploadDocumentAsset);

  const editorSubMode = useViewportStore((s) => s.editorSubMode);
  const setEditorSubMode = useViewportStore((s) => s.setEditorSubMode);
  const setWorkspaceView = useViewportStore((s) => s.setWorkspaceView);
  const selectedObjectId = useViewportStore((s) => s.selectedObjectId);
  const setSelectedObjectId = useViewportStore((s) => s.setSelectedObjectId);
  const editorScrollTarget = useViewportStore((s) => s.editorScrollTarget);
  const clearEditorScrollTarget = useViewportStore((s) => s.clearEditorScrollTarget);
  const pushToast = useViewportStore((s) => s.pushToast);

  const docDraft = useMarkdownDraftStore((s) => (currentDoc ? s.drafts[currentDoc.doc_id] : undefined));
  const writeDraft = (text: string) => {
    if (currentDoc) useMarkdownDraftStore.getState().write(currentDoc.doc_id, text);
  };
  const mdDraft = docDraft?.text ?? markdown;
  const [mdSelection, setMdSelection] = useState<TextRange | null>(null);
  const aiPanelOpen = useAiWritingStore((s) => s.panelOpen);
  const aiApplying = useAiWritingStore((s) => s.applying);
  const toggleAiPanel = useAiWritingStore((s) => s.togglePanel);
  const [showHiddenMeta, setShowHiddenMeta] = useState(false);
  const [flashLocateId, setFlashLocateId] = useState<string | null>(null);

  const draftChanged = currentDoc !== null && mdDraft !== markdown;
  /** The manuscript was changed elsewhere after the draft was begun. */
  const draftOutdated = draftChanged && docDraft?.base !== markdown;
  useEffect(() => {
    const { setUnsavedDraft } = useVersionStore.getState();
    setUnsavedDraft(draftChanged);
    return () => setUnsavedDraft(false);
  }, [draftChanged]);

  useEffect(() => {
    setMdSelection(null);
  }, [currentDoc?.doc_id]);

  // React's onSelect misses a selection whose mouse button is released outside the text field
  useEffect(() => {
    const remember = () => {
      const el = mdTextareaRef.current;
      if (!el || document.activeElement !== el) return;
      const { selectionStart: start, selectionEnd: end } = el;
      setMdSelection((s) => (s?.start === start && s.end === end ? s : { start, end }));
    };
    document.addEventListener('selectionchange', remember);
    return () => document.removeEventListener('selectionchange', remember);
  }, []);

  useEffect(() => {
    if (!editorScrollTarget || editorScrollTarget.nonce === lastHandledScrollNonceRef.current) {
      return;
    }
    if (editorSubMode !== 'visual') {
      setEditorSubMode('visual');
      return;
    }
    lastHandledScrollNonceRef.current = editorScrollTarget.nonce;
    const targetBlockId = editorScrollTarget.blockId;
    clearEditorScrollTarget();

    const raf = requestAnimationFrame(() => {
      const container = scrollContainerRef.current;
      if (!container) return;
      const targets = Array.from(container.querySelectorAll<HTMLElement>('[data-block-id]'));
      const found = targets.find((el) => el.dataset.blockId === targetBlockId);
      if (found) {
        const scrollEl = found.classList.contains('rendered-block')
          ? found
          : (found.closest('.unified-text-segment') ?? found);
        scrollEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setFlashLocateId(targetBlockId);
      }
    });
    const timer = window.setTimeout(() => {
      setFlashLocateId((cur) => (cur === targetBlockId ? null : cur));
    }, 1300);
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
  }, [editorScrollTarget, editorSubMode, setEditorSubMode, clearEditorScrollTarget]);

  const visibleBlocks = useMemo(
    () =>
      blocks.filter((b) => showHiddenMeta || !isPageMeta(b)),
    [blocks, showHiddenMeta],
  );
  const hiddenBlocks = useMemo(() => blocks.filter(isPageMeta), [blocks]);

  const segments = useMemo(() => buildDocumentSegments(visibleBlocks), [visibleBlocks]);

  const docStats = useMemo(() => {
    let formulaCnt = 0;
    let figCnt = 0;
    let tblCnt = 0;
    for (const b of visibleBlocks) {
      if (b.type === 'formula_block') formulaCnt += 1;
      else if (b.type === 'figure' || b.type === 'chart') figCnt += 1;
      else if (b.type === 'table') tblCnt += 1;
    }
    return { formulaCnt, figCnt, tblCnt };
  }, [visibleBlocks]);

  const aiButton = (
    <button
      type="button"
      className={`btn btn-xs ${aiPanelOpen ? 'is-on' : ''}`}
      aria-pressed={aiPanelOpen}
      title="用 AI 起草、改写或校对（Alt+A）"
      onClick={toggleAiPanel}
    >
      <PenLine size={11} /> AI 写作
    </button>
  );
  const aiPanel = aiPanelOpen && (
    <AiWritingPanel
      draft={currentDoc ? mdDraft : ''}
      onDraftChange={writeDraft}
      // The visual editor has no selection in the Markdown text
      selection={editorSubMode === 'markdown' ? mdSelection : null}
    />
  );

  if (!currentDoc) {
    return (
      <section className="editor-pane empty">
        <div className="editor-empty-box">
          <FileText size={28} style={{ color: 'var(--accent-primary)', opacity: 0.7 }} />
          <div style={{ fontWeight: 700, fontSize: 13.5 }}>尚未打开文稿</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            请先上传 `.docx / .pdf / .md / .txt`，或使用「速写文本」创建一体化手写报告。
          </div>
          <button type="button" className="btn btn-sm" onClick={() => setWorkspaceView('canvas')}>
            返回画布预览
          </button>
          {aiButton}
        </div>
        {aiPanel}
      </section>
    );
  }

  // Leaving a text field saves it, so the click that left it may start the next change before the
  // text is stored: a change is made to the blocks as they are once its turn comes.
  const commitVisualBlocks = (change: (visible: DocBlock[]) => DocBlock[]) =>
    saveDocumentBlocks((latest) =>
      [
        ...change(latest.filter((b) => showHiddenMeta || !isPageMeta(b))),
        ...(showHiddenMeta ? [] : latest.filter(isPageMeta)),
      ].map((b, idx) => ({ ...b, reading_order: idx })),
    );

  const handleCommitTextRun = async (
    startVisIdx: number,
    endVisIdx: number,
    nextBlocks: DocBlock[],
  ) => {
    await commitVisualBlocks((latest) =>
      replaceTextRun(latest, visibleBlocks, startVisIdx, endVisIdx, nextBlocks),
    );
  };

  const handleDeleteBlock = (blockId: string) => {
    void commitVisualBlocks((latest) => latest.filter((b) => b.block_id !== blockId));
  };

  const handleInsertObject = (
    afterVisIdx: number,
    kind: 'formula_block' | 'table' | 'figure',
  ) => {
    if (kind === 'figure') {
      pendingImgAfterRef.current = afterVisIdx;
      imgInputRef.current?.click();
      return;
    }
    const insertIdx = afterVisIdx + 1;
    const newBlk: DocBlock =
      kind === 'table'
        ? createStarterTableBlock(insertIdx)
        : createBlock({
            block_id: `eq-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 5)}`,
            page_index: 0,
            type: 'formula_block',
            reading_order: insertIdx,
            level: 1,
            bbox_mm: [20, 40, 180, 56],
            latex: '\\frac{a}{b}',
          });
    void commitVisualBlocks((latest) => insertBlockAfter(latest, visibleBlocks, afterVisIdx, newBlk));
  };

  const handleUploadInlineImage = async (file: File | undefined) => {
    if (!file) return;
    const afterIdx = pendingImgAfterRef.current;
    pendingImgAfterRef.current = null;
    const uploaded = await uploadDocumentAsset(file);
    if (!uploaded) return;
    if (useDocumentLayoutStore.getState().currentDoc?.doc_id !== currentDoc.doc_id) return;
    const insertAfter = afterIdx ?? visibleBlocks.length - 1;
    const newImgBlock = createBlock({
      block_id: `img-${Date.now().toString(36)}`,
      page_index: 0,
      type: 'figure',
      reading_order: insertAfter + 1,
      level: 1,
      bbox_mm: [25, 40, 25 + uploaded.width_mm, 40 + uploaded.height_mm],
      asset_name: uploaded.asset_name,
      image_render_mode: 'outline',
      placement: 'inline',
      image_align: 'center',
      image_width_mm: uploaded.width_mm,
      image_height_mm: uploaded.height_mm,
      chart: {
        chart_type: 'raster',
        title: '',
        x_label: '',
        y_label: '',
        categories: [],
        series: [],
        vector_polylines: [],
        vector_polygons: [],
        image_path: null,
        extra: {},
      },
    });
    const saved = await commitVisualBlocks((latest) =>
      insertBlockAfter(latest, visibleBlocks, insertAfter, newImgBlock),
    );
    if (!saved) return;
    pushToast(`已插入插图 ${uploaded.asset_name}（默认仅画轮廓）`, 'success');
  };

  const handleSaveMarkdown = async () => {
    const ok = await saveDocumentMarkdown(mdDraft);
    if (ok) {
      useMarkdownDraftStore.getState().applied(currentDoc.doc_id, mdDraft);
      pushToast('Markdown 修改已同步并重新排版', 'success');
    }
  };

  const effGlobalTableStyle: TableBorderStyle = config.table.draw_borders
    ? config.table.border_style
    : 'none';

  return (
    <section className="editor-pane" aria-label="Word 一体化文档编辑器">
      <div className="editor-topbar">
        <div className="row-gap" style={{ gap: 8, minWidth: 0, flexWrap: 'wrap', flex: '1 1 200px' }}>
          <div className="seg-group" role="tablist">
            <button
              type="button"
              className={`seg-btn ${editorSubMode === 'visual' ? 'active' : ''}`}
              onClick={() => setEditorSubMode('visual')}
            >
              <FileText size={12} /> 渲染模式
            </button>
            <button
              type="button"
              className={`seg-btn ${editorSubMode === 'markdown' ? 'active' : ''}`}
              onClick={() => {
                clearEditorScrollTarget();
                setEditorSubMode('markdown');
              }}
            >
              <Code2 size={12} /> Markdown 模式
            </button>
          </div>
          <span
            className="mono editor-doc-stats"
            style={{ fontSize: 12, color: 'var(--text-muted)' }}
            title={`整篇报告 · ${docStats.formulaCnt} 公式 · ${docStats.figCnt} 插图 · ${docStats.tblCnt} 表格 · ${savingDoc ? '保存中…' : '已同步'}`}
          >
            {docStats.formulaCnt}公式 · {docStats.figCnt}图 · {docStats.tblCnt}表 ·{' '}
            {savingDoc ? '保存中…' : '已同步'}
          </span>
        </div>

        <div className="row-gap" style={{ gap: 5 }}>
          <UndoButtons />
          {aiButton}
          <a
            className="btn btn-xs"
            href={restClient.getDocumentMarkdownDownloadUrl(currentDoc.doc_id)}
            download={`${currentDoc.source.filename}.md`}
          >
            <Download size={11} /> 导出 .md
          </a>
          <button
            type="button"
            className="nudge-btn"
            title="收起编辑器"
            onClick={() => setWorkspaceView('canvas')}
          >
            <X size={13} />
          </button>
        </div>
      </div>

      <div className="editor-subbar">
        {editorSubMode === 'visual' ? (
          <>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => handleInsertObject(visibleBlocks.length - 1, 'formula_block')}
            >
              <Sigma size={11} /> + 公式
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => handleInsertObject(visibleBlocks.length - 1, 'figure')}
            >
              <ImagePlus size={11} /> + 插图
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => handleInsertObject(visibleBlocks.length - 1, 'table')}
            >
              <Table2 size={11} /> + 表格
            </button>
            <input
              ref={imgInputRef}
              type="file"
              accept="image/*"
              style={{ display: 'none' }}
              onChange={(e) => {
                void handleUploadInlineImage(e.target.files?.[0]);
                e.target.value = '';
              }}
            />
            <span className="editor-divider" />
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => void applyGlobalImageStyle('major_outline')}
              title="全部图片设为仅主外轮廓（严格禁止内部密集划线）"
            >
              仅主外轮廓
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => void applyGlobalImageStyle('outline')}
              title="全部图片设为仅画轮廓"
            >
              图片轮廓
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => void applyGlobalImageStyle('hatch')}
              title="全部图片设为单向阴影"
            >
              <Sparkles size={11} /> 图片阴影
            </button>
            <label className="row-gap" style={{ gap: 4, fontSize: 12, color: 'var(--text-secondary)' }}>
              <span>表格风格:</span>
              <select
                className="doc-block-type-sel"
                value={effGlobalTableStyle}
                onChange={(e) => {
                  const st = e.target.value as TableBorderStyle;
                  updateConfig(
                    (p) => ({
                      ...p,
                      preset_id: null,
                      table: applyTableStylePreset(p.table, st),
                    }),
                    true,
                  );
                }}
              >
                {TABLE_STYLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
            {hiddenBlocks.length > 0 && (
              <label
                className="row-gap"
                style={{ fontSize: 12, color: 'var(--text-muted)', marginLeft: 'auto', cursor: 'pointer' }}
              >
                <input
                  type="checkbox"
                  checked={showHiddenMeta}
                  onChange={(e) => setShowHiddenMeta(e.target.checked)}
                />
                页眉/页脚({hiddenBlocks.length})
              </label>
            )}
          </>
        ) : (
          <>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              支持 `# 标题`、`(1)(2)(3)` 合并列表、`$$公式$$`、`![图](asset){'{mode=outline}'}`、`&lt;!-- hw:table style=compact --&gt;`
            </span>
            {draftOutdated && (
              <span role="status" style={{ fontSize: 12, color: 'var(--state-warn)' }}>
                开始修改 Markdown 之后，文稿在别处又改过；应用会用这里的内容盖掉那些修改。
              </span>
            )}
            {draftChanged && (
              <ConfirmButton
                className="btn btn-xs"
                style={{ marginLeft: 'auto' }}
                confirmLabel="确认放弃"
                disabled={savingDoc || aiApplying}
                onConfirm={() => writeDraft(markdown)}
              >
                放弃修改
              </ConfirmButton>
            )}
            <button
              type="button"
              className="btn btn-xs btn-primary"
              style={draftChanged ? undefined : { marginLeft: 'auto' }}
              disabled={savingDoc}
              onClick={() => void handleSaveMarkdown()}
            >
              <Save size={11} /> 应用 Markdown 并刷新画布
            </button>
          </>
        )}
      </div>

      {editorSubMode === 'visual' ? (
        <div
          ref={scrollContainerRef}
          className="editor-scroll"
          onClick={() => setSelectedObjectId(null)}
        >
          <div className="unified-doc-sheet">
            {segments.length === 0 ? (
              <UnifiedTextSegment
                docId={currentDoc.doc_id}
                blocks={[]}
                startVisIdx={0}
                endVisIdx={-1}
                selectedObjectId={selectedObjectId}
                flashLocateId={flashLocateId}
                onCommitTextRun={handleCommitTextRun}
                onInsertObjectAtEnd={handleInsertObject}
              />
            ) : (
              segments.map((seg) => {
                if (seg.kind === 'text_run') {
                  return (
                    <UnifiedTextSegment
                      key={seg.key}
                      docId={currentDoc.doc_id}
                      blocks={seg.blocks}
                      startVisIdx={seg.startVisIdx}
                      endVisIdx={seg.endVisIdx}
                      selectedObjectId={selectedObjectId}
                      flashLocateId={flashLocateId}
                      onCommitTextRun={handleCommitTextRun}
                      onInsertObjectAtEnd={handleInsertObject}
                    />
                  );
                }
                if (seg.kind === 'formula') {
                  return (
                    <InlineFormulaBlock
                      key={seg.key}
                      docId={currentDoc.doc_id}
                      block={seg.block}
                      selected={selectedObjectId === seg.block.block_id}
                      flashLocated={flashLocateId === seg.block.block_id}
                      onDelete={() => handleDeleteBlock(seg.block.block_id)}
                    />
                  );
                }
                if (seg.kind === 'figure') {
                  return (
                    <InlineFigureBlock
                      key={seg.key}
                      docId={currentDoc.doc_id}
                      block={seg.block}
                      selected={selectedObjectId === seg.block.block_id}
                      flashLocated={flashLocateId === seg.block.block_id}
                      defaultImageMode={config.chart.image_render_mode}
                      onPatch={patchDocumentBlock}
                      onDelete={() => handleDeleteBlock(seg.block.block_id)}
                    />
                  );
                }
                return (
                  <InlineTableBlock
                    key={seg.key}
                    block={seg.block}
                    selected={selectedObjectId === seg.block.block_id}
                    flashLocated={flashLocateId === seg.block.block_id}
                    globalTableStyle={effGlobalTableStyle}
                    globalTableWidthRatio={config.table.width_ratio}
                    globalTableAlign={config.table.align}
                    onPatch={patchDocumentBlock}
                    onDelete={() => handleDeleteBlock(seg.block.block_id)}
                  />
                );
              })
            )}
          </div>
        </div>
      ) : (
        <div className="editor-md-wrap">
          <textarea
            ref={mdTextareaRef}
            className="editor-md-textarea mono"
            value={mdDraft}
            readOnly={aiApplying}
            onChange={(e) => writeDraft(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                e.preventDefault();
                void handleSaveMarkdown();
              }
            }}
            spellCheck={false}
          />
        </div>
      )}
      {aiPanel}
    </section>
  );
};
