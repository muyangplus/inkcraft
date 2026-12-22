import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import type { UpdateSettings, UpdateStatus } from '../../api/types';
import { useMachineStore } from '../../stores/useMachineStore';
import { useUpdateStore } from '../../stores/useUpdateStore';
import { ConfirmButton } from '../common/ConfirmButton';
import { ReleaseNotes } from './ReleaseNotes';

const OFFICIAL_REPO = 'muyangplus/inkcraft';
const MIRRORS = ['https://gh-proxy.com/', 'https://ghfast.top/'];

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
  const { sync, saveSettings, check, download, install } = useUpdateStore.getState();
  const jobActive = useMachineStore((s) => s.activeJobId !== null);
  const connected = useMachineStore((s) => s.machineState !== 'DISCONNECTED');
  // Fields that only exist once chosen: nothing is saved until there is an address
  const [customRepo, setCustomRepo] = useState(false);
  const [customMirror, setCustomMirror] = useState(false);
  const [enteringProxy, setEnteringProxy] = useState(false);

  useEffect(() => {
    void sync();
  }, [sync]);

  if (!status) return null;
  const { settings, install_blocked: blocked, ready_version: ready, latest_version: latest } = status;
  const busy = status.phase !== 'idle' || installing;
  const canInstall = ready !== null && (latest === null || latest === ready);
  const save = (changes: Partial<UpdateSettings>) => saveSettings(changes);
  const saveSource = async (changes: Partial<UpdateSettings>) => {
    const saved = await save(changes);
    if (saved) await check();
    return saved;
  };

  const otherRepo = customRepo || settings.repo !== OFFICIAL_REPO;
  const proxyMode = enteringProxy ? 'proxy' : settings.proxy_mode;
  const otherMirror = customMirror || !MIRRORS.includes(settings.mirror_url);
  const installHint = jobActive
    ? '书写结束后才能更新'
    : connected
      ? '更新会重启程序，请先断开写字机'
      : '重启程序并安装更新';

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
          {!blocked && latest && !canInstall && status.has_package && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={busy || jobActive}
              title={jobActive ? '书写结束后才能下载' : '下载并校验，不会马上安装'}
              onClick={() => void download()}
            >
              下载更新
            </button>
          )}
          {canInstall && (
            <ConfirmButton
              className="btn btn-sm btn-primary"
              confirmLabel="确认重启？"
              disabled={busy || jobActive || connected}
              title={installHint}
              onConfirm={() => void install()}
            >
              重启并更新
            </ConfirmButton>
          )}
        </div>
      </div>

      {canInstall && connected && <div className="update-hint">断开写字机后才能重启并更新。</div>}
      {canInstall && status.waits_for_job && (
        <div className="update-hint">有未写完的作业，自动更新会等它写完；也可以现在手动更新，断点会保留。</div>
      )}
      {status.last_result && !status.last_result.ok && (
        <div className="update-hint is-error">
          上次更新到 {status.last_result.version} 失败，已保留原版本：{status.last_result.message}
        </div>
      )}
      {blocked && latest && (
        <div className="update-hint">
          {blocked === 'source'
            ? '当前是源码安装，不能自动更新，请从发布页下载，或用 git pull 更新后重新构建前端。'
            : '请用「启动墨迹工坊.bat」启动，才能自动安装更新。'}
        </div>
      )}

      {status.releases.length > 0 && (
        <div className="update-releases" tabIndex={0} aria-label="更新内容">
          {status.releases.map((release, i) => (
            <details key={release.version} open={i === 0}>
              <summary>
                <strong>{release.version}</strong>
                {release.prerelease && <span className="update-tag">预发布</span>}
                {release.published_at && <span>{new Date(release.published_at).toLocaleDateString()}</span>}
              </summary>
              <ReleaseNotes markdown={release.notes} />
              <a href={release.url} target="_blank" rel="noreferrer">
                在 GitHub 上查看
              </a>
            </details>
          ))}
        </div>
      )}

      <SettingSwitch
        label="自动检查更新"
        hint="启动时和之后每 6 小时检查一次，书写时不检查。"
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
        <div className="update-label">更新来源</div>
        <div className="update-fields">
          <select
            aria-label="更新来源"
            disabled={busy}
            value={otherRepo ? 'custom' : 'official'}
            onChange={(e) => {
              const custom = e.target.value === 'custom';
              setCustomRepo(custom);
              if (!custom && settings.repo !== OFFICIAL_REPO) void saveSource({ repo: OFFICIAL_REPO });
            }}
          >
            <option value="official">官方仓库（GitHub）</option>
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
            onSave={(repo) => saveSource({ repo })}
          />
          <div className="update-hint">更新会替换本机程序，请只填写你信任的仓库。</div>
        </>
      )}

      <div className="update-row">
        <div className="update-label">代理源</div>
        <div className="update-fields">
          <select
            aria-label="代理源"
            disabled={busy}
            value={proxyMode}
            onChange={(e) => {
              const mode = e.target.value as UpdateSettings['proxy_mode'];
              const needsAddress = mode === 'proxy' && !settings.proxy_url;
              setEnteringProxy(needsAddress);
              if (!needsAddress) void save({ proxy_mode: mode });
            }}
          >
            <option value="direct">不使用（跟随系统代理）</option>
            <option value="mirror">下载加速镜像</option>
            <option value="proxy">HTTP 代理</option>
          </select>
          {proxyMode === 'mirror' && (
            <select
              aria-label="加速镜像"
              disabled={busy}
              value={otherMirror ? 'custom' : settings.mirror_url}
              onChange={(e) => {
                const custom = e.target.value === 'custom';
                setCustomMirror(custom);
                if (!custom) void save({ mirror_url: e.target.value });
              }}
            >
              {MIRRORS.map((url) => (
                <option key={url} value={url}>
                  {new URL(url).host}
                </option>
              ))}
              <option value="custom">自定义</option>
            </select>
          )}
        </div>
      </div>
      {proxyMode === 'mirror' && otherMirror && (
        <SettingText
          label="加速镜像地址"
          placeholder="https://镜像地址/"
          value={settings.mirror_url}
          disabled={busy}
          onSave={(mirror_url) => save({ mirror_url })}
        />
      )}
      {proxyMode === 'mirror' && (
        <div className="update-hint">
          只用于下载安装包，失败时改为直接下载。版本信息和校验值始终直接取自 GitHub，校验不符的安装包会被丢弃。
        </div>
      )}
      {proxyMode === 'proxy' && (
        <SettingText
          label="HTTP 代理地址"
          placeholder="http://127.0.0.1:7890"
          value={settings.proxy_url}
          disabled={busy}
          onSave={async (proxy_url) => {
            const saved = await save({ proxy_mode: 'proxy', proxy_url });
            if (saved) setEnteringProxy(false);
            return saved;
          }}
        />
      )}
    </section>
  );
};
