import React, { useEffect, useRef, useState } from 'react';
import { useViewportStore, type ToastItem } from '../../stores/useViewportStore';

const TTL_MS: Record<ToastItem['tone'], number> = {
  info: 3400,
  success: 3400,
  warn: 5000,
  error: 8000,
};

const Toast: React.FC<{ toast: ToastItem; leaving: boolean; held: boolean; onClose: () => void }> = ({
  toast,
  leaving,
  held,
  onClose,
}) => {
  // Letting go restarts the full time, so a message never vanishes right after being read
  useEffect(() => {
    if (held || leaving) return;
    const timer = window.setTimeout(
      () => useViewportStore.getState().dismissToast(toast.id),
      TTL_MS[toast.tone],
    );
    return () => window.clearTimeout(timer);
  }, [held, leaving, toast.id, toast.tone]);

  return (
    <button type="button" className={`toast-item ${toast.tone} ${leaving ? 'is-leaving' : ''}`} title="点击关闭" onClick={onClose}>
      {toast.message}
    </button>
  );
};

const LEAVE_MS = 150;

/** The messages to draw: the current ones, and for a moment those that were just closed. */
function useWithLeaving(toasts: ToastItem[]): Array<{ toast: ToastItem; leaving: boolean }> {
  const [shown, setShown] = useState(toasts);

  useEffect(() => {
    // A repeated message replaces the one before it, so that one goes at once
    setShown((prev) => {
      const gone = prev.filter((t) => !toasts.some((n) => n.id === t.id || n.message === t.message));
      return [...gone, ...toasts].sort((a, b) => a.id - b.id);
    });
    const timer = window.setTimeout(() => setShown(toasts), LEAVE_MS);
    return () => window.clearTimeout(timer);
  }, [toasts]);

  const current = toasts.map((toast) => ({ toast, leaving: false }));
  const leaving = shown
    .filter((t) => !toasts.some((n) => n.id === t.id || n.message === t.message))
    .map((toast) => ({ toast, leaving: true }));
  return [...leaving, ...current].sort((a, b) => a.toast.id - b.toast.id);
}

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

  const shown = useWithLeaving(toasts);

  if (shown.length === 0) return null;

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
      {shown.map(({ toast: t, leaving }) => (
        <Toast
          key={t.id}
          toast={t}
          leaving={leaving}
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
