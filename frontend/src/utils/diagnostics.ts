import type { HealthResponse, MachineProfile } from '../api/types';
import type { MachineStoreState } from '../stores/useMachineStore';
import { MACHINE_STATE_LABEL } from './machineLabels';

const PEN_MODE_LABEL: Record<MachineProfile['pen']['mode'], string> = {
  servo: '舵机',
  z: 'Z 轴',
  laser: '激光',
};

/**
 * Plain-text environment summary for a public bug report.
 *
 * It must stay free of personal data: no file or document names, paths, profile names, ports or
 * alarm messages (which may quote any of them).
 */
export function buildDiagnostics(health: HealthResponse | null, machine: MachineStoreState): string {
  const profile = machine.getActiveProfile();
  const connected = machine.machineState !== 'DISCONNECTED';
  const lines = [
    `墨迹工坊版本：${health ? health.version : '未知（无法连接后端）'}`,
    `操作系统：${health?.os ?? '未知'}`,
    `Python：${health?.python ?? '未知'}`,
    `显卡：${health?.gpu.available ? health.gpu.name || 'CUDA GPU' : '未检测到 NVIDIA 显卡'}`,
    `浏览器：${navigator.userAgent}`,
    `窗口：${window.innerWidth}×${window.innerHeight}，缩放 ${Math.round(window.devicePixelRatio * 100)}%`,
    `写字机：${MACHINE_STATE_LABEL[machine.machineState]}${connected ? `，GRBL ${machine.grblState}` : ''}${machine.mock ? '（仿真）' : ''}`,
    `机台参数：${PEN_MODE_LABEL[profile.pen.mode]}抬落笔，${profile.workspace_mm.x}×${profile.workspace_mm.y} mm，波特率 ${profile.baud}${profile.legacy_grbl ? '，GRBL 0.9 兼容' : ''}`,
  ];
  if (machine.alarmCode !== null) lines.push(`报警代码：${machine.alarmCode}`);
  return lines.join('\n');
}
