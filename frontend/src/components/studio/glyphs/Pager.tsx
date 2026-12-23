import React from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

interface PagerProps {
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}

export const Pager: React.FC<PagerProps> = ({ page, pageSize, total, onPage }) => {
  const pages = Math.ceil(total / pageSize);
  if (pages <= 1) return null;
  return (
    <div className="glyph-pager">
      <button
        type="button"
        className="btn btn-xs"
        aria-label="上一页"
        disabled={page === 0}
        onClick={() => onPage(page - 1)}
      >
        <ChevronLeft size={12} />
      </button>
      <span className="mono">
        {page + 1} / {pages}
      </span>
      <button
        type="button"
        className="btn btn-xs"
        aria-label="下一页"
        disabled={page + 1 >= pages}
        onClick={() => onPage(page + 1)}
      >
        <ChevronRight size={12} />
      </button>
    </div>
  );
};
