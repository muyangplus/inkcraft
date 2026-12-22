import React, { useState } from 'react';
import { Undo2 } from 'lucide-react';
import { restClient } from '../../../api/restClient';
import type { SupplementOverview } from '../../../api/types';
import { useViewportStore } from '../../../stores/useViewportStore';
import { ConfirmButton } from '../../common/ConfirmButton';

interface RestoreCardProps {
  merges: SupplementOverview['restorable'];
  onRestored: () => Promise<void>;
}

export const RestoreCard: React.FC<RestoreCardProps> = ({ merges, onRestored }) => {
  const pushToast = useViewportStore((s) => s.pushToast);
  const [busy, setBusy] = useState(false);

  if (merges.length === 0) return null;

  const restore = async (mergeId: string) => {
    setBusy(true);
    try {
      const res = await restClient.restoreBeforeSupplement(mergeId);
      pushToast(res.removed_writer ? '已移除副本，恢复使用原字库' : '字库已恢复到补字前', 'success');
      await onRestored();
    } catch (err) {
      pushToast(`恢复失败：${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="section-card">
      <div className="section-head">
        <span>撤销最近一次补字</span>
      </div>
      {merges.map((m) => (
        <div key={m.merge_id} className="supplement-restore">
          <span>
            {m.writer_name}：{new Date(m.created_at).toLocaleString('zh-CN')} {m.kind === 'autofill' ? '自动生成并加入' : '手写加入'} {m.added.length} 字（
            {m.added.slice(0, 12).join('')}
            {m.added.length > 12 ? '…' : ''}）
          </span>
          <ConfirmButton
            className="btn btn-sm"
            disabled={busy}
            confirmLabel={m.created_writer ? '再点一次，移除副本' : `再点一次，去掉这 ${m.added.length} 字`}
            onConfirm={() => void restore(m.merge_id)}
          >
            <Undo2 size={12} /> 恢复到补字前
          </ConfirmButton>
        </div>
      ))}
    </div>
  );
};
