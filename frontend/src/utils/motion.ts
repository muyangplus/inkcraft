/** Whether the system asks for less motion; CSS animations are covered by a rule in base.css. */
export function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
}
