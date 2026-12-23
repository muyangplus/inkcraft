import React, { useState } from 'react';
import { ClipboardCopy, Footprints, Keyboard, LifeBuoy } from 'lucide-react';
import type { HealthResponse } from '../../api/types';
import { useGuideStore } from '../../stores/useGuideStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { buildDiagnostics } from '../../utils/diagnostics';

export const HelpCard: React.FC<{ health: HealthResponse | null }> = ({ health }) => {
  const openModal = useViewportStore((s) => s.openModal);
  const pushToast = useViewportStore((s) => s.pushToast);
  // Shown for copying by hand when the browser refuses clipboard access
  const [fallbackText, setFallbackText] = useState<string | null>(null);

  const openGuide = () => {
    openModal(null);
    useGuideStore.getState().reopen();
  };

  const copyDiagnostics = async () => {
    const text = buildDiagnostics(health, useMachineStore.getState());
    try {
      await navigator.clipboard.writeText(text);
      setFallbackText(null);
      pushToast('已复制诊断信息，可直接粘贴到问题反馈中', 'success');
    } catch {
      setFallbackText(text);
      pushToast('浏览器不允许自动复制，请手动选中下方文字复制', 'warn');
    }
  };

  return (
    <div className="about-switch-card" style={{ display: 'block' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <LifeBuoy size={16} style={{ color: 'var(--text-muted)', marginTop: 2, flexShrink: 0 }} />
        <div style={{ flex: 1 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>帮助与反馈</div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
            反馈问题时请附上诊断信息，其中只有版本、系统和写字机状态，不含文件名、路径和文稿内容。运行日志在数据目录的{' '}
            <code className="mono">logs</code> 文件夹中，可能带有文件名，发送前请先检查。
          </div>
          <div className="row-gap" style={{ marginTop: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-sm" onClick={() => void copyDiagnostics()}>
              <ClipboardCopy size={13} /> 复制诊断信息
            </button>
            <button type="button" className="btn btn-sm" onClick={() => openModal('shortcuts')}>
              <Keyboard size={13} /> 查看快捷键 <kbd>?</kbd>
            </button>
            <button type="button" className="btn btn-sm" onClick={openGuide}>
              <Footprints size={13} /> 打开首次使用引导
            </button>
          </div>
          {fallbackText && <pre className="mono diagnostics-text">{fallbackText}</pre>}
        </div>
      </div>
    </div>
  );
};
