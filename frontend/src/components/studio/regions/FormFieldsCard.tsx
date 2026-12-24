import React, { useRef } from 'react';
import { FileInput, ScanSearch } from 'lucide-react';
import { selectSheetKey, useFormFieldsStore } from '../../../stores/useFormFieldsStore';
import { useDocumentLayoutStore } from '../../../stores/useDocumentLayoutStore';

const KIND_LABELS = { cell: '单元格', grid: '一格一字', line: '横线', lines: '多行横线' } as const;

/** Looks for the blanks of an empty form and turns the chosen ones into writing regions. */
export const FormFieldsCard: React.FC = () => {
  const fileRef = useRef<HTMLInputElement>(null);
  const sheet = useDocumentLayoutStore(selectSheetKey);
  const uploading = useDocumentLayoutStore((s) => s.uploadingBackground);
  // Without a body region the text of the open document runs over the whole sheet
  const bodyTitle = useDocumentLayoutStore((s) =>
    s.config.mode === 'reflow' && s.currentDoc && !s.config.regions.some((r) => r.enabled && r.role === 'body')
      ? s.currentDoc.source.filename
      : null,
  );
  const clearDocument = useDocumentLayoutStore((s) => s.clearDocument);
  const composeNow = useDocumentLayoutStore((s) => s.composeNow);
  const { key, blanks, info, busy, detect, openForm, toggle, setAll, accept, discard } =
    useFormFieldsStore();

  const reviewing = key !== null && key === sheet;
  const chosen = blanks.filter((b) => b.checked).length;
  const working = busy || uploading;

  return (
    <div className="section-card">
      <div className="section-head">
        <span className="section-head-title">
          <ScanSearch size={13} style={{ color: 'var(--accent-primary)' }} />
          识别表格空位
        </span>
        {reviewing && (
          <button type="button" className="btn btn-xs" onClick={() => setAll(chosen < blanks.length)}>
            {chosen < blanks.length ? '全选' : '全不选'}
          </button>
        )}
      </div>

      {reviewing ? (
        <>
          <div className="batch-note">
            找到 {blanks.length} 处空位。在画布或列表中点选，去掉不需要的；已有书写区域的位置默认不选。
          </div>
          {info && Math.abs(info.skew_deg) >= 0.3 && (
            <div className="batch-note">
              表格图片歪了约 {Math.abs(info.skew_deg).toFixed(1)}°，书写区域是正的，离页面中间越远偏差越大。建议摆正后重新扫描。
            </div>
          )}
          {info?.truncated && <div className="batch-note">空位太多，只列出前 {blanks.length} 处。</div>}
          {info && !info.has_text && (
            <div className="batch-note">图片中没有可读取的文字，空位按顺序编号，生成后可改名。</div>
          )}
          <ul className="batch-records" aria-label="找到的空位">
            {blanks.map((b, i) => (
              <li key={i}>
                <label className="form-blank">
                  <input type="checkbox" checked={b.checked} onChange={() => toggle(i)} />
                  <span className="form-blank-name">{b.name}</span>
                  <span className="batch-record-row">{KIND_LABELS[b.kind]}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="grid-2">
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={chosen === 0}
              onClick={accept}
            >
              生成 {chosen} 个书写区域
            </button>
            <button type="button" className="btn btn-sm" onClick={discard}>
              放弃
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="batch-note">
            找出空白表格中的横线、方框和空单元格，生成书写区域，不用逐个框选。支持 PDF（第一页）和图片。
          </div>
          {sheet !== null && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={working}
              onClick={() => void detect()}
            >
              <ScanSearch size={13} /> {busy ? '正在识别…' : '识别当前底稿'}
            </button>
          )}
          <button
            type="button"
            className={`btn btn-sm ${sheet === null ? 'btn-primary' : ''}`}
            disabled={working}
            title="设为当前纸张的底稿并识别"
            onClick={() => fileRef.current?.click()}
          >
            <FileInput size={13} /> {uploading ? '正在导入…' : '选择空白表格…'}
          </button>
        </>
      )}

      {sheet !== null && bodyTitle !== null && (
        <div className="form-body-hint">
          <span>打开的文稿「{bodyTitle}」也会写在这张表格上。</span>
          <button
            type="button"
            className="btn btn-xs"
            title="关闭这份文稿，它仍保留在文稿列表中"
            onClick={() => {
              clearDocument();
              void composeNow();
            }}
          >
            只写书写区域
          </button>
        </div>
      )}

      <input
        ref={fileRef}
        type="file"
        aria-label="空白表格文件"
        accept=".png,.jpg,.jpeg,.webp,.bmp,.pdf"
        style={{ display: 'none' }}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = '';
          if (file) void openForm(file);
        }}
      />
    </div>
  );
};
