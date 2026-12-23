import React, { useEffect, useState } from 'react';
import { Check, Loader2, PenLine } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { AutofillOutcome, AutofillPreview } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { errorText, waitForTask } from '../../../utils/waitForTask';
import { GlyphPreview } from '../../common/GlyphPreview';
import { Pager } from '../glyphs/Pager';

const PAGE = 60;

type CharReport = AutofillPreview['not_generated'][number];

const REASONS: Array<{ status: CharReport['status']; label: string }> = [
  { status: 'no_template', label: '没有标准笔顺，不能生成' },
  { status: 'not_hanzi', label: '标点、字母、数字和符号没有可靠的模板，不能生成' },
  { status: 'ocr_failed', label: '识字检查未通过' },
  { status: 'qc_failed', label: '质检未通过' },
];

const TrainingNote: React.FC<{ training: AutofillPreview['training'] }> = ({ training: t }) => {
  if (t.learned) {
    return (
      <p className="autofill-training is-learned">
        从 {t.usable_chars} 个{t.basis === 'handwriting' ? '手写字' : '字形'}学到了笔迹：在没参与学习的字上，笔画位置的平均误差由{' '}
        {t.template_error_u} 降到 {t.model_error_u}（字框为 1000），减少 {t.improvement_pct}%。
        {t.basis === 'font' && '这套字库的手写字不够，用的是其余字形，它们可能本来就是生成的。'}
      </p>
    );
  }
  return (
    <p className="autofill-training">
      <b>没有学到笔迹。</b>
      {t.basis === 'none'
        ? `可用的汉字只有 ${t.usable_chars} 个，至少需要 ${t.minimum} 个。`
        : `用 ${t.usable_chars} 个字学习后，效果并不比标准笔顺好。`}
      下面是标准笔顺加自然变化，不带你的笔迹；要不要加入由你决定。
    </p>
  );
};

interface PreviewCardProps {
  previewId: string;
  onAdded: () => Promise<void>;
}

export const PreviewCard: React.FC<PreviewCardProps> = ({ previewId, onAdded }) => {
  const pushToast = useViewportStore((s) => s.pushToast);
  const openSupplement = useViewportStore((s) => s.openSupplement);
  const [preview, setPreview] = useState<AutofillPreview | null>(null);
  const [page, setPage] = useState(0);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [allVariants, setAllVariants] = useState(false);
  const [adding, setAdding] = useState(false);
  const [outcome, setOutcome] = useState<AutofillOutcome | null>(null);

  useEffect(() => {
    if (outcome) return;
    let cancelled = false;
    restClient.getAutofillPreview(previewId, page * PAGE, PAGE).then(
      (res) => !cancelled && setPreview(res),
      (err) => !cancelled && pushToast(`读取预览失败：${errorText(err)}`, 'error'),
    );
    return () => {
      cancelled = true;
    };
  }, [previewId, page, outcome, pushToast]);

  if (outcome) {
    return (
      <div className="supplement-result" role="status">
        <b>
          已加入 {outcome.added.length.toLocaleString()} 字
          {outcome.created_writer && `，存为新书写者「${outcome.writer_name}」`}
        </b>
        <p className="supplement-note">
          这些字在「字形」列表里标为「自动生成」，可单独筛选；不满意时可恢复到补字前，或手写替换。
        </p>
      </div>
    );
  }
  if (!preview) return null;

  const toggle = (ch: string) =>
    setExcluded((prev) => {
      const next = new Set(prev);
      if (!next.delete(ch)) next.add(ch);
      return next;
    });

  const count = preview.generated_total - excluded.size;
  const failed = preview.not_generated.filter((r) => r.status !== 'exists');

  const add = async () => {
    setAdding(true);
    try {
      const { task_id } = await restClient.commitAutofillPreview(previewId, [...excluded].join(''));
      setOutcome(await waitForTask<AutofillOutcome>(task_id));
      await onAdded();
    } catch (err) {
      pushToast(`没有加入，字库没有改动：${errorText(err)}`, 'error');
    } finally {
      setAdding(false);
    }
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>2 · 核对后加入字库</span>
        <span className="mono">
          {count.toLocaleString()} / {preview.generated_total.toLocaleString()} 字
        </span>
      </div>

      {preview.generated_total > 0 && <TrainingNote training={preview.training} />}

      {preview.examples.length > 0 && preview.generated_total > 0 && (
        <>
          <div className="autofill-label">字库里原有的字</div>
          <div className="autofill-grid" data-testid="autofill-examples">
            {preview.examples.map((g) => (
              <figure key={g.char}>
                <GlyphPreview char={g.char} strokes={g.strokes} size={56} />
                <figcaption>{g.char}</figcaption>
              </figure>
            ))}
          </div>
        </>
      )}

      {preview.glyphs.length > 0 && (
        <>
          <div className="row-between autofill-label">
            <span>自动生成的字（点一下去掉或放回）</span>
            <label className="row-gap">
              <input
                type="checkbox"
                checked={allVariants}
                onChange={(e) => setAllVariants(e.target.checked)}
              />
              显示全部异形
            </label>
          </div>
          <div className="autofill-grid is-scroll" data-testid="autofill-glyphs">
            {preview.glyphs.map((g) => {
              const off = excluded.has(g.char);
              return (
                <button
                  key={g.char}
                  type="button"
                  className={`autofill-glyph ${off ? 'is-off' : ''}`}
                  aria-pressed={!off}
                  title={off ? '已去掉，点击放回' : '点击去掉这个字'}
                  onClick={() => toggle(g.char)}
                >
                  <span className="autofill-variants">
                    {(allVariants ? g.variants : g.variants.slice(0, 1)).map((strokes, i) => (
                      <GlyphPreview key={i} char={g.char} strokes={strokes} size={56} />
                    ))}
                  </span>
                  <span>{off ? `${g.char} 已去掉` : g.char}</span>
                </button>
              );
            })}
          </div>
          <Pager page={page} pageSize={PAGE} total={preview.generated_total} onPage={setPage} />
        </>
      )}

      {REASONS.map(({ status, label }) => {
        const group = failed.filter((r) => r.status === status).map((r) => r.char);
        if (group.length === 0) return null;
        return (
          <p key={status} className="autofill-failed">
            {label}（{group.length}）：<b>{group.slice(0, 80).join(' ')}</b>
            {group.length > 80 && ' …'}
          </p>
        );
      })}

      {preview.generated_total > 0 && !preview.ocr_checked && (
        <p className="supplement-note">这次没有做识字检查，请逐个核对字形。</p>
      )}
      {preview.stale && <p className="supplement-note">字库在生成预览后有改动，请重新生成预览。</p>}

      <div className="supplement-options">
        {failed.length > 0 && (
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => openSupplement(failed.map((r) => r.char).join(''))}
          >
            <PenLine size={12} /> 这 {failed.length} 个字转去手写补写
          </button>
        )}
        {preview.generated_total > 0 && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={adding || count === 0 || preview.stale}
            onClick={() => void add()}
          >
            {adding ? <Loader2 size={13} className="spin" /> : <Check size={13} />}
            {preview.training.learned ? `加入字库（${count} 字）` : `仍然加入（${count} 字，不带笔迹）`}
          </button>
        )}
      </div>
    </div>
  );
};
