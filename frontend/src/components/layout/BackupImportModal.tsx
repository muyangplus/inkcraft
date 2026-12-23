import React, { useEffect, useMemo } from 'react';
import { AlertTriangle, Archive, X } from 'lucide-react';
import type { BackupChoice, BackupItem } from '../../api/types';
import { useBackupStore } from '../../stores/useBackupStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { formatFieldValue, profileFieldLabel } from '../../utils/profileFields';
import { comparePreferences } from '../../utils/settingsBackup';
import { ConfirmButton } from '../common/ConfirmButton';

const KIND_LABEL: Record<BackupItem['kind'], string> = {
  profile: '机台档案',
  preset: '版式预设',
  template: '配置模板',
};

const CHOICES: Array<{ id: BackupChoice; label: string }> = [
  { id: 'overwrite', label: '覆盖' },
  { id: 'keep_both', label: '保留两份' },
  { id: 'skip', label: '不导入' },
];

const Notes: React.FC<{ notes: string[] }> = ({ notes }) => (
  <>
    {notes.map((note) => (
      <p key={note} className="backup-note">
        <AlertTriangle size={13} /> {note}
      </p>
    ))}
  </>
);

const ConflictItem: React.FC<{ item: BackupItem }> = ({ item }) => {
  const choice = useBackupStore((s) => s.choices[item.key]);
  const choose = useBackupStore((s) => s.choose);

  return (
    <li className="backup-item">
      <div className="backup-item-head">
        <span className="backup-item-name">
          <small>{KIND_LABEL[item.kind]}</small>
          {item.name}
        </span>
        <div className="seg-group" role="group" aria-label={`「${item.name}」如何处理`}>
          {CHOICES.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`seg-btn ${choice === c.id ? 'active' : ''}`}
              aria-pressed={choice === c.id}
              onClick={() => choose([item.key], c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>
      {item.existing_name !== null && item.existing_name !== item.name && (
        <p>这台电脑上的名称是「{item.existing_name}」</p>
      )}
      {item.kind === 'profile' ? (
        <details>
          <summary>{item.changes.length} 项参数不同</summary>
          <table className="backup-changes">
            <thead>
              <tr>
                <th scope="col">参数</th>
                <th scope="col">现在</th>
                <th scope="col">备份中</th>
              </tr>
            </thead>
            <tbody>
              {item.changes.map((c) => (
                <tr key={c.field}>
                  <th scope="row">{profileFieldLabel(c.field)}</th>
                  <td className="mono">{formatFieldValue(c.before)}</td>
                  <td className="mono">{formatFieldValue(c.after)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      ) : (
        item.changes.length > 0 && <p>{item.changes.length} 项设置不同</p>
      )}
      <Notes notes={item.notes} />
    </li>
  );
};

/** Shows what a backup would change. Nothing is written before the last button. */
export const BackupImportModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'backup-import');
  const machineState = useMachineStore((s) => s.machineState);
  const { preview, fileName, choices, busy, error, useActiveProfile, withPreferences, withAutoClean } =
    useBackupStore();
  const { choose, refresh, commit, close, setUseActiveProfile, setWithPreferences, setWithAutoClean } =
    useBackupStore.getState();

  // Whether the machine is at rest is part of the preview
  useEffect(() => {
    if (isOpen) void refresh();
  }, [isOpen, machineState, refresh]);

  // A short move can end without the machine state changing, so ask again while it blocks
  const blocked = isOpen && preview?.blocked != null;
  useEffect(() => {
    if (!blocked) return;
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [blocked, refresh]);

  const preferences = useMemo(() => comparePreferences(preview?.preferences ?? {}), [preview]);

  if (!isOpen || !preview) return null;

  const added = preview.items.filter((i) => i.status === 'new');
  const conflicts = preview.items.filter((i) => i.status === 'conflict');
  const same = preview.items.filter((i) => i.status === 'same');
  const chosen = (choice: BackupChoice) => conflicts.filter((i) => choices[i.key] === choice).length;
  const undecided = conflicts.filter((i) => !choices[i.key]).length;
  const creating = added.length + chosen('keep_both');
  const overwriting = chosen('overwrite');
  const switchesProfile = preview.active_profile !== null && useActiveProfile;
  const changesPreferences = withPreferences && preferences.changes.length > 0;
  const changesAutoClean = withAutoClean && preview.auto_clean_layouts !== null;
  const nothingToDo =
    creating + overwriting === 0 && !switchesProfile && !changesPreferences && !changesAutoClean;
  const created = new Date(preview.created_at);
  const ignored = [...preview.ignored, ...preferences.unusable];
  const disabled = busy !== null || preview.blocked !== null || undecided > 0 || nothingToDo;
  const label = busy === 'import' ? '正在导入…' : `导入（新增 ${creating}，覆盖 ${overwriting}）`;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="从备份导入设置" onClick={close}>
      <div className="modal-box backup-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Archive size={15} /> 从备份导入设置
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={close}>
            <X size={13} /> 取消
          </button>
        </div>

        <div className="modal-body">
          <p className="backup-intro">
            <strong>{fileName}</strong>
            {!Number.isNaN(created.getTime()) && `，${created.toLocaleString('zh-CN')} 导出`}
            {preview.app_version && `，版本 ${preview.app_version}`}。
            确认前不会改动任何设置；备份里没有的现有内容不会删除，写字机也不会连接或移动。
          </p>

          {preview.blocked && (
            <p className="backup-alert" role="status">
              <AlertTriangle size={15} /> {preview.blocked}
            </p>
          )}

          {conflicts.length > 0 && (
            <section className="backup-section">
              <div className="row-between" style={{ gap: 8, flexWrap: 'wrap' }}>
                <h3>与现有内容冲突（{conflicts.length}）</h3>
                {conflicts.length > 1 && (
                  <div className="row-gap">
                    {CHOICES.slice(0, 2).map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        className="btn btn-xs"
                        onClick={() => choose(conflicts.map((i) => i.key), c.id)}
                      >
                        全部{c.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <ul>
                {conflicts.map((item) => (
                  <ConflictItem key={item.key} item={item} />
                ))}
              </ul>
            </section>
          )}

          {added.length > 0 && (
            <section className="backup-section">
              <h3>将新增（{added.length}）</h3>
              <ul>
                {added.map((item) => (
                  <li key={item.key} className="backup-item">
                    <span className="backup-item-name">
                      <small>{KIND_LABEL[item.kind]}</small>
                      {item.name}
                    </span>
                    <Notes notes={item.notes} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          {same.length > 0 && (
            <section className="backup-section">
              <h3>内容相同，将跳过（{same.length}）</h3>
              <p>{same.map((i) => i.name).join('、')}</p>
            </section>
          )}

          {(preferences.changes.length > 0 ||
            preview.auto_clean_layouts !== null ||
            preview.active_profile) && (
            <section className="backup-section">
              <h3>其他</h3>
              {preferences.changes.length > 0 && (
                <label className="backup-check">
                  <input
                    type="checkbox"
                    checked={withPreferences}
                    onChange={(e) => setWithPreferences(e.target.checked)}
                  />
                  {preferences.changes
                    .map((c) => `${c.label}改为「${c.after}」${c.before ? `（现在是「${c.before}」）` : ''}`)
                    .join('，')}
                </label>
              )}
              {preview.auto_clean_layouts !== null && (
                <label className="backup-check">
                  <input
                    type="checkbox"
                    checked={withAutoClean}
                    onChange={(e) => setWithAutoClean(e.target.checked)}
                  />
                  自动清理旧排版改为「{preview.auto_clean_layouts ? '开启' : '关闭'}」（现在是「
                  {preview.auto_clean_layouts ? '关闭' : '开启'}」）
                </label>
              )}
              {preview.active_profile && (
                <label className="backup-check">
                  <input
                    type="checkbox"
                    checked={useActiveProfile}
                    onChange={(e) => setUseActiveProfile(e.target.checked)}
                  />
                  把「{preview.active_profile.name}」设为当前机台，下次连接时使用
                </label>
              )}
            </section>
          )}

          {ignored.length > 0 && (
            <p className="backup-note">
              <AlertTriangle size={13} /> 当前版本不认识备份中的 {ignored.length} 项设置，将忽略：
              {ignored.slice(0, 5).join('、')}
              {ignored.length > 5 && ' 等'}
            </p>
          )}
        </div>

        <div className="modal-foot backup-foot">
          <span className={error ? 'backup-error' : undefined} role={error ? 'alert' : 'status'}>
            {error ??
              (undecided > 0
                ? `还有 ${undecided} 项冲突需要选择`
                : nothingToDo
                  ? '没有需要导入的内容'
                  : '')}
          </span>
          {overwriting > 0 ? (
            <ConfirmButton
              className="btn btn-primary"
              disabled={disabled}
              confirmLabel={`会覆盖 ${overwriting} 项，再点一次确认`}
              onConfirm={() => void commit()}
            >
              {label}
            </ConfirmButton>
          ) : (
            <button type="button" className="btn btn-primary" disabled={disabled} onClick={() => void commit()}>
              {label}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
