import React, { useEffect, useState } from 'react';
import { History, RotateCcw, X } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { DocumentVersion } from '../../api/types';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useVersionStore } from '../../stores/useVersionStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { condenseDiff, VERSION_ACTION_LABEL, type DiffRow } from '../../utils/documentVersions';
import { formatClock, formatDay } from '../../utils/jobHistory';

const when = (iso: string) => `${formatDay(new Date(iso))} ${formatClock(new Date(iso))}`;

const ROW_LABEL: Record<DiffRow['kind'], string> = {
  added: '恢复后增加：',
  removed: '恢复后去掉：',
  same: '',
  skipped: '',
};

const VersionDiff: React.FC<{ docId: string; version: DocumentVersion; sha256: string }> = ({
  docId,
  version,
  sha256,
}) => {
  const [rows, setRows] = useState<DiffRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    setRows(null);
    setError(null);
    restClient.getDocumentVersion(docId, version.version_id).then(
      (res) => !stale && setRows(condenseDiff(res.diff)),
      (err: unknown) => !stale && setError(err instanceof Error ? err.message : String(err)),
    );
    return () => {
      stale = true;
    };
  }, [docId, version.version_id, sha256]);

  if (error) return <p className="versions-note" role="alert">{error}</p>;
  if (!rows) return <p className="versions-note">正在比较…</p>;
  const changed = rows.some((r) => r.kind === 'added' || r.kind === 'removed');
  if (!changed) return <p className="versions-note">文字与现在相同，不同的只是样式或页眉页脚。</p>;
  return (
    <div className="versions-diff">
      {rows.map((row, i) => (
        <div key={i} className={`versions-line is-${row.kind}`}>
          {ROW_LABEL[row.kind] && <span className="versions-sr">{ROW_LABEL[row.kind]}</span>}
          {row.text}
        </div>
      ))}
    </div>
  );
};

/** Earlier states of the manuscript, compared with the present one. */
export const DocumentVersionsModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'document-versions');
  const openModal = useViewportStore((s) => s.openModal);
  const doc = useDocumentLayoutStore((s) => s.currentDoc);
  const { versions, current, error, busy, refresh, restore } = useVersionStore();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const docId = doc?.doc_id;
  const sha256 = doc?.source.sha256;
  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, docId, sha256, refresh]);

  if (!isOpen || !doc) return null;

  const others = versions.filter((v) => v.version_id !== current);
  const selected = versions.find((v) => v.version_id === selectedId) ?? others[0];
  const isCurrent = selected?.version_id === current;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="历史版本" onClick={() => openModal(null)}>
      <div className="modal-box versions-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <History size={15} /> 历史版本
            <span className="versions-doc">{doc.source.filename}</span>
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        {error || !selected ? (
          <div className="modal-body">
            <p className="versions-note" role={error ? 'alert' : undefined}>
              {error ? `读取历史版本失败：${error}` : '这份文稿还没有修改过。以后每次修改都会在这里留下一个版本。'}
            </p>
          </div>
        ) : (
          <div className="modal-body versions-body">
            <ul className="versions-list" aria-label="版本">
              {versions.map((v) => (
                <li key={v.version_id}>
                  <button
                    type="button"
                    className={`versions-item ${v === selected ? 'is-selected' : ''}`}
                    aria-pressed={v === selected}
                    onClick={() => setSelectedId(v.version_id)}
                  >
                    <span className="versions-when">
                      {when(v.saved_at)}
                      {v.version_id === current && <em>当前</em>}
                    </span>
                    <span className="versions-what">
                      {VERSION_ACTION_LABEL[v.action]}
                      {v.restored_from && `（${when(v.restored_from)}）`} · {v.chars} 字
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="versions-detail">
              {isCurrent ? (
                <p className="versions-note">这就是现在的内容。选另一个版本查看区别。</p>
              ) : (
                <>
                  <div className="versions-legend">
                    恢复后会：<span className="is-added">增加</span>
                    <span className="is-removed">去掉</span>
                  </div>
                  <VersionDiff docId={doc.doc_id} version={selected} sha256={sha256 ?? ''} />
                </>
              )}
            </div>
          </div>
        )}
        <div className="modal-foot">
          <span className="versions-note versions-foot">
            恢复后，现在的内容仍留在列表中。较早的版本每小时保留一个，最多 200 个；删除文稿时一并删除。
          </span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selected || isCurrent || busy}
            onClick={async () => {
              if (selected && (await restore(selected.version_id))) openModal(null);
            }}
          >
            <RotateCcw size={13} /> 恢复到这个版本
          </button>
        </div>
      </div>
    </div>
  );
};
