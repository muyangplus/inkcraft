import React from 'react';
import { Smartphone } from 'lucide-react';
import { usePhoneStore } from '../../stores/usePhoneStore';
import { useViewportStore } from '../../stores/useViewportStore';

/** Entry to watching the progress on a phone. Hidden where it cannot be managed. */
export const PhoneAccessCard: React.FC = () => {
  const status = usePhoneStore((s) => s.status);
  const openModal = useViewportStore((s) => s.openModal);
  if (!status) return null;

  const count = status.devices.length;
  let summary = '用手机扫码查看书写进度，可以暂停和急停。';
  if (status.open) summary = count ? `已开启，配对了 ${count} 台手机。` : '已开启，还没有配对手机。';

  return (
    <div className="section-card" role="region" aria-label="手机查看">
      <div className="section-head">
        <span>手机查看</span>
        <button type="button" className="btn btn-xs" onClick={() => openModal('phone')}>
          <Smartphone size={12} /> {status.open ? '管理' : '设置'}
        </button>
      </div>
      <div className="section-subtitle">{summary}</div>
    </div>
  );
};
