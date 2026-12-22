import React, { useEffect, useRef, useState } from 'react';
import { useViewportStore, type ToastItem } from '../../stores/useViewportStore';

const TTL_MS: Record<ToastItem['tone'], number> = {
  info: 3400,
  success: 3400,
  warn: 5000,
  error: 8000,
};

const Toast: React.FC<{ toast: ToastItem; held: boolean; onClose: () => void }> = ({
  toast,
  held,
  onClose,
}) => {
  // Letting go restarts the full time, so a message never vanishes right after being read
  useEffect(() => {
    if (held) return;
    const timer = window.setTimeout(
      () => useViewportStore.getState().dismissToast(toast.id),
      TTL_MS[toast.tone],
    );
    return () => window.clearTimeout(timer);
  }, [held, toast.id, toast.tone]);

  return (
    <button type="button" className={`toast-item ${toast.tone}`} title="点击关闭" onClick={onClose}>
      {toast.message}
    </button>
  );
};

/** Messages stay up, and keep their place, while the pointer or keyboard focus is on them. */
export const ToastStack: React.FC = () => {
  const toasts = useViewportStore((s) => s.toasts);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const stackRef = useRef<HTMLDivElement>(null);

  // React misses the blur of an element it removes, e.g. a message replaced by its repetition
  useEffect(() => {
    if (!stackRef.current?.contains(document.activeElement)) setFocused(false);
  }, [toasts]);

  if (toasts.length === 0) return null;

  return (
    <div
      ref={stackRef}
      className="toast-stack"
      role="status"
      aria-live="polite"
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      {toasts.map((t) => (
        <Toast
          key={t.id}
          toast={t}
          held={hovered || focused}
          onClose={() => {
            // Removing the element under the pointer may not report that the pointer left
            setHovered(false);
            setFocused(false);
            useViewportStore.getState().dismissToast(t.id);
          }}
        />
      ))}
    </div>
  );
};
