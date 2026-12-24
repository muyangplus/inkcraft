import React, { useCallback, useEffect, useState } from 'react';
import { PenTool, Trash2 } from 'lucide-react';
import type { Schemas } from '../../../api/contract';
import { restClient } from '../../../api/restClient';
import type { HandwritingSession, HandwritingSummary } from '../../../api/types';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';
import { useWriterStore } from '../../../stores/useWriterStore';
import { errorText } from '../../../utils/waitForTask';
import { ConfirmButton } from '../../common/ConfirmButton';
import { documentText } from '../copybook/documentText';

type Preset = NonNullable<Schemas['CreateHandwritingRequest']['preset']>;
type Source = 'document' | Preset | 'custom';

const SOURCES: ReadonlyArray<{ id: Source; label: string }> = [
  { id: 'document', label: '当前文稿用到的字' },
  { id: 'quick', label: '最小一套（约 80 字）' },
  { id: 'standard', label: '标准字表' },
  { id: 'common', label: '常用字（3755 字，可分多次写完）' },
  { id: 'custom', label: '自己填' },
];

export const StartPanel: React.FC<{ onOpen: (session: HandwritingSession) => void }> = ({ onOpen }) => {
  const writers = useWriterStore((s) => s.writers);
  const wantedWriterId = useViewportStore((s) => s.handwritingWriterId);
  const pushToast = useViewportStore((s) => s.pushToast);
  const blocks = useDocumentLayoutStore((s) => s.blocks);
  const regions = useDocumentLayoutStore((s) => s.config.regions);

  const [sessions, setSessions] = useState<HandwritingSummary[]>([]);
  const [writerId, setWriterId] = useState<string | null>(wantedWriterId);
  const [name, setName] = useState('我的笔迹');
  const [source, setSource] = useState<Source>(wantedWriterId ? 'document' : 'quick');
  const [custom, setCustom] = useState('');
  const [repeats, setRepeats] = useState(1);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    restClient.listHandwriting().then(
      (res) => !cancelled && setSessions(res.sessions),
      (err) => pushToast(`读取录字记录失败：${errorText(err)}`, 'error'),
    );
    return () => {
      cancelled = true;
    };
  }, [pushToast]);

  const run = useCallback(
    async (what: string, action: () => Promise<void>) => {
      setBusy(true);
      try {
        await action();
      } catch (err) {
        pushToast(`${what}失败：${errorText(err)}`, 'error');
      } finally {
        setBusy(false);
      }
    },
    [pushToast],
  );

  const documentChars = () =>
    [documentText(blocks), ...regions.filter((r) => r.enabled).map((r) => r.text)].join('');

  const start = () =>
    run('开始录字', async () => {
      const { session } = await restClient.startHandwriting({
        writer_id: writerId,
        name,
        repeats,
        preset: source === 'document' || source === 'custom' ? null : source,
        chars: source === 'document' ? documentChars() : source === 'custom' ? custom : '',
      });
      onOpen(session);
    });

  const demo = writers.find((w) => w.writer_id === writerId)?.builder?.includes('generate_demo_writers');

  return (
    <>
      {sessions.length > 0 && (
        <div className="section-card">
          <div className="section-head">接着写</div>
          {sessions.map((s) => (
            <div key={s.session_id} className="supplement-restore">
              <span>
                {s.writer_name ?? s.name}：写了 {s.written_count} / {s.char_count} 字，
                {new Date(s.created_at).toLocaleDateString('zh-CN')} 开始
              </span>
              <span className="row-gap">
                <button
                  type="button"
                  className="btn btn-sm btn-soft"
                  disabled={busy}
                  onClick={() =>
                    void run('打开', async () => onOpen((await restClient.getHandwriting(s.session_id)).session))
                  }
                >
                  继续
                </button>
                <ConfirmButton
                  className="btn btn-sm"
                  aria-label={`删除「${s.writer_name ?? s.name}」的录字记录`}
                  title="删除手写记录；已经建好的字库不受影响"
                  confirmLabel="确认删除"
                  disabled={busy}
                  onConfirm={() =>
                    void run('删除', async () => {
                      await restClient.deleteHandwriting(s.session_id);
                      setSessions((all) => all.filter((o) => o.session_id !== s.session_id));
                    })
                  }
                >
                  <Trash2 size={12} />
                </ConfirmButton>
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="section-card handwriting-start">
        <div className="section-head">新开始</div>
        <label className="copybook-row">
          <span>写进</span>
          <select value={writerId ?? ''} onChange={(e) => setWriterId(e.target.value || null)}>
            <option value="">新建一套字库</option>
            {writers.map((w) => (
              <option key={w.writer_id} value={w.writer_id}>
                {w.writer_name}（{w.glyph_count.toLocaleString()} 字）
              </option>
            ))}
          </select>
        </label>
        {writerId === null ? (
          <label className="copybook-row">
            <span>名称</span>
            <input type="text" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
          </label>
        ) : (
          <p className="supplement-note">
            只列出这套字库里没有的字，已经手写过的字不会被覆盖。
            {demo && '这是内置演示字库，写的字会存到它的副本里。'}
          </p>
        )}
        <label className="copybook-row">
          <span>写哪些字</span>
          <select value={source} onChange={(e) => setSource(e.target.value as Source)}>
            {SOURCES.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        {source === 'custom' && (
          <textarea
            value={custom}
            rows={3}
            aria-label="要写的字"
            placeholder="直接输入或粘贴文字，重复的字只写一次"
            onChange={(e) => setCustom(e.target.value)}
          />
        )}
        <label className="copybook-row">
          <span>每字写</span>
          <select value={repeats} onChange={(e) => setRepeats(Number(e.target.value))}>
            <option value={1}>1 遍</option>
            <option value={2}>2 遍</option>
            <option value={3}>3 遍</option>
          </select>
        </label>
        <p className="supplement-note">写得越多遍，同一个字在纸上的变化越自然；只写一遍时由程序做轻微变化。</p>
        <button
          type="button"
          className="btn btn-sm btn-primary"
          disabled={busy || (writerId === null && !name.trim()) || (source === 'custom' && !custom.trim())}
          onClick={() => void start()}
        >
          <PenTool size={13} /> 开始写
        </button>
      </div>
    </>
  );
};
