import React, { useRef } from 'react';
import { Archive, Download, Upload } from 'lucide-react';
import { useBackupStore } from '../../stores/useBackupStore';

export const BackupCard: React.FC = () => {
  const fileRef = useRef<HTMLInputElement>(null);
  const busy = useBackupStore((s) => s.busy);
  const exportFile = useBackupStore((s) => s.exportFile);
  const openFile = useBackupStore((s) => s.openFile);

  return (
    <div className="about-switch-card" style={{ display: 'block' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <Archive size={16} style={{ color: 'var(--text-muted)', marginTop: 2, flexShrink: 0 }} />
        <div style={{ flex: 1 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>设置备份</div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>
            换电脑或重装时，把机台档案、版式预设、我的配置模板、外观与配色、自动清理旧排版的开关一次带走。
            <strong>不含文稿、笔迹字库、作业记录和底稿图片</strong>，也不含串口号、更新设置，以及 AI 写作的密钥与设置。
          </div>
          <div className="row-gap" style={{ marginTop: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy !== null}
              onClick={() => void exportFile()}
            >
              <Download size={13} /> {busy === 'export' ? '正在导出…' : '导出备份'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy !== null}
              title="先预览会改动什么，确认后才写入"
              onClick={() => fileRef.current?.click()}
            >
              <Upload size={13} /> {busy === 'read' ? '正在读取…' : '从备份导入…'}
            </button>
          </div>
          <input
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            aria-label="选择设置备份文件"
            style={{ display: 'none' }}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = '';
              if (file) void openFile(file);
            }}
          />
        </div>
      </div>
    </div>
  );
};
