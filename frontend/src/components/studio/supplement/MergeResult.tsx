import React, { useEffect, useState } from 'react';
import { FileText } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { GlyphVariantsResponse, SupplementOutcome, SupplementSheet } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { GlyphPreview } from '../../common/GlyphPreview';

type CharResult = SupplementOutcome['chars'][number];

const FAILURES: Array<{ status: CharResult['status']; label: string }> = [
  { status: 'blank', label: '没写' },
  { status: 'not_scanned', label: '没有这一页的扫描件' },
  { status: 'page_unreadable', label: '扫描件无法定位' },
  { status: 'qc_failed', label: '质检未通过' },
  { status: 'ocr_failed', label: '识字检查未通过' },
];

interface MergeResultProps {
  outcome: SupplementOutcome;
  sheet: SupplementSheet;
  onSheetCreated: (sheet: SupplementSheet) => void;
}

export const MergeResult: React.FC<MergeResultProps> = ({ outcome, sheet, onSheetCreated }) => {
  const pushToast = useViewportStore((s) => s.pushToast);
  const [glyphs, setGlyphs] = useState<GlyphVariantsResponse[]>([]);
  const [creating, setCreating] = useState(false);

  const added = outcome.chars.filter((c) => c.status === 'added');
  const failed = outcome.chars.filter((c) => c.status !== 'added' && c.status !== 'exists');
  const replaced = added.filter((c) => c.replaced).length;
  const existing = outcome.chars.length - added.length - failed.length;

  useEffect(() => {
    let cancelled = false;
    setGlyphs([]);
    const chars = outcome.chars.filter((c) => c.status === 'added').map((c) => c.char);
    void Promise.all(chars.map((ch) => restClient.getWriterGlyph(outcome.writer_id, ch, false))).then(
      (res) => !cancelled && setGlyphs(res),
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, [outcome]);

  const retry = async () => {
    setCreating(true);
    try {
      const res = await restClient.createSupplementSheet({
        writer_id: outcome.writer_id,
        chars: failed.map((c) => c.char).join(''),
        repeats: sheet.repeats,
      });
      onSheetCreated(res.sheet);
      pushToast(`已为 ${res.sheet.chars.length} 个字生成采集表 ${res.sheet.code}`, 'success');
    } catch (err) {
      pushToast(`生成采集表失败：${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="supplement-result" role="status">
      <b>
        {added.length > 0 ? `已加入 ${added.length} 字` : '没有加入新字，字库没有改动'}
        {outcome.created_writer && '，存为新书写者'}
        {replaced > 0 && `，其中 ${replaced} 字替换了自动生成的字`}
        {existing > 0 && `；${existing} 字原本就有，没有覆盖`}
      </b>
      {glyphs.length > 0 && (
        <>
          <div className="supplement-glyphs">
            {glyphs.map((g) => (
              <figure key={g.char}>
                <GlyphPreview char={g.char} strokes={g.variants[0]?.strokes ?? []} />
                <figcaption>{g.char}</figcaption>
              </figure>
            ))}
          </div>
          <p className="supplement-note">请核对字形与下方的字是否一致；不对时可恢复到补写前。</p>
        </>
      )}
      {FAILURES.map(({ status, label }) => {
        const group = failed.filter((c) => c.status === status);
        if (group.length === 0) return null;
        const details = [...new Set(group.map((c) => c.detail).filter(Boolean))];
        return (
          <p key={status}>
            {label}：<b>{group.map((c) => c.char).join(' ')}</b>
            {details.length > 0 && <span className="supplement-note">（{details.join('；')}）</span>}
          </p>
        );
      })}
      {!outcome.ocr_checked && added.length > 0 && (
        <p className="supplement-note">这次没有做识字检查（已关闭，或没有安装识字组件）。</p>
      )}
      {failed.length > 0 && (
        <button type="button" className="btn btn-sm" disabled={creating} onClick={() => void retry()}>
          <FileText size={12} /> 用这 {failed.length} 个字再生成一张表
        </button>
      )}
    </div>
  );
};
