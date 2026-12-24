import React, { useEffect, useState } from 'react';
import { Smartphone, X } from 'lucide-react';
import type { PhonePairing, PhoneStatus } from '../../api/types';
import { usePhoneStore } from '../../stores/usePhoneStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { ConfirmButton } from '../common/ConfirmButton';
import { QrCode } from './QrCode';

const REFRESH_MS = 3000;
/** A phone with the page open asks every second. */
const ONLINE_S = 6;

const PairingSection: React.FC<{ pairing: PhonePairing | null; hasPhones: boolean }> = ({
  pairing,
  hasPhones,
}) => {
  const { busy, expiresAt } = usePhoneStore();
  const { newPairing } = usePhoneStore.getState();
  const [picked, setPicked] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    if (!pairing) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [pairing]);

  if (!pairing) {
    return (
      <div>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void newPairing()}>
          {hasPhones ? '再配对一台' : '显示配对二维码'}
        </button>
      </div>
    );
  }
  if (pairing.links.length === 0) {
    return (
      <div className="phone-note" role="alert">
        没有找到局域网地址。请先把电脑连接到和手机相同的 Wi-Fi 或路由器。
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void newPairing()}>
          重试
        </button>
      </div>
    );
  }

  const link = pairing.links.find((l) => l.address === picked) ?? pairing.links[0];
  const secondsLeft = Math.ceil((expiresAt - now) / 1000);
  return (
    <div className="phone-pairing">
      {secondsLeft > 0 ? (
        <QrCode text={link.url} label="手机配对二维码" />
      ) : (
        <div className="phone-expired">
          二维码已过期
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void newPairing()}>
            重新生成
          </button>
        </div>
      )}
      <div className="phone-steps">
        <strong>用手机相机或微信扫码</strong>
        <p>手机要和电脑在同一个局域网。二维码只能配对一台手机。</p>
        {secondsLeft > 0 && (
          <p className="mono">
            {Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, '0')} 后过期
          </p>
        )}
        {pairing.links.length > 1 ? (
          <label>
            电脑地址（打不开时换一个）
            <select value={link.address} onChange={(e) => setPicked(e.target.value)}>
              {pairing.links.map((l) => (
                <option key={l.address}>{l.address}</option>
              ))}
            </select>
          </label>
        ) : (
          <p>电脑地址 {link.address}</p>
        )}
      </div>
    </div>
  );
};

const PhoneList: React.FC<{ devices: PhoneStatus['devices'] }> = ({ devices }) => {
  const busy = usePhoneStore((s) => s.busy);
  const { removePhone } = usePhoneStore.getState();
  return (
    <ul className="phone-list" aria-label="已配对的手机">
      {devices.map((d) => (
        <li key={d.device_id}>
          <span>
            <strong>{d.name}</strong>
            <small>{d.idle_s < ONLINE_S ? '正在查看' : '没有打开页面'}</small>
          </span>
          <ConfirmButton
            className="btn btn-sm"
            confirmLabel="再点一次移除"
            disabled={busy}
            onConfirm={() => void removePhone(d.device_id)}
          >
            移除
          </ConfirmButton>
        </li>
      ))}
    </ul>
  );
};

/** Lets phones in the local network watch the progress, pause and stop. They cannot start anything. */
export const PhoneAccessModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'phone');
  const openModal = useViewportStore((s) => s.openModal);
  const { status, pairing, busy } = usePhoneStore();
  const { sync, open, close } = usePhoneStore.getState();

  useEffect(() => {
    if (!isOpen) return;
    void sync();
    const id = window.setInterval(() => void sync(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [isOpen, sync]);

  if (!isOpen || !status) return null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="手机查看"
      onClick={() => openModal(null)}
    >
      <div className="modal-box phone-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Smartphone size={15} />
            手机查看
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body">
          <p className="phone-note">
            配对的手机能看到文稿名和书写进度，可以暂停和急停；开始、继续和移动写字机仍只能在电脑上操作。
          </p>
          {status.open ? (
            <>
              <PairingSection pairing={pairing} hasPhones={status.devices.length > 0} />
              {status.devices.length > 0 && <PhoneList devices={status.devices} />}
            </>
          ) : (
            <div>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void open()}>
                {busy ? '正在开启…' : '开启手机查看'}
              </button>
            </div>
          )}
          <p className="phone-note">
            只在自己信任的网络中使用，手机与电脑之间的连接没有加密。手机急停依赖 Wi-Fi，不能代替电脑上的急停和写字机的电源开关。
          </p>
          <p className="phone-note">
            手机打不开页面时，检查电脑防火墙是否允许墨迹工坊（Python）在专用网络上通信
            {status.port ? `，端口 ${status.port}` : ''}。
            {status.wsl && '墨迹工坊正运行在 WSL 中，需要把 WSL 的网络改为镜像模式，手机才能连上。'}
          </p>
        </div>
        {status.open && (
          <div className="modal-foot phone-foot">
            <span>退出程序后会自动关闭，手机需要重新配对。</span>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void close()}>
              关闭手机查看
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
