import React, { useEffect, useState } from 'react';
import { PenLine, X } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { AiSettings } from '../../api/types';
import { recipientOf, useAiWritingStore } from '../../stores/useAiWritingStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { ConfirmButton } from '../common/ConfirmButton';

const CUSTOM = { openai: 'custom-openai', anthropic: 'custom-anthropic' } as const;

function serviceOf(settings: AiSettings): string {
  if (!settings.protocol) return '';
  const preset = settings.presets.find(
    (p) => p.protocol === settings.protocol && p.base_url === settings.base_url,
  );
  return preset?.id ?? CUSTOM[settings.protocol];
}

const AiSettingsForm: React.FC<{ settings: AiSettings }> = ({ settings }) => {
  const applySettings = useAiWritingStore((s) => s.applySettings);
  const [service, setService] = useState(() => serviceOf(settings));
  const [baseUrl, setBaseUrl] = useState(settings.base_url);
  const [model, setModel] = useState(settings.model);
  const [maxOutput, setMaxOutput] = useState(String(settings.max_output_tokens));
  // Only here, and gone when the dialog closes: never in a store or in the browser's storage
  const [apiKey, setApiKey] = useState('');
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const preset = settings.presets.find((p) => p.id === service);
  const protocol = preset?.protocol ?? (service === CUSTOM.anthropic ? 'anthropic' : 'openai');
  const maxTokens = Number(maxOutput);
  const validMax = Number.isInteger(maxTokens) && maxTokens >= 256 && maxTokens <= 65536;
  const moved =
    settings.protocol !== null &&
    (protocol !== settings.protocol || baseUrl.trim().replace(/\/+$/, '') !== settings.base_url);
  const dirty =
    settings.protocol === null ||
    moved ||
    model.trim() !== settings.model ||
    maxTokens !== settings.max_output_tokens ||
    apiKey !== '';
  const canSave = dirty && !busy && service !== '' && baseUrl.trim() !== '' && model.trim() !== '' && validMax;
  const missingKey = settings.key_required && !settings.has_key;

  const run = async (action: () => Promise<AiSettings>, after?: (next: AiSettings) => void) => {
    setBusy(true);
    setError(null);
    try {
      const next = await action();
      applySettings(next);
      after?.(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const save = () =>
    run(
      () =>
        restClient.putAiSettings({
          protocol,
          base_url: baseUrl.trim(),
          model: model.trim(),
          max_output_tokens: maxTokens,
          ...(apiKey ? { api_key: apiKey } : {}),
        }),
      (next) => {
        setApiKey('');
        setBaseUrl(next.base_url);
        setModel(next.model);
        setAgreed(false);
      },
    );

  return (
    <div className="modal-body">
      <div className="update-hint">
        使用你自己在服务商处开通的账号。密钥只保存在这台电脑的数据目录，不会显示出来，也不会写进日志和诊断信息。
      </div>

      <label className="ctrl-row">
        <span className="ctrl-label">服务商</span>
        <select
          value={service}
          disabled={busy}
          onChange={(e) => {
            const next = settings.presets.find((p) => p.id === e.target.value);
            setService(e.target.value);
            setBaseUrl(next?.base_url ?? '');
            setApiKey('');
          }}
        >
          <option value="" disabled>
            请选择
          </option>
          {settings.presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
          <option value={CUSTOM.openai}>其他：OpenAI 兼容接口</option>
          <option value={CUSTOM.anthropic}>其他：Anthropic Messages 接口</option>
        </select>
      </label>

      {service !== '' && (
        <>
          <label className="ctrl-row">
            <span className="ctrl-label">接口地址</span>
            <input
              type="text"
              className="mono"
              value={baseUrl}
              disabled={busy}
              placeholder={protocol === 'openai' ? 'https://服务商地址/v1' : 'https://服务商地址'}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => {
                setBaseUrl(e.target.value);
                if (preset) setService(CUSTOM[protocol]);
              }}
            />
          </label>
          <label className="ctrl-row">
            <span className="ctrl-label">模型名</span>
            <input
              type="text"
              className="mono"
              value={model}
              disabled={busy}
              placeholder="照服务商文档里的写法填写"
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => setModel(e.target.value)}
            />
          </label>
          <div className="ctrl-row">
            <label className="ctrl-label" htmlFor="ai-key">
              <span>密钥（API Key）</span>
              <span>{settings.has_key && !moved ? '已设置' : '未设置'}</span>
            </label>
            <div className="row-gap">
              <input
                id="ai-key"
                type="password"
                className="mono"
                value={apiKey}
                disabled={busy}
                placeholder={settings.has_key && !moved ? '留空则继续使用已保存的密钥' : '在此粘贴密钥'}
                autoComplete="off"
                data-1p-ignore
                data-lpignore="true"
                onChange={(e) => setApiKey(e.target.value)}
              />
              {settings.has_key && (
                <ConfirmButton
                  className="btn btn-danger-outline"
                  confirmLabel="再点一次清除"
                  disabled={busy}
                  onConfirm={() => void run(restClient.deleteAiKey)}
                >
                  清除密钥
                </ConfirmButton>
              )}
            </div>
            {moved && settings.has_key && (
              <div className="update-hint">更换服务商或接口地址后，原来的密钥会被删除，需要重新填写并确认。</div>
            )}
            {settings.key_is_private === false && !moved && (
              <div className="update-hint">
                这台电脑上密钥文件没有单独的访问限制，能打开数据目录的其他账户可能读到它。
              </div>
            )}
          </div>
          <label className="ctrl-row">
            <span className="ctrl-label">最长输出（token，256–65536，含模型的思考过程）</span>
            <input
              type="number"
              min={256}
              max={65536}
              step={256}
              value={maxOutput}
              disabled={busy}
              onChange={(e) => setMaxOutput(e.target.value)}
            />
          </label>
          <div className="row-between">
            <div className="update-hint is-error" role="alert">
              {error}
            </div>
            <button
              type="button"
              className={`btn ${dirty ? 'btn-primary' : ''}`}
              disabled={!canSave}
              onClick={() => void save()}
            >
              {dirty ? '保存设置' : '设置已保存'}
            </button>
          </div>
        </>
      )}

      {settings.request_url && !dirty && (
        <section className="ai-consent" aria-label="发送确认">
          <div className="update-label">{settings.confirmed ? '已确认发送' : '启用前请确认'}</div>
          <div className="update-hint">
            每次点「生成」时，你写的要求和所选文稿（未选中时是全文）会发送到：
            <div className="mono ai-address">{settings.request_url}</div>
            {settings.is_local
              ? '这是本机上的程序；它是否再转发到别处，取决于那个程序的设置。'
              : `之后由 ${recipientOf(settings)} 按它自己的条款处理，并可能向你的账号收费。`}
          </div>
          {settings.confirmed ? (
            <div className="row-between">
              <span className="update-hint" role="status">
                {missingKey ? '还需要填写密钥才能使用' : 'AI 写作已启用'}
              </span>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void run(() => restClient.putAiConsent(false, settings.request_url!))}
              >
                停用 AI 写作
              </button>
            </div>
          ) : (
            <>
              <label className="ai-agree">
                <input
                  type="checkbox"
                  checked={agreed}
                  disabled={busy}
                  onChange={(e) => setAgreed(e.target.checked)}
                />
                我知道文稿和要求会发送给上面的地址，并可能产生费用
              </label>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!agreed || busy || missingKey}
                onClick={() => void run(() => restClient.putAiConsent(true, settings.request_url!))}
              >
                {missingKey ? '请先填写密钥' : '确认并启用'}
              </button>
            </>
          )}
        </section>
      )}
    </div>
  );
};

export const AiSettingsModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'ai-settings');
  const openModal = useViewportStore((s) => s.openModal);
  const settings = useAiWritingStore((s) => s.settings);
  const settingsError = useAiWritingStore((s) => s.settingsError);
  const loadSettings = useAiWritingStore((s) => s.loadSettings);

  useEffect(() => {
    if (isOpen) void loadSettings();
  }, [isOpen, loadSettings]);

  if (!isOpen) return null;
  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="AI 写作设置"
      onClick={() => openModal(null)}
    >
      <div className="modal-box" style={{ width: 520 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <PenLine size={15} /> AI 写作设置
          </div>
          <button type="button" className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        {settings && !settingsError ? (
          <AiSettingsForm settings={settings} />
        ) : (
          <div className="modal-body">
            <div className={`update-hint ${settingsError ? 'is-error' : ''}`} role="status">
              {settingsError ?? '正在读取设置…'}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
