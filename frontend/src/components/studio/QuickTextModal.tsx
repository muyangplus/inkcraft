import React, { useState } from 'react';
import { FilePlus2, X } from 'lucide-react';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useViewportStore } from '../../stores/useViewportStore';

const SAMPLE_TEXT = `# 实验记录：单线手写与微扰分析

本系统直接调用活动书写者的单线笔迹进行流式排版，支持行内公式 $E = mc^2$ 与居中公式：

$$F(x) = \\int_{0}^{L} \\frac{\\alpha x^2 + \\beta}{\\sqrt{1 + k^2}} dx$$

| 编号 | 角度 θ | 实测力 F(N) | 误差 |
| --- | --- | --- | --- |
| 01 | 15° | 2.48 | 0.6% |
| 02 | 30° | 4.91 | 0.4% |
| 03 | 45° | 6.95 | 0.5% |

通过字号抖动、基线正弦起伏与同字异形防连重，消除机械重复感。`;

export const QuickTextModal: React.FC = () => {
  const activeModal = useViewportStore((s) => s.activeModal);
  const openModal = useViewportStore((s) => s.openModal);
  const createTextDocument = useDocumentLayoutStore((s) => s.createTextDocument);

  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [submitting, setSubmitting] = useState(false);

  if (activeModal !== 'quick-text') return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    setSubmitting(true);
    try {
      await createTextDocument(title.trim() || '手写文稿', text);
      openModal(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="速写文本" onClick={() => openModal(null)}>
      <div className="modal-box" style={{ width: 580 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <FilePlus2 size={15} /> 速写文本
          </div>
          <button className="btn btn-sm" onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <form onSubmit={handleSubmit}>
          <div className="modal-body">
            <div>
              <div className="ctrl-label" style={{ marginBottom: 4 }}>
                <span>文稿标题</span>
              </div>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="不填则命名为「手写文稿」"
              />
            </div>
            <div>
              <div className="ctrl-label" style={{ marginBottom: 4 }}>
                <span>正文内容</span>
                {!text.trim() && (
                  <button
                    type="button"
                    className="btn btn-xs"
                    onClick={() => {
                      setText(SAMPLE_TEXT);
                      if (!title.trim()) setTitle('手写实验笔记');
                    }}
                  >
                    填入示例
                  </button>
                )}
              </div>
              <textarea
                rows={12}
                className="mono"
                value={text}
                autoFocus
                placeholder={'在此输入或粘贴正文。支持：\n# 标题\n$行内公式$ 与 $$块级公式$$\n**加粗**、<u>下划线</u>、<em>着重号</em>\n| 表格 |'}
                onChange={(e) => setText(e.target.value)}
                style={{ fontSize: 12, lineHeight: 1.5 }}
              />
            </div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => openModal(null)}>
              取消
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting || !text.trim()}>
              {submitting ? '正在生成排版…' : '生成手写路径'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
