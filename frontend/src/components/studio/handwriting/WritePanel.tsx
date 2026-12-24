import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Eraser, Loader2, Undo2 } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { HandwritingCheck, HandwritingOutcome, HandwritingSession } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { toSvgPath, unflatten, type InkStroke } from '../../../utils/inkStroke';
import { errorText, waitForTask } from '../../../utils/waitForTask';
import { InkPad } from '../../common/InkPad';
import { Pager } from '../glyphs/Pager';
import { useSamples } from './useSamples';

const SIZE = 1000;
const PAGE_SIZE = 60;
/** Heights above the baseline, as in the font format */
const X_HEIGHT = 440;
const CAP_HEIGHT = 680;

const isHanzi = (ch: string) => /\p{Script=Han}/u.test(ch);
const isOdd = (c: HandwritingCheck) => c.problem !== null || c.recognized === false;

interface WritePanelProps {
  session: HandwritingSession;
  onSession: (session: HandwritingSession) => void;
  onBack: () => void;
}

export const WritePanel: React.FC<WritePanelProps> = ({ session, onSession, onBack }) => {
  const isOpen = useViewportStore((s) => s.activeModal === 'handwriting');
  const pushToast = useViewportStore((s) => s.pushToast);
  const { get, set, load, flush, written, checks, error } = useSamples(session);
  const { chars } = session;
  const inFont = useMemo(() => new Set(session.in_font), [session.in_font]);

  const [index, setIndex] = useState(() => Math.max(0, chars.findIndex((ch) => !written.has(ch) && !inFont.has(ch))));
  const [rep, setRep] = useState(0);
  const [page, setPage] = useState(Math.floor(index / PAGE_SIZE));
  const [showModel, setShowModel] = useState(false);
  const [model, setModel] = useState<{ char: string; strokes: InkStroke[] } | null>(null);
  const [extra, setExtra] = useState('');
  const [progress, setProgress] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<HandwritingOutcome | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);

  const char = chars[index];
  const samples = get(char);
  const strokes = samples?.[rep] ?? [];
  const locked = inFont.has(char);
  const check = checks[char]?.find(isOdd);
  const busy = progress !== null;

  useEffect(() => boxRef.current?.focus(), []);

  useEffect(() => {
    if (samples) return;
    load(char).catch((err: unknown) => pushToast(`读取「${char}」失败：${errorText(err)}`, 'error'));
  }, [char, samples, load, pushToast]);

  useEffect(() => {
    if (!isOpen) void flush();
  }, [isOpen, flush]);

  useEffect(() => {
    if (!showModel) return;
    let cancelled = false;
    restClient.getGlyphTemplate(char).then(
      (res) => !cancelled && setModel({ char, strokes: unflatten(res.strokes) }),
      () => !cancelled && setModel({ char, strokes: [] }),
    );
    return () => {
      cancelled = true;
    };
  }, [showModel, char]);

  const change = (next: InkStroke[]) => {
    if (!samples || locked || busy) return;
    set(char, samples.map((s, i) => (i === rep ? next : s)));
  };

  const goTo = (next: number) => {
    void flush();
    setIndex(next);
    setRep(0);
    setPage(Math.floor(next / PAGE_SIZE));
  };

  const todo = (i: number) => i !== index && !written.has(chars[i]) && !inFont.has(chars[i]);
  /** The next repetition, then the next character still to write, starting over at the end */
  const goOn = () => {
    if (strokes.length > 0 && rep + 1 < session.repeats) {
      setRep(rep + 1);
      return;
    }
    const order = chars.map((_, i) => (index + 1 + i) % chars.length);
    const next = order.find(todo);
    if (next === undefined) pushToast('列表里的字都写过了，可以生成字库', 'success');
    else goTo(next);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if ((e.target as HTMLElement).matches('input, button, select')) return;
    if (e.key === 'Enter' || e.key === ' ') goOn();
    else if (e.key === 'ArrowLeft' && index > 0) goTo(index - 1);
    else if (e.key === 'ArrowRight' && index + 1 < chars.length) goTo(index + 1);
    else if (e.key === 'Backspace' || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z'))
      change(strokes.slice(0, -1));
    else return;
    e.preventDefault();
    e.stopPropagation();
  };

  const addChars = async () => {
    try {
      onSession((await restClient.addHandwritingChars(session.session_id, extra)).session);
      setExtra('');
    } catch (err) {
      pushToast(errorText(err), 'error');
    }
  };

  const finish = async () => {
    setProgress('正在保存…');
    setOutcome(null);
    try {
      if (!(await flush())) throw new Error('还有字没有保存成功，请检查服务是否在运行');
      const { task_id } = await restClient.finishHandwriting(session.session_id);
      const result = await waitForTask<HandwritingOutcome>(task_id, (_, message) => setProgress(message));
      setOutcome(result);
      await useWriterStore.getState().fetchWriters();
      onSession((await restClient.getHandwriting(session.session_id)).session);
    } catch (err) {
      pushToast(`没有写入字库：${errorText(err)}`, 'error');
    } finally {
      setProgress(null);
    }
  };

  const toAdd = chars.filter((ch) => written.has(ch) && !inFont.has(ch)).length;
  const done = chars.filter((ch) => written.has(ch) || inFont.has(ch)).length;

  return (
    <div className="handwriting-write" ref={boxRef} tabIndex={-1} onKeyDown={onKeyDown}>
      <div className="handwriting-pad-side">
        <InkPad
          width={SIZE}
          height={SIZE}
          label={`写「${char}」`}
          strokes={strokes}
          disabled={locked || busy || !samples}
          onStroke={(s) => change([...strokes, s])}
        >
          {isHanzi(char) ? (
            <path className="ink-guide" d="M60 60H940V940H60ZM500 60V940M60 500H940" />
          ) : (
            <>
              <path className="ink-guide is-strong" d={`M0 ${session.baseline_y}H${SIZE}`} />
              <path
                className="ink-guide"
                d={`M0 ${session.baseline_y - X_HEIGHT}H${SIZE}M0 ${session.baseline_y - CAP_HEIGHT}H${SIZE}`}
              />
            </>
          )}
          {showModel && model?.char === char && (
            <path className="ink-model" d={model.strokes.map(toSvgPath).join('')} />
          )}
        </InkPad>
        <div className="ink-bar">
          <button type="button" className="btn btn-sm" aria-label="上一个字" disabled={index === 0} onClick={() => goTo(index - 1)}>
            <ChevronLeft size={14} />
          </button>
          <button type="button" className="btn btn-sm" disabled={locked || busy || strokes.length === 0} onClick={() => change(strokes.slice(0, -1))}>
            <Undo2 size={13} /> 撤销一笔
          </button>
          <button type="button" className="btn btn-sm" disabled={locked || busy || strokes.length === 0} onClick={() => change([])}>
            <Eraser size={13} /> 重写
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={goOn}>
            {strokes.length > 0 && rep + 1 < session.repeats ? '再写一遍' : '下一个'} <ChevronRight size={14} />
          </button>
        </div>
      </div>

      <div className="handwriting-info">
        <div className="handwriting-prompt">
          <b>{char}</b>
          <div>
            <p>
              已写 {done} / {chars.length} 字
            </p>
            {session.repeats > 1 && (
              <div className="seg-group" role="group" aria-label="第几遍">
                {Array.from({ length: session.repeats }, (_, i) => (
                  <button
                    key={i}
                    type="button"
                    className={`seg-btn ${i === rep ? 'active' : ''}`}
                    aria-pressed={i === rep}
                    onClick={() => setRep(i)}
                  >
                    第 {i + 1} 遍{samples?.[i]?.length ? ' ✓' : ''}
                  </button>
                ))}
              </div>
            )}
            <label className="handwriting-model">
              <input type="checkbox" checked={showModel} onChange={(e) => setShowModel(e.target.checked)} /> 垫一层标准笔顺
            </label>
            {showModel && model?.char === char && model.strokes.length === 0 && (
              <p className="supplement-note">这个字没有标准笔顺。</p>
            )}
          </div>
        </div>

        <p className="handwriting-status" role="status">
          {error
            ? `没有保存成功，继续写或写入字库时会再试：${error}`
            : locked
              ? '这个字已在字库里。要修改请用「查看与微调字形」。'
              : check
                ? check.problem ?? '识字检查没认出这个字，建议看一眼是否写错；确认无误可以保留。'
                : '写完按回车或点「下一个」。每个字自动保存。'}
        </p>

        <div className="handwriting-strip">
          {chars.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((ch, i) => {
            const state = inFont.has(ch)
              ? 'in-font'
              : checks[ch]?.some(isOdd)
                ? 'odd'
                : written.has(ch)
                  ? 'written'
                  : 'empty';
            return (
              <button
                key={ch}
                type="button"
                className={`is-${state} ${ch === char ? 'active' : ''}`}
                aria-label={`${ch}，${STATE_LABELS[state]}`}
                aria-current={ch === char}
                title={STATE_LABELS[state]}
                onClick={() => goTo(page * PAGE_SIZE + i)}
              >
                {ch}
              </button>
            );
          })}
        </div>
        <Pager page={page} pageSize={PAGE_SIZE} total={chars.length} onPage={setPage} />

        <div className="ink-bar">
          <input
            type="text"
            value={extra}
            aria-label="再加几个字"
            placeholder="再加几个字"
            onChange={(e) => setExtra(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && extra.trim() && void addChars()}
          />
          <button type="button" className="btn btn-sm" disabled={!extra.trim() || busy} onClick={() => void addChars()}>
            加入列表
          </button>
        </div>

        {outcome && <Outcome outcome={outcome} />}

        <div className="ink-bar">
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void flush().then(onBack)}>
            返回
          </button>
          <button type="button" className="btn btn-sm btn-primary" disabled={busy || toAdd === 0} onClick={() => void finish()}>
            {busy && <Loader2 size={13} className="spin" />}
            {busy ? progress : toAdd === 0 ? '没有新写的字' : session.writer_id ? `把 ${toAdd} 字写入「${session.writer_name}」` : `用 ${toAdd} 字生成字库`}
          </button>
        </div>
        <p className="supplement-note">不必一次写完：可以先生成字库使用，以后接着写，再加进去。</p>
      </div>
    </div>
  );
};

const STATE_LABELS = {
  'in-font': '已在字库里',
  odd: '写过，建议检查',
  written: '写过，还没写入字库',
  empty: '没写',
};

const Outcome: React.FC<{ outcome: HandwritingOutcome }> = ({ outcome }) => {
  const failed = outcome.chars.filter((c) => c.status !== 'added' && c.status !== 'exists');
  return (
    <div className="supplement-result" role="status">
      <b>
        {outcome.added > 0
          ? `${outcome.created_writer ? '已生成字库' : '已写入'}「${outcome.writer_name}」，加入 ${outcome.added} 字`
          : '没有加入新字，字库没有改动'}
      </b>
      {failed.length > 0 && (
        <p>
          需要重写：
          {failed.map((c) => `${c.char}${c.detail ? `（${c.detail}）` : ''}`).join('、')}
        </p>
      )}
      {outcome.added > 0 && !outcome.created_writer && <p className="supplement-note">要撤销，可在「补写」窗口恢复到加入之前。</p>}
    </div>
  );
};
