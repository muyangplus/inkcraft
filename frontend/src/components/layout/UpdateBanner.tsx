import React from 'react';
import { Download } from 'lucide-react';
import { useMachineStore } from '../../stores/useMachineStore';
import { useUpdateStore } from '../../stores/useUpdateStore';
import { useViewportStore } from '../../stores/useViewportStore';

/** Tells about a new version once. Hidden while writing, so it never moves the controls then. */
export const UpdateBanner: React.FC = () => {
  const status = useUpdateStore((s) => s.status);
  const installing = useUpdateStore((s) => s.installing);
  const dismissedVersion = useUpdateStore((s) => s.dismissedVersion);
  const dismiss = useUpdateStore((s) => s.dismiss);
  const openModal = useViewportStore((s) => s.openModal);
  const jobActive = useMachineStore((s) => s.activeJobId !== null);

  if (installing) {
    return (
      <div className="alert-banner is-handoff" role="status">
        <div className="row-gap">
          <Download size={15} />
          <strong>正在重启并安装更新，完成后页面会自动刷新。请不要关闭启动窗口。</strong>
        </div>
      </div>
    );
  }

  const version = status?.latest_version ?? status?.ready_version;
  if (!status || !version || jobActive || dismissedVersion === version) return null;
  const automatic = status.settings.check_enabled && status.settings.auto_install && !status.waits_for_job;
  return (
    <div className="alert-banner is-handoff" role="status">
      <div className="row-gap">
        <Download size={15} />
        <span>
          <strong>新版本 {version}</strong>
          {status.ready_version === version
            ? automatic
              ? ' 已下载，下次启动时自动安装'
              : ' 已下载，可以安装'
            : ' 可以更新'}
        </span>
      </div>
      <div className="row-gap">
        <button type="button" className="btn btn-sm btn-primary" onClick={() => openModal('about')}>
          查看更新内容
        </button>
        <button type="button" className="btn btn-sm" onClick={() => dismiss(version)}>
          知道了
        </button>
      </div>
    </div>
  );
};
