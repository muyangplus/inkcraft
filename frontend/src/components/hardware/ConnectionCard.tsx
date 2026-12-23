import React from 'react';
import { Plug, RefreshCw, Ruler, Settings, Unplug } from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';

export const ConnectionCard: React.FC = () => {
  const machineState = useMachineStore((s) => s.machineState);
  const ports = useMachineStore((s) => s.ports);
  const selectedPort = useMachineStore((s) => s.selectedPort);
  const baud = useMachineStore((s) => s.baud);
  const profiles = useMachineStore((s) => s.profiles);
  const activeProfileId = useMachineStore((s) => s.activeProfileId);
  const mock = useMachineStore((s) => s.mock);
  const busyAction = useMachineStore((s) => s.busyAction);

  const fetchPorts = useMachineStore((s) => s.fetchPorts);
  const setSelectedPort = useMachineStore((s) => s.setSelectedPort);
  const setMock = useMachineStore((s) => s.setMock);
  const setBaud = useMachineStore((s) => s.setBaud);
  const setActiveProfileId = useMachineStore((s) => s.setActiveProfileId);
  const connect = useMachineStore((s) => s.connect);
  const disconnect = useMachineStore((s) => s.disconnect);

  const openModal = useViewportStore((s) => s.openModal);

  const isConnected = machineState !== 'DISCONNECTED' && machineState !== 'ERROR';
  const canDisconnect =
    isConnected &&
    machineState !== 'RUNNING' &&
    machineState !== 'JOGGING' &&
    machineState !== 'FRAMING';

  const activeProfile =
    profiles.find((p) => p.profile_id === activeProfileId) ??
    useMachineStore.getState().getActiveProfile();

  return (
    <div className="section-card">
      <div className="section-head">
        <span>连接</span>
        <div className="row-gap" style={{ gap: 5 }}>
          <button
            className="btn btn-xs"
            disabled={isConnected}
            onClick={() => void fetchPorts()}
            title="刷新可用 USB 串口列表"
            aria-label="刷新串口列表"
          >
            <RefreshCw size={13} />
          </button>
          <button
            className="btn btn-xs"
            onClick={() => openModal('machine-profile')}
            title="配置舵机/步进Z轴抬笔、行程与速度"
          >
            <Settings size={13} /> 机器参数
          </button>
          <button
            className="btn btn-xs"
            onClick={() => openModal('calibration')}
            title="校准书写尺寸，试写选出合适的落笔高度与速度"
          >
            <Ruler size={13} /> 校准
          </button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 90px', gap: 6 }}>
        <select
          aria-label="串口"
          disabled={isConnected}
          value={mock ? 'MOCK' : selectedPort}
          onChange={(e) => {
            const port = e.target.value;
            setMock(port === 'MOCK');
            if (port !== 'MOCK') setSelectedPort(port);
          }}
        >
          <option value="auto">
            自动识别串口
            {ports.find((p) => p.recommended)
              ? ` → ${ports.find((p) => p.recommended)?.device}`
              : '（CH340 / CP210x…）'}
          </option>
          {ports
            .filter((p) => p.device !== 'MOCK')
            .map((p) => (
            <option key={p.device} value={p.device}>
              {p.recommended ? '★ ' : ''}
              {p.device} {p.adapter || p.description ? `(${p.adapter || p.description})` : ''}
            </option>
          ))}
          <option value="MOCK">仿真机（不驱动真实写字机）</option>
        </select>

        <select
          className="mono"
          aria-label="波特率"
          disabled={isConnected}
          value={baud}
          onChange={(e) => setBaud(Number(e.target.value))}
        >
          <option value={115200}>115200</option>
          <option value={250000}>250000</option>
          <option value={57600}>57600</option>
        </select>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) auto', gap: 6 }}>
        <select
          aria-label="机器档案"
          disabled={isConnected}
          value={activeProfileId}
          onChange={(e) => setActiveProfileId(e.target.value)}
        >
          {profiles.map((p) => (
            <option key={p.profile_id} value={p.profile_id}>
              {p.name}
            </option>
          ))}
        </select>

        {!isConnected ? (
          <button
            className="btn btn-primary"
            data-panel-focus
            disabled={busyAction === 'connect'}
            onClick={() => void connect()}
          >
            <Plug size={12} /> {busyAction === 'connect' ? '连接中…' : '连接'}
          </button>
        ) : (
          <button
            className="btn"
            disabled={!canDisconnect || busyAction === 'disconnect'}
            title={!canDisconnect ? '运动进行中，请先停止再断开连接' : '断开串口连接'}
            onClick={() => void disconnect()}
          >
            <Unplug size={12} /> 断开
          </button>
        )}
      </div>

      <div className="section-subtitle mono">
        {activeProfile.pen.mode === 'servo'
          ? `舵机 ${activeProfile.pen.servo_up}/${activeProfile.pen.servo_down} · 延时 ${activeProfile.pen.dwell_ms}ms`
          : activeProfile.pen.mode === 'laser'
            ? `激光 M3 S${activeProfile.pen.laser_power} / M5`
            : `步进 Z ${activeProfile.pen.z_up_mm}/${activeProfile.pen.z_down_mm}mm`}{' '}
        · 幅面 {activeProfile.workspace_mm.x}×{activeProfile.workspace_mm.y}mm
      </div>
    </div>
  );
};
