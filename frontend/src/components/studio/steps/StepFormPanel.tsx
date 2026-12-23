import React from 'react';
import { BatchFillCard } from '../BatchFillCard';
import { WritingRegionsPanel } from '../WritingRegionsPanel';

export const StepFormPanel: React.FC = () => {
  return (
    <div className="panel-scroll">
      <WritingRegionsPanel embedded />
      <BatchFillCard />
    </div>
  );
};
