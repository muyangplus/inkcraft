import React, { useEffect, useRef, useState } from 'react';
import { PenLine, Settings, Square, Undo2, X } from 'lucide-react';
import type { AiAction } from '../../api/types';
import { lastUndoOf, recipientOf, useAiWritingStore, type AiRun } from '../../stores/useAiWritingStore';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useMarkdownDraftStore } from '../../stores/useMarkdownDraftStore';
import { useViewportStore } from '../../stores/useViewportStore';
import {
  CONTINUE_CONTEXT_CHARS,
  continueAt,
  insertParagraphs,
  relocate,
  replaceRange,
  titleOf,
  type TextRange,
} from '../../utils/aiEdit';
import { ConfirmButton } from '../common/ConfirmButton';

// The server has the same limits; these only say so earlier
const MAX_TEXT_CHARS = 20_000;
const MAX_INSTRUCTION_CHARS = 2_000;

const ACTIONS: Array<{ id: AiAction; label: string; hint: string }> = [
  { id: 'draft', label: '起草', hint: '写清楚要写什么，如「一份 300 字的单摆实验小结，含周期公式」' },
  { id: 'rewrite', label: '改写', hint: '可选：想要的语气或角度' },
  { id: 'polish', label: '润色', hint: '可选：如「更正式一些」' },
  { id: 'expand', label: '扩写', hint: '可选：想补充哪方面' },
  { id: 'shorten', label: '缩写', hint: '可选：目标字数或要保留的重点' },
  { id: 'continue', label: '续写', hint: '可选：接下来写什么' },
  { id: 'proofread', label: '改错别字', hint: '可选：如「保留方言用词」' },
  { id: 'custom', label: '自定义', hint: '写清楚要怎么处理这段文字，如「改成第一人称」' },
];
const NEEDS_INSTRUCTION: AiAction[] = ['draft', 'custom'];

interface AiWritingPanelProps {
  draft: string;
  onDraftChange: (draft: string) => void;
  /** Last selection in the Markdown text; null if there is none yet. */
  selection: TextRange | null;
}

function statusOf(run: AiRun): string {
  const count = `${run.text.length} 字`;
  switch (run.phase) {
    case 'running':
      return run.text ? `正在写… ${count}` : run.thinking ? '模型正在思考…' : '已发送，等待回复…';
    case 'stopped':
      return run.text ? `已停止，内容不完整（${count}）` : '已停止';
    case 'error':
      return `${run.error?.message ?? '生成失败'}${run.text ? `；已收到 ${count}，内容不完整` : ''}`;
    case 'done':
      if (run.reason === 'truncated') return `达到长度上限，结尾被截断（${count}）；可在设置里调大最长输出`;
      if (run.reason === 'filtered') return `服务商中途停止了输出，内容可能不完整（${count}）`;
      return `已完成，${count}`;
  }
}

export const AiWritingPanel: React.FC<AiWritingPanelProps> = ({ draft, onDraftChange, selection }) => {
  const { settings, settingsError, run, applying, undo } = useAiWritingStore();
  const { setPanelOpen, generate, stop, discard, apply, undoLast } = useAiWritingStore.getState();
  const docId = useDocumentLayoutStore((s) => s.currentDoc?.doc_id ?? null);
  const docSha = useDocumentLayoutStore((s) => s.currentDoc?.source.sha256);
  const markdown = useDocumentLayoutStore((s) => s.markdown);
  const savingDoc = useDocumentLayoutStore((s) => s.savingDoc);
  const createTextDocument = useDocumentLayoutStore((s) => s.createTextDocument);
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);

  const [chosen, setAction] = useState<AiAction>('draft');
  const [instruction, setInstruction] = useState('');
  const [creating, setCreating] = useState(false);
  const instructionRef = useRef<HTMLTextAreaElement>(null);
  const resultRef = useRef<HTMLPreElement>(null);

  const ready = settings?.ready ?? false;
  const action = docId ? chosen : 'draft';
  const running = run?.phase === 'running';
  const busy = savingDoc || applying || creating;

  useEffect(() => {
    if (ready) instructionRef.current?.focus();
  }, [ready]);

  // Follow the text while it is written, unless the user scrolled up to read
  const followRef = useRef(true);
  useEffect(() => {
    const el = resultRef.current;
    if (el && followRef.current) el.scrollTop = el.scrollHeight;
  }, [run?.text]);

  // An edit can leave the remembered selection beyond the end
  const picked =
    selection && selection.end <= draft.length && draft.slice(selection.start, selection.end).trim()
      ? selection
      : null;
  const cursor = Math.min(selection?.end ?? draft.length, draft.length);
  let source: TextRange = picked ?? { start: 0, end: draft.length };
  let scope = picked ? `选中的 ${picked.end - picked.start} 字` : `全文 ${draft.length} 字`;
  if (action === 'draft') {
    source = { start: cursor, end: cursor };
    scope = '只有你写的要求，不含文稿';
  } else if (action === 'continue' && !picked) {
    source = { start: Math.max(0, cursor - CONTINUE_CONTEXT_CHARS), end: cursor };
    scope = `光标前的 ${source.end - source.start} 字`;
  }
  const text = draft.slice(source.start, source.end);

  let obstacle: string | null = null;
  if (NEEDS_INSTRUCTION.includes(action) && !instruction.trim()) obstacle = '请先写下要求';
  else if (action !== 'draft' && !text.trim()) obstacle = '没有可处理的文字';
  else if (text.length > MAX_TEXT_CHARS) obstacle = `一次最多 ${MAX_TEXT_CHARS} 字，请选中一部分`;
  const canStart = ready && !running && !busy && !obstacle;

  const start = () => {
    if (!canStart) return;
    followRef.current = true;
    void generate(action, { docId, source: draft, ...source }, text, instruction.trim());
  };

  // Where the result belongs now; the text may have been edited or changed since
  const sameDoc = run !== null && run.target.docId === docId && docId !== null;
  const place = run && sameDoc ? relocate(run.target, draft) : null;
  const finished = run !== null && !running && run.text.trim() !== '';
  const canReplace = finished && run.action !== 'draft' && run.action !== 'continue';

  const applyText = async (next: string, done: string) => {
    onDraftChange(next);
    if (await apply(next, draft)) {
      if (docId) useMarkdownDraftStore.getState().applied(docId, next);
      pushToast(`${done}，可在 AI 写作面板撤销`, 'success');
    } else onDraftChange(draft);
  };
  const insert = () => {
    if (!run) return;
    const at = place?.end ?? cursor;
    const next =
      run.action === 'continue' && place
        ? continueAt(draft, at, run.text)
        : insertParagraphs(draft, at, run.text);
    void applyText(next, '已插入');
  };
  const replace = () => {
    if (run && place) void applyText(replaceRange(draft, place, run.text), '已替换');
  };
  const saveAsNew = async () => {
    if (!run) return;
    setCreating(true);
    try {
      await createTextDocument(titleOf(run.text), run.text.trim());
      // It reports a failure itself; the text must not be lost then
      if (useDocumentLayoutStore.getState().currentDoc?.doc_id !== docId) discard();
    } finally {
      setCreating(false);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(run?.text ?? '');
      pushToast('已复制', 'success');
    } catch {
      pushToast('浏览器不允许复制，请在结果里手动选中', 'warn');
    }
  };

  const lastUndo = lastUndoOf(undo, docId);
  const editedSince = lastUndo && (lastUndo.sha256 !== docSha || draft !== markdown);
  const undoNow = async () => {
    const before = await undoLast();
    if (before === null) return;
    onDraftChange(before);
    pushToast('已撤销，文稿恢复到使用 AI 之前', 'success');
  };

  return (
    <section className="ai-panel" aria-label="AI 写作">
      <div className="ai-head">
        <span className="update-label">
          <PenLine size={13} /> AI 写作
        </span>
        <span className="ai-recipient" title={settings?.request_url ?? undefined}>
          {ready && settings && `发送给：${recipientOf(settings)}（${settings.model}）`}
        </span>
        {lastUndo &&
          (editedSince ? (
            <ConfirmButton
              className="btn btn-xs"
              confirmLabel="连同之后的修改一起撤销"
              disabled={busy || running}
              title="插入或替换之后文稿又有改动，撤销会一并放弃这些改动"
              onConfirm={() => void undoNow()}
            >
              <Undo2 size={11} /> 撤销上次应用
            </ConfirmButton>
          ) : (
            <button
              type="button"
              className="btn btn-xs"
              disabled={busy || running}
              onClick={() => void undoNow()}
            >
              <Undo2 size={11} /> 撤销上次应用
            </button>
          ))}
        <button type="button" className="btn btn-xs" onClick={() => openModal('ai-settings')}>
          <Settings size={11} /> 设置
        </button>
        <button
          type="button"
          className="nudge-btn"
          title="关闭 AI 写作（Alt+A）"
          aria-label="关闭 AI 写作"
          onClick={() => setPanelOpen(false)}
        >
          <X size={13} />
        </button>
      </div>

      {!ready ? (
        <div className="ai-setup">
          <div className={`update-hint ${settingsError ? 'is-error' : ''}`} role="status">
            {settingsError ??
              (settings
                ? '还没有启用。请先选择服务商，填写模型名和密钥，并确认内容会发送给它。'
                : '正在读取设置…')}
          </div>
          {settings && !settingsError && (
            <button type="button" className="btn btn-sm btn-primary" onClick={() => openModal('ai-settings')}>
              去设置
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="ai-actions" role="group" aria-label="写作方式">
            {ACTIONS.filter((a) => docId || a.id === 'draft').map((a) => (
              <button
                key={a.id}
                type="button"
                className={`btn btn-xs ${a.id === action ? 'is-on' : ''}`}
                aria-pressed={a.id === action}
                disabled={running}
                onClick={() => setAction(a.id)}
              >
                {a.label}
              </button>
            ))}
          </div>
          <textarea
            ref={instructionRef}
            className="ai-instruction"
            rows={2}
            aria-label="给 AI 的要求"
            value={instruction}
            maxLength={MAX_INSTRUCTION_CHARS}
            placeholder={ACTIONS.find((a) => a.id === action)?.hint}
            onChange={(e) => setInstruction(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.repeat) {
                e.preventDefault();
                start();
              }
            }}
          />
          <div className="row-between">
            <span className="update-hint">
              将发送：{scope}
              {obstacle && `（${obstacle}）`}
            </span>
            {running ? (
              <button key="stop" type="button" className="btn btn-sm" onClick={stop}>
                <Square size={11} /> 停止
              </button>
            ) : (
              <button
                key="start"
                type="button"
                className={`btn btn-sm ${finished ? '' : 'btn-primary'}`}
                title="Ctrl+Enter"
                disabled={!canStart}
                onClick={start}
              >
                {run ? '重新生成' : '生成'}
              </button>
            )}
          </div>
        </>
      )}

      {run && (
        <div className="ai-run">
          <div className={`update-hint ${run.phase === 'error' ? 'is-error' : ''}`} role="status">
            {ACTIONS.find((a) => a.id === run.action)?.label} · {run.recipient}：{statusOf(run)}
          </div>
          {run.error?.detail && <div className="update-hint">服务商的说明：{run.error.detail}</div>}
          {run.text && (
            // Plain text on purpose: what a model writes is never interpreted as HTML
            <pre
              ref={resultRef}
              className="ai-result"
              tabIndex={0}
              aria-label="生成结果"
              onScroll={(e) => {
                const el = e.currentTarget;
                followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
              }}
            >
              {run.text}
            </pre>
          )}
          {applying && (
            <div className="update-hint" role="status">
              正在保存并重新排版…
            </div>
          )}
          {finished && docId && !sameDoc && !busy && (
            <div className="update-hint">这段文字是为另一篇文稿生成的，可以复制或存为新文稿。</div>
          )}
          {finished && sameDoc && !place && !applying && (
            <div className="update-hint">
              生成期间那段文字被改动过，不能直接替换；可以插入到光标所在段落之后，或者复制。
            </div>
          )}
          {!running && (
            <div className="ai-buttons">
              {canReplace && sameDoc && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={busy || !place}
                  onClick={replace}
                >
                  {run.target.start === 0 && run.target.end === run.target.source.length
                    ? '替换全文'
                    : '替换选中文字'}
                </button>
              )}
              {finished && sameDoc && (
                <button
                  type="button"
                  className={`btn btn-sm ${canReplace ? '' : 'btn-primary'}`}
                  disabled={busy}
                  onClick={insert}
                >
                  {canReplace && place ? '插入到原文之后' : '插入到文稿'}
                </button>
              )}
              {finished && (
                <>
                  <button
                    type="button"
                    className={`btn btn-sm ${docId ? '' : 'btn-primary'}`}
                    disabled={busy}
                    onClick={() => void saveAsNew()}
                  >
                    存为新文稿
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => void copy()}>
                    复制
                  </button>
                </>
              )}
              <button type="button" className="btn btn-sm" disabled={busy} onClick={discard}>
                {finished ? '放弃' : '关闭提示'}
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
