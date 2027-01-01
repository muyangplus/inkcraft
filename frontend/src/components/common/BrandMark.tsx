/**
 * The app icon in the current accent color: a writing machine's pen drawing a line.
 * Keep the shapes in step with public/icon.svg and the icon in phone/static/index.html.
 */
export function BrandMark({ size }: { size?: number }) {
  return (
    <svg className="brand-mark" viewBox="0 0 512 512" aria-hidden="true" style={size ? { width: size, height: size } : undefined}>
      <path className="brand-mark-rail" d="M72 150H216M448 150H440" />
      <path className="brand-mark-pen" d="M264 72H400V232L332 336L264 232Z" />
      <path d="M76 400C112 300 176 250 192 290C208 332 150 404 208 410C256 414 296 396 332 362" />
    </svg>
  );
}
