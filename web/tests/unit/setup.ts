import "@testing-library/jest-dom/vitest";

// Polyfill mínimo de ResizeObserver para componentes Radix UI en jsdom
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
