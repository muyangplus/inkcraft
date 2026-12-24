import React, { useEffect, useState } from 'react';
import { Bot, Cpu, FlaskConical, PenLine, Radio, Settings2, X } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { HealthResponse } from '../../api/types';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore, type SettingsTab } from '../../stores/useViewportStore';
import { UpdateCard } from './UpdateCard';
import { setDemoMode } from '../../utils/demoMode';
import { AppearanceCard } from './AppearanceCard';
import { BackupCard } from './BackupCard';
import { HelpCard } from './HelpCard';
import { StorageCard } from './StorageCard';
import { ReminderCard } from './ReminderCard';

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: 'general', label: '外观与提醒' },
  { id: 'machine', label: '仿真与演示' },
  { id: 'ai', label: 'AI' },
  { id: 'data', label: '备份' },
  { id: 'about', label: '更新与帮助' },
];

export const AboutSettingsModal: React.FC = () => {
  const activeModal = useViewportStore((s) => s.activeModal);
  const openModal = useViewportStore((s) => s.openModal);
  const tab = useViewportStore((s) => s.settingsTab);
  const openSettings = useViewportStore((s) => s.openSettings);
  const appMode = useViewportStore((s) => s.appMode);
  const pushToast = useViewportStore((s) => s.pushToast);

  const machineState = useMachineStore((s) => s.machineState);
  const mock = useMachineStore((s) => s.mock);
  const setMock = useMachineStore((s) => s.setMock);

  const [health, setHealth] = useState<HealthResponse | null>(null);

  const isOpen = activeModal === 'about';
  const isConnected = machineState !== 'DISCONNECTED' && machineState !== 'ERROR';
  const isJobLocked =
    machineState === 'RUNNING' ||
    machineState === 'HOLDING' ||
    machineState === 'PAUSED' ||
    machineState === 'PEN_CHANGE' ||
    machineState === 'PAPER_CHANGE';

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    void restClient
      .health()
      .then((res) => {
        if (!cancelled) setHealth(res);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const handleToggleMock = (enabled: boolean) => {
    if (isConnected) {
      pushToast('请先在写字机面板断开连接，再切换仿真模式', 'warn');
      return;
    }
    setMock(enabled);
    if (enabled) {
      pushToast('已开启仿真模式，可在写字机面板连接内置仿真机', 'info');
    } else {
      pushToast('已关闭 GRBL 仿真模式，切换为真实 USB 串口连接', 'success');
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="设置" onClick={() => openModal(null)}>
      <div className="modal-box settings-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Settings2 size={15} />
            设置
          </div>
          <button className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="settings-tabs">
          <div className="seg-group seg-fill" role="group" aria-label="设置分类">
            {TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`seg-btn ${tab === t.id ? 'active' : ''}`}
                aria-pressed={tab === t.id}
                onClick={() => openSettings(t.id)}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        <div key={tab} className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {tab === 'general' && (
            <>
              <AppearanceCard />
              <ReminderCard />
            </>
          )}
          {tab === 'machine' && (
            <>
              {/* GRBL Mock Simulation Switch */}
              <div className={`about-switch-card ${mock ? 'active' : ''}`}>
                <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flex: 1 }}>
                  <Radio
                    size={16}
                    style={{
                      color: mock ? 'var(--state-warn)' : 'var(--text-muted)',
                      marginTop: 2,
                      flexShrink: 0,
                    }}
                  />
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
                      GRBL 仿真模式（Mock GRBL）
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
                      免硬件仿真调试开关：开启后无需连接真实写字机串口，使用内置 GRBL 1.1 运动学仿真器测试点动、设 0 点、外框巡边与书写流程。
                      {isConnected ? '（当前已连接机台，断开后可切换）' : ''}
                    </div>
                  </div>
                </div>
                <label
                  className="switch"
                  title={isConnected ? '请先断开当前 GRBL 连接后再切换' : '开启或关闭 GRBL 免硬件仿真模式'}
                >
                  <input
                    type="checkbox"
                    checked={mock}
                    disabled={isConnected}
                    onChange={(e) => handleToggleMock(e.target.checked)}
                  />
                  <span className="switch-slider amber" />
                </label>
              </div>

              {/* Demo Mode Secondary Switch */}
              <div className={`about-switch-card ${appMode === 'demo' ? 'active' : ''}`}>
                <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flex: 1 }}>
                  <FlaskConical
                    size={16}
                    style={{
                      color: appMode === 'demo' ? 'var(--accent-primary)' : 'var(--text-muted)',
                      marginTop: 2,
                      flexShrink: 0,
                    }}
                  />
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
                      演示模式（Demo Mode）
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
                      默认关闭以保持纯净工作台（仅标准空白 A4 与个人笔迹/底稿）。开启后画布仍保持空白，但在左侧面板按需解锁内置演示纸张、参数预设、样例文档与 Mock 仿真机台。
                    </div>
                  </div>
                </div>
                <label className="switch" title={isJobLocked ? '任务执行中禁止切换' : '开启或关闭演示模式'}>
                  <input
                    type="checkbox"
                    checked={appMode === 'demo'}
                    disabled={isJobLocked}
                    onChange={(e) => setDemoMode(e.target.checked)}
                  />
                  <span className="switch-slider" />
                </label>
              </div>
            </>
          )}
          {tab === 'ai' && (
            <>
              <div className="about-switch-card">
                <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flex: 1 }}>
                  <PenLine size={16} style={{ color: 'var(--text-muted)', marginTop: 2, flexShrink: 0 }} />
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>AI 写作</div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
                      用你自己的模型服务起草、改写和校对文稿。默认关闭，填好服务商和密钥并确认后才会发送内容。
                    </div>
                  </div>
                </div>
                <button type="button" className="btn btn-sm" onClick={() => openModal('ai-settings')}>
                  AI 写作设置
                </button>
              </div>

              {/* MCP address for AI assistants */}
              <div className="about-switch-card">
                <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flex: 1 }}>
                  <Bot size={16} style={{ color: 'var(--text-muted)', marginTop: 2, flexShrink: 0 }} />
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
                      接入 AI 助手（MCP）
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
                      在 Claude Code、Cursor 等支持 MCP 的软件里添加地址{' '}
                      <code className="mono" style={{ color: 'var(--text-primary)', userSelect: 'all' }}>
                        {window.location.origin}/mcp
                      </code>
                      ，AI 就能帮你建文稿、排版和预览。AI 可以暂停和急停，但不能启动书写或移动写字机。
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
          {tab === 'data' && (
            <>
              <BackupCard />
              <StorageCard />
            </>
          )}
          {tab === 'about' && (
            <>
              {/* Brand Summary */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: 14,
                  borderRadius: 12,
                  background: 'var(--bg-subtle)',
                  border: '1px solid var(--border-default)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <div className="brand-mark" style={{ width: 38, height: 38, borderRadius: 11 }}>
                    墨
                  </div>
                  <div>
                    <div style={{ fontSize: 14.5, fontWeight: 700, color: 'var(--text-primary)' }}>
                      墨迹工坊 · InkCraft
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                      多书写者笔迹排版与 GRBL 写字机上位机
                    </div>
                  </div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div className="mono" style={{ fontSize: 12, fontWeight: 700, color: 'var(--accent-primary)' }}>
                    {health ? `v${health.version}` : '版本未知'}
                  </div>
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                    Contract v{health?.contract_version ?? 1}
                  </div>
                </div>
              </div>

              <UpdateCard />

              {/* Hardware / GPU Capabilities */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '9px 12px',
                  borderRadius: 10,
                  background: 'var(--bg-input)',
                  border: '1px solid var(--border-subtle)',
                  fontSize: 12,
                  color: 'var(--text-secondary)',
                }}
              >
                <Cpu size={14} style={{ color: 'var(--accent-primary)', flexShrink: 0 }} />
                <span>
                  本地推理算力：
                  <strong style={{ color: 'var(--text-primary)' }}>
                    {health?.gpu?.available
                      ? `${health.gpu.name || 'CUDA GPU'} (${health.gpu.vram_free_mb ?? '?'} MB 可用显存)`
                      : 'CPU 离线解析与单线合成模式'}
                  </strong>
                </span>
              </div>

              <HelpCard health={health} />
            </>
          )}
        </div>
      </div>
    </div>
  );
};
