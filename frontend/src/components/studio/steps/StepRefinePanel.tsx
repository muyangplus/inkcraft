import React from 'react';
import { AdvancedPerturbAccordion } from '../style/AdvancedPerturbAccordion';
import { MediaStyleAccordion } from '../style/MediaStyleAccordion';
import { PathOptimizeAccordion } from '../style/PathOptimizeAccordion';

export const StepRefinePanel: React.FC = () => {
  return (
    <div className="panel-scroll">
      <AdvancedPerturbAccordion />
      <MediaStyleAccordion />
      <PathOptimizeAccordion />
    </div>
  );
};
