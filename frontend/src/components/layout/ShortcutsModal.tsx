import React from 'react';
import { Keyboard, X } from 'lucide-react';
import { useViewportStore } from '../../stores/useViewportStore';
import { SHORTCUT_GROUPS } from '../../utils/shortcuts';

export const ShortcutsModal: React.FC = () => {
  const isOpen = useViewportStore((s) => s.activeModal === 'shortcuts');
  const openModal = useViewportStore((s) => s.openModal);

  if (!isOpen) return null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="快捷键"
      onClick={() => openModal(null)}
    >
      <div className="modal-box shortcuts-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">
            <Keyboard size={15} />
            快捷键
          </div>
          <button type="button" className="btn btn-sm" autoFocus onClick={() => openModal(null)}>
            <X size={13} /> 关闭
          </button>
        </div>
        <div className="modal-body shortcuts-body">
          {SHORTCUT_GROUPS.map((group) => (
            <section key={group.title} className="shortcut-group">
              <h3>
                {group.title}
                {group.note && <small>{group.note}</small>}
              </h3>
              <dl>
                {group.items.map((item) => (
                  <div key={item.label} className={item.danger ? 'danger' : undefined}>
                    <dt>
                      {item.keys.map((combo) => (
                        <span key={combo.join('+')} className="shortcut-combo">
                          {combo.map((key) => (
                            <kbd key={key}>{key}</kbd>
                          ))}
                        </span>
                      ))}
                    </dt>
                    <dd>{item.label}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
};
