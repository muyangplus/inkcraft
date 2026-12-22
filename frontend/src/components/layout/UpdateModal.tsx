import React, { useEffect, useState } from 'react';
import { ArrowRight, ShieldCheck, Sparkles, X } from 'lucide-react';
import type { ReleaseNotesEntry, UpdateRelease } from '../../api/types';
import { useMachineStore } from '../../stores/useMachineStore';
import { useUpdateStore } from '../../stores/useUpdateStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { countKinds, groupNotes, KIND_LABEL } from '../../utils/releaseNotes';
import { ConfirmButton } from '../common/ConfirmButton';
import { ReleaseNotes } from './ReleaseNotes';

const dateOf = (release: ReleaseNotesEntry) =>
  release.published_at ? new Date(release.published_at).toLocaleDateString() : null;

const ReleaseEntry: React.FC<{
  release: ReleaseNotesEntry & Partial<UpdateRelease>;
  open: boolean;
  onToggle: (open: boolean) => void;
}> = ({ release, open, onToggle }) => (
  <details
    className="release-entry"
    open={open}
    onToggle={(e) => onToggle(e.currentTarget.open)}
  >
    <summary>
      <strong>{release.version}</strong>
      <span className="update-tag">{release.prerelease ? '预发布版' : '正式版'}</span>
      {dateOf(release) && <span>{dateOf(release)}</span>}
    </summary>
    {groupNotes(release.notes).map((group, i) => (
      <section key={i} className={`note-group is-${group.kind}`}>
        {group.title && (
          <h4>
            {group.title}
            {group.count > 0 && group.kind !== 'notice' && <span>{group.count}</span>}
          </h4>
        )}
        <ReleaseNotes markdown={group.markdown} />
      </section>
    ))}
    {!release.notes && <p className="update-hint">这个版本没有填写更新内容。</p>}
    {release.url && (
      <a href={release.url} target="_blank" rel="noreferrer">
        在 GitHub 上查看
      </a>
    )}
  </details>
);

/** What a new version brings, and installing it; after an update, what has changed. */
export const UpdateModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'update');
  const openModal = useViewportStore((s) => s.openModal);
  const status = useUpdateStore((s) => s.status);
  const installed = useUpdateStore((s) => s.installedNotes);
  const installing = useUpdateStore((s) => s.installing);
  const { download, install, dismiss } = useUpdateStore.getState();
  const jobActive = useMachineStore((s) => s.activeJobId !== null);
  const connected = useMachineStore((s) => s.machineState !== 'DISCONNECTED');
  const [openVersions, setOpenVersions] = useState<ReadonlySet<string>>(new Set());

  const releases = installed ? installed.releases : (status?.releases ?? []);
  const versions = releases.map((r) => r.version).join(' ');
  useEffect(() => {
    // The newest version starts open; after an update, all of them
    const all = versions.split(' ').filter(Boolean);
    setOpenVersions(new Set(installed ? all : all.slice(0, 1)));
  }, [versions, installed]);

  if (!isOpen || !status) return null;

  const close = () => openModal(null);
  const latest = status.latest_version ?? status.ready_version;
  const from = installed ? installed.from : status.current_version;
  const to = installed ? status.current_version : latest;
  const ready = !installed && status.ready_version !== null && status.ready_version === latest;
  const downloading = status.phase === 'downloading';
  const allOpen = releases.every((r) => openVersions.has(r.version));
  const counts = countKinds(releases);
  const blocked = status.install_blocked;

  let note: string | null = null;
  if (!installed && latest) {
    if (blocked === 'source') note = '当前是源码安装，不能自动更新。请从发布页下载，或用 git pull 更新后重新构建前端。';
    else if (blocked === 'launcher') note = '请用「启动墨迹工坊.bat」启动，才能自动安装更新。';
    else if (status.error) note = status.error;
    else if (!ready && !status.has_package) note = '这个版本还没有可自动安装的安装包，请稍后再检查，或前往 GitHub 查看。';
    else if (ready && jobActive) note = '书写结束后才能更新。';
    else if (ready && connected) note = '更新会重启程序，请先断开写字机。';
    else if (ready && status.waits_for_job) note = '有未写完的作业，自动更新会等它写完；也可以现在更新，断点会保留。';
    else if (ready) note = '程序会短暂退出，安装完成后页面自动刷新。请不要关闭启动窗口。';
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="更新内容" onClick={close}>
      <div className="modal-box update-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Sparkles size={15} />
            {installed
              ? `${to} 的更新内容`
              : !latest
                ? '没有可用的新版本'
                : ready
                  ? `${latest} 已准备就绪`
                  : downloading
                    ? `正在下载 ${latest}`
                    : `发现新版本 ${latest}`}
          </div>
          <button type="button" className="btn btn-sm" onClick={close}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          {from && to && (
            <div className="version-tiles">
              <div>
                <span>{installed ? '更新前' : '当前版本'}</span>
                <strong>{from}</strong>
              </div>
              <ArrowRight size={16} />
              <div className="is-next">
                <span>{installed ? '当前版本' : '新版本'}</span>
                <strong>{to}</strong>
              </div>
            </div>
          )}

          {!installed && (ready || status.package_size) && (
            <div className="row-gap update-hint">
              {ready && (
                <span className="verified">
                  <ShieldCheck size={14} /> 校验通过
                </span>
              )}
              {status.package_size && <span>安装包 {(status.package_size / 1024 ** 2).toFixed(1)} MB</span>}
            </div>
          )}
          {downloading && !installed && (
            <progress aria-label="下载进度" max={1} value={status.progress} className="update-progress" />
          )}

          {releases.length > 0 && (
            <div className="update-row">
              <div className="row-gap note-counts">
                {counts.map(({ kind, count }) => (
                  <span key={kind} className={`note-count is-${kind}`}>
                    {KIND_LABEL[kind]} {count}
                  </span>
                ))}
              </div>
              {releases.length > 1 && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setOpenVersions(new Set(allOpen ? [] : releases.map((r) => r.version)))}
                >
                  {allOpen ? '折叠所有' : '展开所有'}
                </button>
              )}
            </div>
          )}
          {releases.map((release) => (
            <ReleaseEntry
              key={release.version}
              release={release}
              open={openVersions.has(release.version)}
              onToggle={(open) =>
                setOpenVersions((before) => {
                  if (before.has(release.version) === open) return before;
                  const next = new Set(before);
                  if (open) next.add(release.version);
                  else next.delete(release.version);
                  return next;
                })
              }
            />
          ))}
          {releases.length === 0 && (installed || latest) && (
            <div className="update-hint">暂无可显示的更新内容，可在 GitHub 上查看。</div>
          )}
          <a
            className="update-hint"
            href={`https://github.com/${status.settings.repo}/releases`}
            target="_blank"
            rel="noreferrer"
          >
            在 GitHub 上查看全部版本
          </a>
        </div>

        {!installed && latest && (
          <div className="modal-foot update-foot">
            <span className={`update-hint${status.error ? ' is-error' : ''}`}>{note}</span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                dismiss(latest);
                close();
              }}
            >
              此版本不再提醒
            </button>
            {ready && (
              <ConfirmButton
                className="btn btn-sm btn-primary"
                confirmLabel="确认重启？"
                disabled={jobActive || connected || installing || status.phase !== 'idle'}
                onConfirm={() => {
                  close();
                  void install();
                }}
              >
                重启并更新
              </ConfirmButton>
            )}
            {!ready && !blocked && status.has_package && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={jobActive || status.phase !== 'idle'}
                title={jobActive ? '书写结束后才能下载' : '下载并校验，不会马上安装'}
                onClick={() => void download()}
              >
                {downloading ? `正在下载 ${Math.round(status.progress * 100)}%` : '下载更新'}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
