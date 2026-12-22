import React from 'react';
import { AlertTriangle, RotateCcw, ShieldAlert, Unlock } from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';

export const EstopRecoveryBanner: React.FC = () => {
  const machineState = useMachineStore((s) => s.machineState);
  const alarmCode = useMachineStore((s) => s.alarmCode);
  const lastAlarmMessage = useMachineStore((s) => s.lastAlarmMessage);
  const unlock = useMachineStore((s) => s.unlock);
  const zeroXY = useMachineStore((s) => s.zeroXY);
  const busyAction = useMachineStore((s) => s.busyAction);
  const recoverable = useMachineStore((s) => s.recoverableJob !== null);

  if (machineState === 'ESTOPPED') {
    return (
      <div className="alert-banner" role="alert">
        <div className="row-gap">
          <ShieldAlert size={15} />
          <span>
            <strong>已触发紧急停止（0x18 软复位 + 强制抬笔）</strong> — 步进位置可能已丢失。
            请先清理笔头与纸张障碍并解锁，把笔尖移到纸张左上角重新设 0 点，之后才能从断点续写。
          </span>
        </div>
        <div className="row-gap">
          <button
            className="btn btn-sm btn-warn"
            disabled={busyAction === 'unlock'}
            onClick={() => void unlock()}
          >
            <Unlock size={12} /> $X 解除锁定
          </button>
          {/* Zeroing where the pen stopped would shift the rest of an interrupted page. */}
          {!recoverable && (
            <button
              className="btn btn-sm"
              disabled={busyAction === 'unlock'}
              onClick={async () => {
                await unlock();
                await zeroXY();
              }}
            >
              <RotateCcw size={12} /> 解锁并设当前点为原点
            </button>
          )}
        </div>
      </div>
    );
  }

  if (machineState === 'ALARM' || machineState === 'ERROR') {
    return (
      <div className="alert-banner" role="alert">
        <div className="row-gap">
          <AlertTriangle size={15} />
          <span>
            <strong>
              {machineState === 'ALARM'
                ? `GRBL 机台告警 (${alarmCode ?? 'ALARM'})`
                : '串口通信错误'}
            </strong>
            {lastAlarmMessage ? ` — ${lastAlarmMessage}` : ' — 请检查限位开关或串口连接状态。'}
          </span>
        </div>
        {machineState === 'ALARM' && (
          <button
            className="btn btn-sm btn-warn"
            disabled={busyAction === 'unlock'}
            onClick={() => void unlock()}
          >
            <Unlock size={12} /> $X 解除告警
          </button>
        )}
      </div>
    );
  }

  return null;
};
