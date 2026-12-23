import React, { useEffect, useMemo, useState } from 'react';
import { Download, FileText, Loader2, X } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { MissingInLayout, SupplementSheet } from '../../../api/types';
import { remakeCleanedLayout } from '../../../stores/cleanedLayout';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../../stores/useViewportStore';

const SOURCE_LABELS: Record<MissingInLayout['sources'][number], string> = {
  text: '正文',
  formula: '公式',
  table: '表格',
  region: '书写区域',
  chart: '图表',
};

interface SheetCardProps {
  writerId: string;
  onCreated: (sheet: SupplementSheet) => void;
}

export const SheetCard: React.FC<SheetCardProps> = ({ writerId, onCreated }) => {
  const layoutId = useDocumentLayoutStore((s) => s.layout?.layout_id);
  const composing = useDocumentLayoutStore((s) => s.composing);
  const supplementChars = useViewportStore((s) => s.supplementChars);
  const pushToast = useViewportStore((s) => s.pushToast);

  const [missing, setMissing] = useState<MissingInLayout[]>([]);
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [extra, setExtra] = useState('');
  const [repeats, setRepeats] = useState(2);
  const [gridColor, setGridColor] = useState<'cyan' | 'red'>('cyan');
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<SupplementSheet | null>(null);

  useEffect(() => setExtra(supplementChars), [supplementChars]);

  useEffect(() => {
    setRemoved(new Set());
    setCreated(null);
  }, [writerId]);

  useEffect(() => {
    if (!layoutId) {
      setMissing([]);
      return;
    }
    let cancelled = false;
    restClient.getMissingInLayout(writerId, layoutId).then(
      (res) => !cancelled && setMissing(res.missing),
      (err) => {
        if (cancelled) return;
        setMissing([]);
        remakeCleanedLayout(err, layoutId);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [writerId, layoutId]);

  const chars = useMemo(
    () => [
      ...new Set([
        ...missing.map((m) => m.char).filter((ch) => !removed.has(ch)),
        ...[...extra].filter((ch) => ch.trim()),
      ]),
    ],
    [missing, removed, extra],
  );
  const pages = Math.ceil((chars.length * repeats) / 64);

  const toggle = (ch: string) =>
    setRemoved((prev) => {
      const next = new Set(prev);
      if (!next.delete(ch)) next.add(ch);
      return next;
    });

  const create = async () => {
    setCreating(true);
    try {
      const { sheet, skipped } = await restClient.createSupplementSheet({
        writer_id: writerId,
        chars: chars.join(''),
        repeats,
        grid_color: gridColor,
      });
      setCreated(sheet);
      onCreated(sheet);
      pushToast(
        skipped.length
          ? `已生成采集表；字库里已有的字没有放进去：${skipped.join('')}`
          : `已生成 ${sheet.page_count} 页采集表`,
        'success',
      );
    } catch (err) {
      pushToast(`生成采集表失败：${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>1 · 选字，打印采集表</span>
        <span className="mono">
          {chars.length} 字 · {pages} 页
        </span>
      </div>

      {missing.length > 0 ? (
        <div className="supplement-chars" aria-label="当前文稿的缺字">
          {missing.map((m) => {
            const off = removed.has(m.char);
            const where = m.sources.map((s) => SOURCE_LABELS[s]).join('、');
            return (
              <button
                key={m.char}
                type="button"
                className={`supplement-char ${off ? 'is-off' : ''}`}
                aria-pressed={!off}
                title={`${where}中缺 ${m.count} 处；点击${off ? '放回' : '去掉'}`}
                onClick={() => toggle(m.char)}
              >
                <span>{m.char}</span>
                <small className="mono">×{m.count}</small>
                {!off && <X size={10} />}
              </button>
            );
          })}
        </div>
      ) : (
        <p className="supplement-note">
          {composing ? '正在排版，稍后列出缺字…' : '当前文稿没有缺字，可以在下面直接填写要补的字。'}
        </p>
      )}

      <input
        type="text"
        value={extra}
        onChange={(e) => setExtra(e.target.value)}
        aria-label="另外要补的字"
        placeholder="另外要补的字，例如：龘囧喆"
      />

      <div className="supplement-options">
        <span>每字写</span>
        <div className="seg-group">
          {[1, 2, 3].map((n) => (
            <button
              key={n}
              type="button"
              className={`seg-btn ${repeats === n ? 'active' : ''}`}
              aria-pressed={repeats === n}
              onClick={() => setRepeats(n)}
            >
              {n} 遍
            </button>
          ))}
        </div>
        <select
          value={gridColor}
          aria-label="格线颜色"
          onChange={(e) => setGridColor(e.target.value as 'cyan' | 'red')}
        >
          <option value="cyan">青色格线</option>
          <option value="red">红色格线</option>
        </select>
        <button
          type="button"
          className="btn btn-primary"
          disabled={creating || chars.length === 0}
          onClick={() => void create()}
        >
          {creating ? <Loader2 size={13} className="spin" /> : <FileText size={13} />}
          生成采集表
        </button>
      </div>

      {created && (
        <div className="supplement-ready">
          <span>
            采集表 <b className="mono">{created.code}</b> 已就绪。用黑色笔写，彩色扫描；过几天再扫也能在下面找到它。
          </span>
          <a className="btn btn-sm" href={created.pdf_url} target="_blank" rel="noreferrer" download>
            <Download size={12} /> 下载 PDF
          </a>
        </div>
      )}
    </div>
  );
};
