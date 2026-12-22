import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import type { UpdateSettings, UpdateStatus } from '../../api/types';
import { useUpdateStore } from '../../stores/useUpdateStore';

const OFFICIAL_REPO = 'muyangplus/inkcraft';
const MIRRORS = ['https://gh-proxy.com/', 'https://gh-proxy.org/', 'https://ghfast.top/'];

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
  const [enteringProxy, setEnteringProxy] = useState(false);

  useEffect(() => {
    void sync();
  }, [sync]);

  if (!status) return null;
  const { settings } = status;
  const busy = status.phase !== 'idle' || installing;
  const offer = status.latest_version ?? status.ready_version;
  const save = (changes: Partial<UpdateSettings>) => saveSettings(changes);
  const saveSource = async (changes: Partial<UpdateSettings>) => {
    const saved = await save(changes);
    if (saved) await check();
    return saved;
  };

  const otherRepo = customRepo || settings.repo !== OFFICIAL_REPO;
  const proxyMode = enteringProxy ? 'proxy' : settings.proxy_mode;
  const usesMirror = proxyMode === 'auto' || proxyMode === 'mirror';
  const otherMirror = customMirror || !MIRRORS.includes(settings.mirror_url);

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
        <div className="update-label">下载线路</div>
        <div className="update-fields">
          <select
            aria-label="下载线路"
            disabled={busy}
            value={proxyMode}
            onChange={(e) => {
              const mode = e.target.value as UpdateSettings['proxy_mode'];
              const needsAddress = mode === 'proxy' && !settings.proxy_url;
              setEnteringProxy(needsAddress);
              if (!needsAddress) void save({ proxy_mode: mode });
            }}
          >
            <option value="auto">自动</option>
            <option value="direct">仅连接 GitHub</option>
            <option value="mirror">仅使用加速代理</option>
            <option value="proxy">HTTP 代理</option>
          </select>
          {usesMirror && (
            <select
              aria-label="加速代理"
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
      {usesMirror && otherMirror && (
        <SettingText
          label="加速代理地址"
          placeholder="https://代理地址/"
          value={settings.mirror_url}
          disabled={busy}
          onSave={(mirror_url) => save({ mirror_url })}
        />
      )}
      {usesMirror && (
        <div className="update-hint">
          {proxyMode === 'auto' ? '先连接 GitHub，失败或太慢时改用加速代理。' : ''}
          第三方加速代理会知道你的 IP 地址和下载的文件。版本信息和校验值始终直接取自 GitHub，校验不符的安装包会被丢弃。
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
