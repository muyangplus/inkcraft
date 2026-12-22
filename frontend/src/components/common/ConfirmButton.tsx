import React, { useEffect, useState } from 'react';

interface ConfirmButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> {
  confirmLabel: string;
  onConfirm: () => void;
}

const ARMED_MS = 3000;

/**
 * Two-click confirmation. Used instead of window.confirm() for machine actions,
 * because a native dialog blocks the page, including the E-STOP button and key.
 */
export const ConfirmButton: React.FC<ConfirmButtonProps> = ({
  confirmLabel,
  onConfirm,
  children,
  className = '',
  disabled,
  ...rest
}) => {
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    if (!armed) return;
    if (disabled) {
      setArmed(false);
      return;
    }
    const id = window.setTimeout(() => setArmed(false), ARMED_MS);
    return () => window.clearTimeout(id);
  }, [armed, disabled]);

  return (
    <button
      type="button"
      {...rest}
      disabled={disabled}
      className={`${className} ${armed ? 'is-armed' : ''}`}
      onBlur={() => setArmed(false)}
      onClick={() => {
        if (!armed) {
          setArmed(true);
          return;
        }
        setArmed(false);
        onConfirm();
      }}
    >
      {armed ? confirmLabel : children}
    </button>
  );
};
