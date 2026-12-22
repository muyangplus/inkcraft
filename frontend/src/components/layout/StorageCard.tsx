import React, { useEffect, useState } from 'react';
import { HardDrive } from 'lucide-react';
import { restClient } from '../../api/restClient';
import type { LayoutStorage } from '../../api/types';
import { isJobRunning } from '../../stores/loadStoredLayout';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { ConfirmButton } from '../common/ConfirmButton';

const REFRESH_MS = 4000;
const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

function sizeOf(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.ceil(bytes / 1e3)} KB`;
}

/** Old layouts: the switch for cleaning up automatically, and a button to do it now. */
export const StorageCard: React.FC = () => {
  const pushToast = useViewportStore((s) => s.pushToast);
  // Re-rendered when writing starts or ends
  useMachineStore((s) => s.machineState);
  useMachineStore((s) => s.activeJobId);
  const [storage, setStorage] = useState<LayoutStorage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<'saving' | 'cleaning' | null>(null);
  const writing = isJobRunning();

  useEffect(() => {
    let cancelled = false;
    restClient
      .getLayoutStorage()
      .then((res) => {
        if (cancelled) return;
        setStorage(res);
        setError(null);
      })
      .catch((err) => {
        if (!cancelled) setError(messageOf(err));
      });
    return () => {
      cancelled = true;
    };
  }, [writing]);

  // Switched on, the server starts on them right away.
  const awaited = storage?.auto_clean_layouts && storage.cleanable_count > 0 && !writing && !busy;
  useEffect(() => {
    if (!awaited) return;
    const id = window.setInterval(() => {
      restClient.getLayoutStorage().then(setStorage, () => undefined);
    }, REFRESH_MS);
    return () => window.clearInterval(id);
  }, [awaited]);

  const save = async (enabled: boolean) => {
    setBusy('saving');
    try {
      setStorage(await restClient.putStorageSettings(enabled));
    } catch (err) {
      pushToast(`设置没有保存：${messageOf(err)}`, 'error');
    } finally {
      setBusy(null);
    }
  };

  const clean = async () => {
    setBusy('cleaning');
    try {
      const res = await restClient.cleanLayouts();
      setStorage(res.status);
      const done = res.cleaned
        ? `已清理 ${res.cleaned} 份旧排版，释放 ${sizeOf(res.freed_bytes)}`
        : res.failed || res.interrupted
          ? '没有清理完成的旧排版'
          : '没有可清理的旧排版';
      const failed = res.failed ? `；${res.failed} 份有文件删不掉，可能正被占用，请稍后再试` : '';
      const interrupted = res.interrupted ? '；书写已开始，其余的没有清理' : '';
      pushToast(done + failed + interrupted, failed || interrupted ? 'warn' : 'success');
    } catch (err) {
      pushToast(`清理失败：${messageOf(err)}`, 'error');
    } finally {
      setBusy(null);
    }
  };

  const enabled = storage?.auto_clean_layouts ?? false;
  const count = storage?.cleanable_count ?? 0;
  let summary = '正在统计可清理的旧排版…';
  if (error) summary = `读取失败：${error}`;
  else if (busy === 'cleaning') summary = '正在清理…';
  else if (writing) summary = '书写进行中，结束后才能清理';
  else if (storage)
    summary = count
      ? `现在可清理 ${count} 份，约 ${sizeOf(storage.cleanable_bytes)}`
      : '现在没有可清理的旧排版';

  return (
    <div className={`about-switch-card ${enabled ? 'active' : ''}`}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flex: 1 }}>
        <HardDrive
          size={16}
          style={{
            color: enabled ? 'var(--accent-primary)' : 'var(--text-muted)',
            marginTop: 2,
            flexShrink: 0,
          }}
        />
        <div style={{ flex: 1 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>自动清理旧排版</div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
            只清理很久没用的排版文件，需要时可重新排版；最近 {storage?.keep_recent ?? 50}{' '}
            份、书写历史和未完成作业用到的都保留，文稿和字库不受影响。
          </div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '6px 10px',
              marginTop: 8,
              fontSize: 12,
              color: 'var(--text-secondary)',
            }}
          >
            <ConfirmButton
              className="btn btn-sm"
              confirmLabel="再点一次确认清理"
              disabled={!storage || writing || busy !== null || count === 0}
              onConfirm={() => void clean()}
            >
              立即清理
            </ConfirmButton>
            <span role="status">{summary}</span>
          </div>
        </div>
      </div>
      <label className="switch" title="开启或关闭自动清理旧排版">
        <input
          type="checkbox"
          aria-label="自动清理旧排版"
          checked={enabled}
          disabled={!storage || busy !== null}
          onChange={(e) => void save(e.target.checked)}
        />
        <span className="switch-slider" />
      </label>
    </div>
  );
};
