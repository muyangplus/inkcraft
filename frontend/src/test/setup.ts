// What jsdom lacks, and what React needs to know before `act` is used.
import { afterEach, vi } from 'vitest';
import { unmountAll } from './render';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

// jsdom's own returns nothing that TextDecoder accepts
Blob.prototype.arrayBuffer = function (this: Blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(Uint8Array.from(new Uint8Array(reader.result as ArrayBuffer)).buffer);
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(this);
  });
};

window.matchMedia = (query: string) =>
  ({
    matches: false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }) as unknown as MediaQueryList;

afterEach(() => {
  unmountAll();
  window.localStorage.clear();
});
