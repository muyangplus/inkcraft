import React from 'react';

/** A pen shown by colour and by name, because colour alone cannot be told apart by everyone. */
export const PenTag: React.FC<{ pen: { name: string; color: string } }> = ({ pen }) => (
  <span className="pen-tag">
    <span className="pen-tag-swatch" style={{ background: pen.color }} aria-hidden="true" />
    {pen.name}
  </span>
);
