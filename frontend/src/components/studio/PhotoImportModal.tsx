import React, { useRef, useState } from 'react';
import { ImagePlus, RotateCw, ScanText, Trash2, X } from 'lucide-react';
import type { PhotoTextLine } from '../../api/types';
import { usePhotoImportStore, type ImportPhoto } from '../../stores/usePhotoImportStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { PHOTO_ACCEPT } from '../../utils/photoFiles';
import { ConfirmButton } from '../common/ConfirmButton';

/** Below this, a line is marked for checking. */
const UNSURE_BELOW = 0.85;

const STATUS_LABEL: Record<ImportPhoto['status'], string> = {
  waiting: '等待识别',
  running: '正在识别…',
  done: '已识别',
  error: '识别失败',
};

const PhotoView: React.FC<{ photo: ImportPhoto; onPick: (line: PhotoTextLine) => void }> = ({
  photo,
  onPick,
}) => {
  const [unreadable, setUnreadable] = useState(false);
  return (
    <div className="photo-view">
      {unreadable ? (
        <p className="photo-note">浏览器无法显示这张照片。</p>
      ) : (
        <div className="photo-frame">
          <img src={photo.url} alt={photo.name} onError={() => setUnreadable(true)} />
          {photo.lines.map((line, i) => (
            <button
              key={i}
              type="button"
              className={`photo-line ${line.score < UNSURE_BELOW ? 'is-unsure' : ''}`}
              title={line.text}
              aria-label={`在文字中找到：${line.text}`}
              style={{
                left: `${line.box[0] * 100}%`,
                top: `${line.box[1] * 100}%`,
                width: `${(line.box[2] - line.box[0]) * 100}%`,
                height: `${(line.box[3] - line.box[1]) * 100}%`,
              }}
              onClick={() => onPick(line)}
            />
          ))}
        </div>
      )}
    </div>
  );
};

/** Photos to text: recognized here, corrected next to the photo, then a manuscript like any other. */
export const PhotoImportModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'photo-import');
  const openModal = useViewportStore((s) => s.openModal);
  const { photos, activeId, title, available, reading, creating } = usePhotoImportStore();
  const { addFiles, select, setTitle, setText, rotate, retry, remove, createDocument } =
    usePhotoImportStore.getState();
  const fileRef = useRef<HTMLInputElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const [dragOver, setDragOver] = useState(false);

  if (!isOpen) return null;

  const active = photos.find((p) => p.id === activeId) ?? photos[0];
  const pending = photos.filter((p) => p.status === 'waiting' || p.status === 'running').length;
  const failed = photos.filter((p) => p.status === 'error').length;
  const hasText = photos.some((p) => p.text.trim());
  const unsure = active?.lines.filter((l) => l.score < UNSURE_BELOW).length ?? 0;

  const showInText = (line: PhotoTextLine) => {
    const field = textRef.current;
    const at = field?.value.indexOf(line.text) ?? -1;
    if (!field || at < 0) return; // edited since
    field.focus();
    field.setSelectionRange(at, at + line.text.length);
    field.scrollTop = (at / field.value.length) * field.scrollHeight - field.clientHeight / 2;
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="拍照导入" onClick={() => openModal(null)}>
      <div
        className="modal-box photo-box"
        onClick={(e) => e.stopPropagation()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          if (available) void addFiles(Array.from(e.dataTransfer.files));
        }}
      >
        <div className="modal-head">
          <div className="modal-title">
            <ScanText size={15} /> 拍照导入
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>

        <div className="modal-body">
          {available === false && (
            <p className="photo-note" role="alert">
              没有安装文字识别组件，无法识别照片。请按 README「安装」一节装上 ocr 可选组件，然后重新启动。
            </p>
          )}
          {!active && available !== false && (
            <button
              type="button"
              className={`dropzone photo-drop ${dragOver ? 'dragover' : ''}`}
              disabled={!available || reading}
              onClick={() => fileRef.current?.click()}
            >
              <ImagePlus size={16} />
              <span>{reading ? '正在读取…' : '选择或拖入照片、扫描件（JPG、PNG、PDF），可多选'}</span>
            </button>
          )}
          {!active && (
            <p className="photo-note">
              在本机识别，照片不会上传到网络。印刷体效果最好；手写体，尤其是连笔字，错误会较多。拍摄时让纸面平整、光线均匀、文字横向。竖排、分栏、表格和公式的顺序可能不对。
            </p>
          )}
          {active && (
            <>
              <div className="photo-tabs" role="tablist" aria-label="照片">
                {photos.map((p, i) => (
                  <button
                    key={p.id}
                    type="button"
                    role="tab"
                    aria-selected={p === active}
                    className={`photo-tab ${p === active ? 'is-active' : ''}`}
                    title={p.name}
                    onClick={() => select(p.id)}
                  >
                    第 {i + 1} 张<small>{STATUS_LABEL[p.status]}</small>
                  </button>
                ))}
                <button type="button" className="btn btn-sm" disabled={reading} onClick={() => fileRef.current?.click()}>
                  <ImagePlus size={13} /> {reading ? '正在读取…' : '添加'}
                </button>
              </div>
              <div className="photo-grid">
                <div className="photo-side">
                  <div className="photo-tools">
                    <span className="photo-name" title={active.name}>{active.name}</span>
                    {active.edited ? (
                      <ConfirmButton
                        key={`turn-${active.id}`}
                        className="btn btn-xs"
                        confirmLabel="丢弃修改并旋转"
                        onConfirm={() => void rotate(active.id)}
                      >
                        <RotateCw size={12} /> 旋转
                      </ConfirmButton>
                    ) : (
                      <button type="button" className="btn btn-xs" title="顺时针转 90° 后重新识别" onClick={() => void rotate(active.id)}>
                        <RotateCw size={12} /> 旋转
                      </button>
                    )}
                    <ConfirmButton
                      key={`remove-${active.id}`}
                      className="btn btn-xs"
                      confirmLabel="确认移除"
                      onConfirm={() => remove(active.id)}
                    >
                      <Trash2 size={12} /> 移除
                    </ConfirmButton>
                  </div>
                  <PhotoView key={active.url} photo={active} onPick={showInText} />
                </div>
                <div className="photo-side">
                  <div className="photo-tools">
                    <span className="photo-name">
                      {active.status !== 'done'
                        ? STATUS_LABEL[active.status]
                        : active.lines.length === 0
                          ? '没有找到文字，可以旋转后重试，或直接输入'
                          : unsure > 0
                            ? `有 ${unsure} 行不太确定，已在照片上框出，请核对`
                            : '请对照照片核对'}
                    </span>
                    {active.status === 'error' && (
                      <button type="button" className="btn btn-xs" onClick={() => retry(active.id)}>
                        重试
                      </button>
                    )}
                  </div>
                  {active.error && <p className="photo-note" role="alert">{active.error}</p>}
                  {active.sideways && !active.edited && (
                    <p className="photo-note" role="status">文字像是横躺着的，顺序可能不对。请旋转到正向。</p>
                  )}
                  <textarea
                    ref={textRef}
                    className="photo-text"
                    aria-label="识别出的文字"
                    value={active.text}
                    disabled={active.status === 'waiting' || active.status === 'running'}
                    onChange={(e) => setText(active.id, e.target.value)}
                    spellCheck={false}
                  />
                </div>
              </div>
            </>
          )}
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={`${PHOTO_ACCEPT},.pdf`}
            style={{ display: 'none' }}
            onChange={(e) => {
              void addFiles(Array.from(e.target.files ?? []));
              e.target.value = '';
            }}
          />
        </div>

        {active && (
          <div className="modal-foot">
            <span className="photo-note photo-foot">
              {pending > 0
                ? `还有 ${pending} 张没有识别完`
                : `按顺序合成一份文稿，空行分段${failed > 0 ? `；${failed} 张识别失败，不会包含` : ''}`}
            </span>
            <input
              type="text"
              className="photo-title"
              aria-label="文稿名称"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="文稿名称，不填则用第一行"
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={!hasText || pending > 0 || reading || creating}
              onClick={() => void createDocument()}
            >
              {creating ? '正在生成…' : '生成文稿'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
