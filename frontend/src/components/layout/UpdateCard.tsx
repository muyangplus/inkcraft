import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import type { UpdateSettings, UpdateStatus } from '../../api/types';
import { useUpdateStore } from '../../stores/useUpdateStore';

const OFFICIAL_REPO = 'muyangplus/inkcraft';
function summaryOf(status: UpdateStatus): string {
  if (status.phase === 'checking') return '正在检查更新…';
  if (status.phase === 'downloading') return `正在下载更新… ${Math.round(status.progress * 100)}%`;
  if (status.error) return status.error;
  const { latest_version: latest, ready_version: ready } = status;
  if (ready && (!latest || ready === latest)) {
    return !status.waits_for_job && status.settings.check_enabled && status.settings.auto_install
      ? `新版本 ${ready} 已下载，下次启动时自动安装`
      : `新版本 ${ready} 已下载`;
  }
  if (latest) return status.has_package ? `有新版本 ${latest}` : `有新版本 ${latest}，但还没有可自动安装的安装包`;
  if (status.checked_at) return `没有更新的版本（${new Date(status.checked_at).toLocaleString()} 检查）`;
  return '尚未检查更新';
}

/** Text field that saves on Enter or when left, and returns to the saved value if refused. */
const SettingText: React.FC<{
  label: string;
  value: string;
  placeholder: string;
  disabled: boolean;
  onSave: (value: string) => Promise<boolean>;
}> = ({ label, value, placeholder, disabled, onSave }) => {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const save = async () => {
    const next = draft.trim();
    if (next !== value && !(await onSave(next))) setDraft(value);
  };
  return (
    <input
      type="text"
      className="mono"
      aria-label={label}
      value={draft}
      placeholder={placeholder}
      disabled={disabled}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => void save()}
      onKeyDown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
      }}
    />
  );
};

const SettingSwitch: React.FC<{
  label: string;
  hint: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}> = ({ label, hint, checked, disabled, onChange }) => (
  <div className="update-row">
    <div>
      <div className="update-label">{label}</div>
      <div className="update-hint">{hint}</div>
    </div>
    <label className="switch">
      <input
        type="checkbox"
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="switch-slider" />
    </label>
  </div>
);

export const UpdateCard: React.FC = () => {
  const status = useUpdateStore((s) => s.status);
  const installing = useUpdateStore((s) => s.installing);
  const { sync, saveSettings, check, openOffer, openInstalledNotes } = useUpdateStore.getState();
  // Fields that only exist once chosen: nothing is saved until there is an address
  const [customRepo, setCustomRepo] = useState(false);
  const [customMirror, setCustomMirror] = useState(false);

  useEffect(() => {
    void sync();
  }, [sync]);

  if (!status) return null;
  const { settings, mirrors } = status;
  const busy = status.phase !== 'idle' || installing;
  const offer = status.latest_version ?? status.ready_version;
  const save = (changes: Partial<UpdateSettings>) => saveSettings(changes);
  const saveSource = async (changes: Partial<UpdateSettings>) => {
    const saved = await save(changes);
    if (saved) await check();
    return saved;
  };

  const otherRepo = customRepo || settings.repo !== OFFICIAL_REPO;
  // An address entered by hand comes before the choices, and is one of GitHub's mirrors
  const source = settings.mirror_url ? 'github' : settings.download_source;
  const ownMirror = customMirror || !!settings.mirror_url;
  const viaGitHub = otherRepo || source === 'github';
  const mirror = otherRepo && source !== 'github' ? 'auto' : settings.download_mirror;
  const chooseSource = (next: string) => {
    setCustomRepo(next === 'custom');
    setCustomMirror(false);
    if (next === 'custom') return;
    const changes = { download_source: next as UpdateSettings['download_source'], mirror_url: '' };
    if (settings.repo === OFFICIAL_REPO) void save(changes);
    else void saveSource({ ...changes, repo: OFFICIAL_REPO });
  };
  const chooseMirror = (next: string) => {
    setCustomMirror(next === 'custom');
    if (next !== 'custom') void save({ download_source: 'github', download_mirror: next, mirror_url: '' });
  };

  return (
    <section className="update-card" aria-label="软件更新">
      <div className="update-row">
        <div>
          <div className="update-title">
            <RefreshCw size={14} />
            软件更新
          </div>
          <div className={`update-hint${status.error ? ' is-error' : ''}`} role="status">
            {summaryOf(status)}
          </div>
        </div>
        <div className="row-gap">
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void check()}>
            检查更新
          </button>
          {offer && (
            <button type="button" className="btn btn-sm btn-primary" onClick={openOffer}>
              查看更新内容
            </button>
          )}
        </div>
      </div>

      {status.last_result && !status.last_result.ok && (
        <div className="update-hint is-error">
          上次更新到 {status.last_result.version} 失败，已保留原版本：{status.last_result.message}
        </div>
      )}
      <SettingSwitch
        label="自动检查更新"
        hint="启动约 1 分钟后检查一次，之后每天一次；失败时 6 小时后重试，书写时不检查。"
        checked={settings.check_enabled}
        disabled={busy}
        onChange={(checked) => void save({ check_enabled: checked })}
      />
      <SettingSwitch
        label="自动安装更新"
        hint="在后台下载，下次启动时安装；有未写完的作业时不安装，安装失败会还原。"
        checked={settings.auto_install && settings.check_enabled}
        disabled={busy || !settings.check_enabled}
        onChange={(checked) => void save({ auto_install: checked })}
      />

      <div className="update-row">
        <div>
          <div className="update-label">更新后显示更新内容</div>
          <button type="button" className="update-link" onClick={() => void openInstalledNotes()}>
            查看本版本更新
          </button>
        </div>
        <label className="switch">
          <input
            type="checkbox"
            aria-label="更新后显示更新内容"
            checked={settings.show_notes}
            disabled={busy}
            onChange={(e) => void save({ show_notes: e.target.checked })}
          />
          <span className="switch-slider" />
        </label>
      </div>

      <div className="update-row">
        <div className="update-label">下载来源</div>
        <div className="update-fields">
          <select
            aria-label="下载来源"
            disabled={busy}
            value={otherRepo ? 'custom' : source}
            onChange={(e) => chooseSource(e.target.value)}
          >
            <option value="auto">自动（选最快的）</option>
            <option value="site">官网</option>
            <option value="github">GitHub</option>
            <option value="custom">其他 GitHub 仓库</option>
          </select>
          <select
            aria-label="版本类型"
            disabled={busy}
            value={settings.include_prerelease ? 'pre' : 'stable'}
            onChange={(e) => void saveSource({ include_prerelease: e.target.value === 'pre' })}
          >
            <option value="stable">仅正式版</option>
            <option value="pre">包括预发布版</option>
          </select>
        </div>
      </div>
      {otherRepo && (
        <>
          <SettingText
            label="GitHub 仓库"
            placeholder="用户名/仓库名"
            value={settings.repo}
            disabled={busy}
            onSave={(repo) => saveSource({ repo, download_source: 'github', download_mirror: mirror })}
          />
          <div className="update-hint">更新会替换本机程序，请只填写你信任的仓库。</div>
        </>
      )}

      {viaGitHub && (
        <div className="update-row">
          <div className="update-label">镜像</div>
          <div className="update-fields">
            <select
              aria-label="镜像"
              disabled={busy}
              value={ownMirror ? 'custom' : mirror}
              onChange={(e) => chooseMirror(e.target.value)}
            >
              <option value="auto">自动（选最快的）</option>
              <option value="direct">直连（不用镜像）</option>
              {mirrors.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
              {mirror !== 'auto' && mirror !== 'direct' && !mirrors.some((m) => m.id === mirror) && (
                <option value={mirror}>{mirror}（已不在清单中）</option>
              )}
              <option value="custom">其他镜像…</option>
            </select>
          </div>
        </div>
      )}
      {viaGitHub && ownMirror && (
        <SettingText
          label="镜像地址"
          placeholder="https://镜像地址/"
          value={settings.mirror_url}
          disabled={busy}
          onSave={(mirror_url) => save({ download_source: 'github', mirror_url })}
        />
      )}
      <div className="update-row">
        <div>
          <div className="update-label">HTTP 代理</div>
          <div className="update-hint">检查和下载更新时使用；留空时跟随系统代理。</div>
        </div>
        <SettingText
          label="HTTP 代理地址"
          placeholder="http://127.0.0.1:7890"
          value={settings.proxy_url}
          disabled={busy}
          onSave={(proxy_url) => save({ proxy_url })}
        />
      </div>
      <div className="update-hint">
        {!viaGitHub && '官网只有正式版，日志会记录你的 IP 地址和下载的文件。'}
        {(!viaGitHub || mirror !== 'direct' || ownMirror) &&
          source !== 'site' &&
          '镜像由第三方提供，可能失效，也会知道你的 IP 地址和下载的文件。'}
        {(viaGitHub ? !ownMirror && mirror === 'auto' : source === 'auto')
          ? '自动时，下载前向每条线路各取一小段比较快慢，失败或太慢时换下一条。'
          : '只从选定的线路下载，失败时可改回自动。'}
        {!ownMirror && !(viaGitHub && mirror === 'direct') && '镜像清单在官网维护，检查更新时会从官网获取。'}
        版本信息和校验值始终取自 GitHub，校验不符的安装包会被丢弃。
      </div>
    </section>
  );
};
