import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, Copy, Send, Terminal, Trash2 } from 'lucide-react';
import { telemetrySocket } from '../../api/telemetrySocket';
import { telemetryBus, type SerialLogEntry } from '../../stores/telemetryBus';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';

function formatTime(ts: number): string {
  const d = new Date(ts);
  return d.toTimeString().slice(0, 8);
}

export const SerialDrawer: React.FC = () => {
  const machineState = useMachineStore((s) => s.machineState);
  const sendRawCommand = useMachineStore((s) => s.sendRawCommand);
  const busyAction = useMachineStore((s) => s.busyAction);

  const serialDrawerOpen = useViewportStore((s) => s.serialDrawerOpen);
  const setSerialDrawerOpen = useViewportStore((s) => s.setSerialDrawerOpen);
  const pushToast = useViewportStore((s) => s.pushToast);

  const [filterPolling, setFilterPolling] = useState(true);
  const [logs, setLogs] = useState<SerialLogEntry[]>([]);
  const [serialCmd, setSerialCmd] = useState('');
  const logBodyRef = useRef<HTMLDivElement>(null);

  const canSendRaw =
    machineState === 'IDLE' ||
    machineState === 'PAUSED' ||
    machineState === 'PEN_CHANGE' ||
    machineState === 'PAPER_CHANGE' ||
    machineState === 'ALARM' ||
    machineState === 'ESTOPPED';

  // Subscribe to serial logs only when drawer is open (100ms throttled refresh)
  useEffect(() => {
    telemetrySocket.setSerialLogSubscription(serialDrawerOpen);
    if (!serialDrawerOpen) return;

    setLogs([...telemetryBus.getSerialLogs()]);
    let dirty = false;
    const unsub = telemetryBus.subscribeSerial(() => {
      dirty = true;
    });
    const timer = window.setInterval(() => {
      if (dirty) {
        dirty = false;
        setLogs([...telemetryBus.getSerialLogs()]);
      }
    }, 100);
    return () => {
      unsub();
      window.clearInterval(timer);
    };
  }, [serialDrawerOpen]);

  useEffect(() => {
    if (serialDrawerOpen && logBodyRef.current) {
      logBodyRef.current.scrollTop = logBodyRef.current.scrollHeight;
    }
  }, [logs, serialDrawerOpen]);

  if (!serialDrawerOpen) return null;

  const filteredLogs = filterPolling
    ? logs.filter((l) => l.line.trim() !== '?' && !l.line.startsWith('<'))
    : logs;

  return (
    <div className="serial-drawer">
      <div className="serial-head">
        <div className="row-gap">
          <Terminal size={12} />
          <span>串口日志（最近 500 条）</span>
        </div>
        <div className="row-gap">
          <label className="row-gap" style={{ cursor: 'pointer', fontSize: 12 }}>
            <input
              type="checkbox"
              checked={filterPolling}
              onChange={(e) => setFilterPolling(e.target.checked)}
            />
            隐藏状态轮询
          </label>
          <button
            className="btn btn-xs"
            onClick={() => {
              const text = filteredLogs
                .map((l) => `[${formatTime(l.ts)}] ${l.dir.toUpperCase()} ${l.line}`)
                .join('\n');
              void navigator.clipboard?.writeText(text);
              pushToast('已复制串口日志到剪贴板', 'info');
            }}
          >
            <Copy size={11} /> 复制
          </button>
          <button
            className="btn btn-xs"
            onClick={() => {
              telemetryBus.clearSerialLogs();
              setLogs([]);
            }}
          >
            <Trash2 size={11} /> 清空
          </button>
          <button className="btn btn-xs" onClick={() => setSerialDrawerOpen(false)}>
            <ChevronDown size={12} /> 收起
          </button>
        </div>
      </div>
      <div className="serial-body mono" ref={logBodyRef}>
        {filteredLogs.length === 0 ? (
          <div className="log-empty">还没有通信记录。连接写字机后会在这里显示。</div>
        ) : (
          filteredLogs.map((l) => {
            const cls =
              l.line.includes('ALARM') || l.line.includes('error') || l.line.includes('estop')
                ? 'log-err'
                : l.dir === 'tx'
                  ? 'log-tx'
                  : l.dir === 'rx'
                    ? 'log-rx'
                    : 'log-warn';
            return (
              <div key={l.id} className={cls}>
                <span className="log-time">{formatTime(l.ts)}</span>
                <span style={{ opacity: 0.75, marginRight: 6 }}>{l.dir.toUpperCase()}</span>
                <span>{l.line}</span>
              </div>
            );
          })
        )}
      </div>
      <div className="serial-cmd-bar">
        <input
          type="text"
          className="mono"
          placeholder={
            canSendRaw
              ? '输入 GRBL / G-code 指令回车发送，如 $$、$H、G92 X0 Y0、G0 X0 Y0'
              : '连接写字机后才能发送指令'
          }
          disabled={!canSendRaw}
          value={serialCmd}
          onChange={(e) => setSerialCmd(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && serialCmd.trim() && canSendRaw) {
              e.preventDefault();
              const cmd = serialCmd.trim();
              setSerialCmd('');
              void sendRawCommand(cmd);
            }
          }}
        />
        <button
          type="button"
          className="btn btn-xs btn-primary"
          disabled={!canSendRaw || !serialCmd.trim() || busyAction === 'rawCmd'}
          onClick={() => {
            const cmd = serialCmd.trim();
            if (!cmd) return;
            setSerialCmd('');
            void sendRawCommand(cmd);
          }}
        >
          <Send size={11} /> 发送
        </button>
      </div>
    </div>
  );
};
