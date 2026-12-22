import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';

interface StageMenuProps {
  /** Accessible name of the opened panel. */
  label: string;
  title: string;
  trigger: React.ReactNode;
  disabled?: boolean;
  align?: 'start' | 'end';
  children: (close: () => void) => React.ReactNode;
}

/** Toolbar button with a panel below it; closes on Escape and on a click elsewhere. */
export const StageMenu: React.FC<StageMenuProps> = ({
  label,
  title,
  trigger,
  disabled = false,
  align = 'start',
  children,
}) => {
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  // Give focus back to the button, unless the user has moved on to something else
  const close = () => {
    const focused = document.activeElement;
    if (!focused || focused === document.body || menuRef.current?.contains(focused)) {
      triggerRef.current?.focus();
    }
    setOpen(false);
  };

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    window.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  return (
    <div className="tool-menu" ref={menuRef}>
      <button
        ref={triggerRef}
        type="button"
        className={`tool-toggle ${open ? 'on' : ''}`}
        aria-expanded={open}
        aria-haspopup="true"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        title={title}
      >
        {trigger}
        <ChevronDown size={13} />
      </button>
      {open && (
        <div className={`tool-popover align-${align}`} role="group" aria-label={label}>
          {children(close)}
        </div>
      )}
    </div>
  );
};
