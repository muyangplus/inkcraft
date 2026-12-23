import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowDown, ArrowUp, Check, Crosshair, FlipHorizontal2, Loader2, Move, PenLine, PenTool, Plus, Redo2,
  RotateCcw, RotateCw, Trash2, Undo2, X, ZoomIn, ZoomOut,
} from 'lucide-react';
import { ApiError, restClient } from '../../../api/restClient';
import type { GlyphVariantInfo } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { errorText } from '../../../utils/waitForTask';
import { ConfirmButton } from '../../common/ConfirmButton';
import { GlyphPreview } from '../../common/GlyphPreview';
import { chosenStrokes, EditorCanvas, type Selection, type Tool } from './EditorCanvas';
import {
  boxOf, countPoints, deletePoint, deleteStroke, fitInto, fromFlat, insertPoint, mapStrokes, MAX_POINTS,
  MAX_POINTS_PER_STROKE, MAX_STROKES, movePoint, moveStrokes, reorderStroke, reverseStroke, rotateAround,
  sameStrokes, scaleAround, toFlat, type Strokes,
} from './geometry';
import { useHistory } from './useHistory';
import { WritingPreview } from './WritingPreview';

const TOOLS: Array<{ id: Tool; label: string; icon: typeof Move; hint: string }> = [
  { id: 'move', label: '移动', icon: Move, hint: '点一笔选中，拖动即移动；拖四角缩放，拖圆点旋转' },
  { id: 'points', label: '调点', icon: Crosshair, hint: '先点一笔，再拖它的点；双击笔画加点，Delete 删点' },
  { id: 'draw', label: '加笔', icon: PenTool, hint: '在格子里按住画出新的一笔，会排在最后' },
];

const NONE: Selection = { stroke: null, point: null };
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

type Leaving = { to: 'close' | 'list' } | { to: 'variant'; variant: GlyphVariantInfo };

export const GlyphEditorModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'glyph-editor');
  const target = useViewportStore((s) => s.glyphEditorTarget);
  const openModal = useViewportStore((s) => s.openModal);
  const openGlyphInspector = useViewportStore((s) => s.openGlyphInspector);
  const openGlyphEditor = useViewportStore((s) => s.openGlyphEditor);
  const pushToast = useViewportStore((s) => s.pushToast);
  const writers = useWriterStore((s) => s.writers);
  const fontSize = useDocumentLayoutStore((s) => s.config.text.font_size_mm);

  const writerId = target?.writerId ?? null;
  const char = target?.char ?? '';
  const writer = writers.find((w) => w.writer_id === writerId);
  const isDemo = (writer?.builder ?? '').includes('generate_demo_writers');

  const [variants, setVariants] = useState<GlyphVariantInfo[]>([]);
  const [current, setCurrent] = useState<GlyphVariantInfo | null>(null);
  const [saved, setSaved] = useState<Strokes>([]);
  const { present: strokes, commit, undo, redo, reset, canUndo, canRedo } = useHistory<Strokes>([]);
  const [selection, setSelection] = useState<Selection>(NONE);
  const [tool, setTool] = useState<Tool>('move');
  const [reach, setReach] = useState(150);
  const [showOrder, setShowOrder] = useState(true);
  const [showUnder, setShowUnder] = useState(true);
  const [showTemplate, setShowTemplate] = useState(false);
  const [template, setTemplate] = useState<Strokes | null>(null);
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState<Leaving | null>(null);
  const [conflict, setConflict] = useState(false);
  const [unreadable, setUnreadable] = useState(false);

  const dirty = current !== null && !sameStrokes(strokes, saved);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const currentRef = useRef(current);
  currentRef.current = current;
  const boxRef = useRef<HTMLDivElement>(null);

  const load = useCallback(
    (variant: GlyphVariantInfo) => {
      const loaded = fromFlat(variant.strokes);
      setCurrent(variant);
      setSaved(loaded);
      reset(loaded);
      setSelection(NONE);
      setConflict(false);
      setUnreadable(false);
      setLeaving(null);
    },
    [reset],
  );

  const refetch = useCallback(async (): Promise<GlyphVariantInfo[]> => {
    if (!writerId || !char) return [];
    const res = await restClient.getWriterGlyph(writerId, char, true);
    setVariants(res.variants);
    return res.variants;
  }, [writerId, char]);

  // Opening: load the asked variant, unless a draft of it is still here
  useEffect(() => {
    if (!isOpen || !target) return;
    let cancelled = false;
    refetch().then(
      (list) => {
        if (cancelled) return;
        const wanted = list.find((v) => v.variant_no === target.variantNo) ?? list[0];
        const draft = currentRef.current;
        if (dirtyRef.current && draft && draft.variant_id === wanted?.variant_id) return;
        if (wanted) load(wanted);
        else setCurrent(null);
      },
      (err) => !cancelled && pushToast(`读取字形失败：${errorText(err)}`, 'error'),
    );
    return () => {
      cancelled = true;
    };
  }, [isOpen, target, refetch, load, pushToast]);

  // `writers` changes whenever the glyphs of a font did, here or in another window
  useEffect(() => {
    if (!isOpen || dirtyRef.current) return;
    let cancelled = false;
    refetch().then(
      (list) => {
        const shown = currentRef.current;
        const now = list.find((v) => v.variant_id === shown?.variant_id);
        if (!cancelled && !dirtyRef.current && now && shown && now.revision !== shown.revision) load(now);
      },
      () => undefined, // the next save tells
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [writers]);

  useEffect(() => {
    if (!isOpen || !showTemplate || !char) return;
    let cancelled = false;
    setTemplate(null);
    restClient.getGlyphTemplate(char).then(
      (res) => !cancelled && setTemplate(fromFlat(res.strokes)),
      (err) => !cancelled && pushToast(`读取标准笔顺失败：${errorText(err)}`, 'error'),
    );
    return () => {
      cancelled = true;
    };
  }, [isOpen, showTemplate, char, pushToast]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // Another dialog (such as changing the paper) took over: the draft stays until this one is opened again
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !isOpen && dirtyRef.current) {
      pushToast(`「${char}」有未保存的修改，已暂时保留，重新打开这个字的微调即可继续`, 'warn');
    }
    wasOpen.current = isOpen;
    if (isOpen) boxRef.current?.focus();
  }, [isOpen, char, pushToast]);

  const leave = (where: Leaving) => {
    if (where.to === 'variant') {
      load(where.variant);
      return;
    }
    if (current) load(current); // drops the draft
    dirtyRef.current = false;
    if (where.to === 'list') openGlyphInspector(char);
    else openModal(null);
  };
  const askToLeave = (where: Leaving) => {
    if (busy) return;
    if (dirty) setLeaving(where);
    else leave(where);
  };

  const editable = !isDemo && !busy && current !== null;
  const chosen = chosenStrokes(strokes, selection.stroke);
  const one = typeof selection.stroke === 'number' ? selection.stroke : null;

  const change = (next: Strokes | null, merge = false) => {
    if (!editable) return;
    if (!next) {
      pushToast('再改就超出字框了', 'warn');
      return;
    }
    commit(next, merge);
    setLeaving(null);
  };

  const transform = (fn: (cx: number, cy: number) => Parameters<typeof mapStrokes>[2]) => {
    const box = boxOf(strokes.filter((_, i) => chosen.has(i)));
    if (box) change(mapStrokes(strokes, chosen, fn((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)));
  };

  const nudge = (dx: number, dy: number, merge: boolean) => {
    if (one !== null && selection.point !== null) {
      change(movePoint(strokes, one, selection.point, dx, dy, reach), merge);
    } else if (selection.stroke !== null) {
      change(moveStrokes(strokes, chosen, dx, dy), merge);
    }
  };

  const remove = () => {
    if (one === null || !editable) return;
    if (selection.point !== null) {
      const next = deletePoint(strokes, one, selection.point);
      change(next);
      setSelection({ stroke: next.length === strokes.length ? one : null, point: null });
    } else {
      change(deleteStroke(strokes, one));
      setSelection(NONE);
    }
  };

  const travel = (step: 'undo' | 'redo') => {
    if (!editable) return;
    setSelection(NONE); // it may point at strokes that are not there then
    if (step === 'undo') undo();
    else redo();
  };

  const onKeyDown = (e: KeyboardEvent) => {
    // The E-STOP listener runs first and lets nothing through while the machine moves
    if (e.key === 'Escape') {
      e.preventDefault();
      if (leaving) setLeaving(null);
      else askToLeave({ to: 'close' });
      return;
    }
    const field = e.target instanceof HTMLInputElement && e.target.type !== 'checkbox' ? e.target : null;
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      const key = e.key.toLowerCase();
      if (key === 'z' || key === 'y') {
        e.preventDefault();
        travel(key === 'y' || e.shiftKey ? 'redo' : 'undo');
      }
      return;
    }
    if (e.altKey || field) return;
    const arrow = ARROWS[e.key];
    if (arrow) {
      e.preventDefault();
      const step = e.shiftKey ? 10 : 1;
      nudge(arrow[0] * step, arrow[1] * step, e.repeat);
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      remove();
    }
  };
  const onKeyDownRef = useRef(onKeyDown);
  onKeyDownRef.current = onKeyDown;
  useEffect(() => {
    if (!isOpen) return;
    const listener = (e: KeyboardEvent) => onKeyDownRef.current(e);
    window.addEventListener('keydown', listener);
    return () => window.removeEventListener('keydown', listener);
  }, [isOpen]);

  const save = async (revision: string) => {
    if (!current || !writerId) return;
    setBusy(true);
    try {
      const res = await restClient.saveGlyphVariant(writerId, current.variant_id, {
        strokes: toFlat(strokes),
        base_revision: revision,
      });
      load(res.variant);
      setVariants((list) => list.map((v) => (v.variant_id === res.variant.variant_id ? res.variant : v)));
      setUnreadable(res.recognized === false);
      pushToast(`已保存「${char}」的这个异形，其他字形没有改动`, 'success');
    } catch (err) {
      if (err instanceof ApiError && err.code === 'GLYPH_CONFLICT') setConflict(true);
      else pushToast(`没有保存，字库没有改动：${errorText(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  /** After a conflict: take the other version, or save over it. */
  const resolve = async (keepMine: boolean) => {
    try {
      const now = (await refetch()).find((v) => v.variant_id === current?.variant_id);
      if (!now) {
        pushToast('这个异形已不在字库里，可能刚被恢复或替换', 'error');
      } else if (keepMine) {
        setConflict(false);
        await save(now.revision);
      } else {
        load(now);
      }
    } catch (err) {
      pushToast(`读取字形失败：${errorText(err)}`, 'error');
    }
  };

  const restore = async () => {
    if (!current || !writerId) return;
    setBusy(true);
    try {
      const res = await restClient.restoreGlyphVariant(writerId, current.variant_id, current.revision);
      load(res.variant);
      setVariants((list) => list.map((v) => (v.variant_id === res.variant.variant_id ? res.variant : v)));
      pushToast(`「${char}」的这个异形已恢复到第一次修改前`, 'success');
    } catch (err) {
      if (err instanceof ApiError && err.code === 'GLYPH_CONFLICT') setConflict(true);
      else pushToast(`恢复失败：${errorText(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const makeCopy = async () => {
    if (!writerId || !current) return;
    setBusy(true);
    try {
      const copy = await restClient.makeEditableCopy(writerId);
      await useWriterStore.getState().selectWriter(copy.writer_id);
      await useWriterStore.getState().fetchWriters();
      openGlyphEditor({ writerId: copy.writer_id, char, variantNo: current.variant_no });
      pushToast(`已切换到「${copy.writer_name}」，演示字库没有改动`, 'success');
    } catch (err) {
      pushToast(`另存失败：${errorText(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  if (!isOpen || !target) return null;

  const points = countPoints(strokes);
  const problem =
    strokes.length === 0
      ? '字形是空的，至少要有一笔才能保存'
      : strokes.length > Math.max(MAX_STROKES, saved.length)
        ? `最多 ${MAX_STROKES} 笔`
        : points > Math.max(MAX_POINTS, countPoints(saved))
          ? `最多 ${MAX_POINTS} 个点，请删掉一些`
          : strokes.some((s) => s.length > Math.max(MAX_POINTS_PER_STROKE, ...saved.map((o) => o.length)))
            ? `每笔最多 ${MAX_POINTS_PER_STROKE} 个点`
            : null;
  const savedBox = boxOf(saved);
  const hasSelection = selection.stroke !== null && chosen.size > 0;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="微调字形"
      onPointerDown={(e) => e.target === e.currentTarget && askToLeave({ to: 'close' })}
    >
      <div className="modal-box glyph-editor" ref={boxRef} tabIndex={-1}>
        <div className="modal-head">
          <div className="modal-title">
            <PenLine size={15} />
            微调「{char}」 · {writer?.writer_name ?? '字库'}
          </div>
          <div className="row-gap">
            <button type="button" className="btn btn-sm" onClick={() => askToLeave({ to: 'list' })}>
              返回字形
            </button>
            <button type="button" className="btn btn-sm" onClick={() => askToLeave({ to: 'close' })}>
              <X size={13} /> 关闭
            </button>
          </div>
        </div>

        <div className="modal-body">
          {isDemo && (
            <div className="autofill-notice">
              <span>这是内置演示字库，不能直接修改。另存一份后可以随意改，补写和自动补字也用这一份。</span>
              <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void makeCopy()}>
                另存一份再改
              </button>
            </div>
          )}

          <div className="glyph-editor-variants" role="group" aria-label="选择异形">
            {variants.map((v) => (
              <button
                key={v.variant_id}
                type="button"
                className={`autofill-glyph ${v.variant_id === current?.variant_id ? 'is-current' : ''}`}
                aria-pressed={v.variant_id === current?.variant_id}
                onClick={() => v.variant_id !== current?.variant_id && askToLeave({ to: 'variant', variant: v })}
              >
                <GlyphPreview char={char} strokes={v.strokes} size={44} />
                <span>
                  异形 {v.variant_no + 1}
                  {v.edited && ' · 已微调'}
                </span>
              </button>
            ))}
          </div>

          {current && (
            <div className="glyph-editor-main">
              <div className="glyph-editor-left">
                <div className="row-between glyph-editor-bar">
                  <div className="seg-group">
                    {TOOLS.map(({ id, label, icon: Icon }) => (
                      <button
                        key={id}
                        type="button"
                        className={`seg-btn ${tool === id ? 'active' : ''}`}
                        aria-pressed={tool === id}
                        disabled={isDemo}
                        onClick={() => {
                          setTool(id);
                          setSelection((s) => ({ stroke: id === 'move' ? s.stroke : one, point: null }));
                        }}
                      >
                        <Icon size={13} /> {label}
                      </button>
                    ))}
                  </div>
                  <div className="row-gap">
                    <button type="button" className="btn btn-sm" aria-label="撤销" title="撤销（Ctrl+Z）" disabled={!canUndo || busy} onClick={() => travel('undo')}>
                      <Undo2 size={13} />
                    </button>
                    <button type="button" className="btn btn-sm" aria-label="重做" title="重做（Ctrl+Shift+Z）" disabled={!canRedo || busy} onClick={() => travel('redo')}>
                      <Redo2 size={13} />
                    </button>
                  </div>
                </div>
                <EditorCanvas
                  key={current.variant_id}
                  char={char}
                  strokes={strokes}
                  under={showUnder && dirty ? saved : null}
                  template={showTemplate && template && savedBox ? fitInto(template, savedBox) : null}
                  baselineY={writer?.baseline_y ?? 800}
                  tool={tool}
                  selection={selection}
                  reach={reach}
                  showOrder={showOrder}
                  onSelect={setSelection}
                  onChange={change}
                />
                <p className="supplement-note">{TOOLS.find((t) => t.id === tool)?.hint}</p>
              </div>

              <div className="glyph-editor-side">
                <div className="glyph-editor-tools" role="group" aria-label="修改选中的部分">
                  <button
                    type="button"
                    className={`btn btn-sm ${selection.stroke === 'all' ? 'is-on' : ''}`}
                    aria-pressed={selection.stroke === 'all'}
                    onClick={() => {
                      setTool('move');
                      setSelection(selection.stroke === 'all' ? NONE : { stroke: 'all', point: null });
                    }}
                  >
                    选整字
                  </button>
                  <button type="button" className="btn btn-sm" aria-label="放大" title="放大 5%" disabled={!hasSelection || !editable} onClick={() => transform((x, y) => scaleAround(x, y, 1.05))}>
                    <ZoomIn size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" aria-label="缩小" title="缩小 5%" disabled={!hasSelection || !editable} onClick={() => transform((x, y) => scaleAround(x, y, 1 / 1.05))}>
                    <ZoomOut size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" aria-label="逆时针转" title="逆时针转 2°" disabled={!hasSelection || !editable} onClick={() => transform((x, y) => rotateAround(x, y, -Math.PI / 90))}>
                    <RotateCcw size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" aria-label="顺时针转" title="顺时针转 2°" disabled={!hasSelection || !editable} onClick={() => transform((x, y) => rotateAround(x, y, Math.PI / 90))}>
                    <RotateCw size={13} />
                  </button>
                  {tool === 'points' && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={one === null || selection.point === null || !editable}
                      title="在选中的点旁边加一个点"
                      onClick={() => {
                        if (one === null || selection.point === null) return;
                        const segment = Math.min(selection.point, strokes[one].length - 2);
                        change(insertPoint(strokes, one, segment));
                        setSelection({ stroke: one, point: segment + 1 });
                      }}
                    >
                      <Plus size={13} /> 加点
                    </button>
                  )}
                  <button type="button" className="btn btn-sm" title="删除（Delete）" disabled={one === null || !editable} onClick={remove}>
                    <Trash2 size={13} /> {selection.point !== null ? '删点' : '删笔'}
                  </button>
                </div>

                <label className="glyph-editor-reach">
                  <span>拖点时带动附近</span>
                  <input type="range" min={0} max={500} step={10} value={reach} onChange={(e) => setReach(Number(e.target.value))} />
                  <span className="mono">{reach === 0 ? '只动一点' : reach}</span>
                </label>

                <div className="autofill-label">笔顺（{strokes.length} 笔，{points} 点）</div>
                <ol className="glyph-editor-strokes">
                  {strokes.map((s, i) => (
                    <li key={i} className={chosen.has(i) ? 'is-chosen' : ''}>
                      <button type="button" className="ge-pick" aria-pressed={one === i} onClick={() => setSelection({ stroke: i, point: null })}>
                        <GlyphPreview char={`第 ${i + 1} 笔`} strokes={toFlat([s])} size={24} />第 {i + 1} 笔
                      </button>
                      <button type="button" className="btn btn-xs" aria-label={`第 ${i + 1} 笔提前`} title="提前一笔" disabled={i === 0 || !editable} onClick={() => {
                        change(reorderStroke(strokes, i, i - 1));
                        setSelection({ stroke: i - 1, point: null });
                      }}>
                        <ArrowUp size={12} />
                      </button>
                      <button type="button" className="btn btn-xs" aria-label={`第 ${i + 1} 笔推后`} title="推后一笔" disabled={i === strokes.length - 1 || !editable} onClick={() => {
                        change(reorderStroke(strokes, i, i + 1));
                        setSelection({ stroke: i + 1, point: null });
                      }}>
                        <ArrowDown size={12} />
                      </button>
                      <button type="button" className="btn btn-xs" aria-label={`第 ${i + 1} 笔反向`} title="从另一头起笔" disabled={!editable} onClick={() => {
                        change(reverseStroke(strokes, i));
                        setSelection({ stroke: i, point: null });
                      }}>
                        <FlipHorizontal2 size={12} />
                      </button>
                    </li>
                  ))}
                </ol>

                <div className="glyph-editor-shows">
                  <label className="row-gap">
                    <input type="checkbox" checked={showOrder} onChange={(e) => setShowOrder(e.target.checked)} />
                    笔顺编号和方向
                  </label>
                  <label className="row-gap">
                    <input type="checkbox" checked={showUnder} onChange={(e) => setShowUnder(e.target.checked)} />
                    垫上次保存的样子
                  </label>
                  <label className="row-gap">
                    <input type="checkbox" checked={showTemplate} onChange={(e) => setShowTemplate(e.target.checked)} />
                    垫标准笔顺
                    {showTemplate && template?.length === 0 && <span className="supplement-note">（没有这个字的）</span>}
                  </label>
                </div>
                <WritingPreview char={char} strokes={strokes} sizeMm={Math.max(2, fontSize)} />
              </div>
            </div>
          )}
          {!current && <p className="supplement-note">字库里没有「{char}」。</p>}
        </div>

        {current && !isDemo && (
          <div className="glyph-editor-foot">
            {conflict ? (
              <>
                <span role="alert">这个异形刚在别处改过，你的修改还没有保存。</span>
                <div className="row-gap">
                  <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void resolve(false)}>
                    载入那边的版本，放弃我的
                  </button>
                  <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void resolve(true)}>
                    用我的覆盖
                  </button>
                </div>
              </>
            ) : leaving ? (
              <>
                <span role="alert">有未保存的修改。</span>
                <div className="row-gap">
                  <button type="button" className="btn btn-sm" onClick={() => setLeaving(null)}>
                    继续编辑
                  </button>
                  <button type="button" className="btn btn-sm btn-danger-outline" onClick={() => leave(leaving)}>
                    放弃修改
                  </button>
                </div>
              </>
            ) : (
              <>
                <span role="status">
                  {problem ??
                    (dirty
                      ? '有未保存的修改'
                      : unreadable
                        ? '已保存。识字检查认不出这个字，请确认字形是否正确。'
                        : '只会改动这一个异形')}
                </span>
                <div className="row-gap">
                  {current.edited && (
                    <ConfirmButton
                      className="btn btn-sm"
                      disabled={busy}
                      confirmLabel="再点一次，恢复原样"
                      onConfirm={() => void restore()}
                    >
                      <Undo2 size={13} /> 恢复到第一次修改前
                    </ConfirmButton>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!dirty || problem !== null || busy}
                    onClick={() => void save(current.revision)}
                  >
                    {busy ? <Loader2 size={13} className="spin" /> : <Check size={13} />} 保存
                  </button>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
