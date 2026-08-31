import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

// `localStorage` is not on the global scope under this vitest/jsdom pairing —
// jsdom exposes it on the window, vitest no longer copies it out, and a bare
// `localStorage.getItem(...)` (what both component code and the tests write)
// threw "Cannot read properties of undefined". An in-memory shim rather than
// re-plumbing jsdom: the tests want a store that starts empty and can be
// cleared, not browser storage semantics.
if (typeof globalThis.localStorage === "undefined") {
  const store = new Map<string, string>();
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (k: string) => (store.has(k) ? store.get(k)! : null),
      setItem: (k: string, v: string) => void store.set(k, String(v)),
      removeItem: (k: string) => void store.delete(k),
      clear: () => store.clear(),
      key: (i: number) => [...store.keys()][i] ?? null,
      get length() {
        return store.size;
      },
    },
  });
}

// Unmount React trees and reset the document between tests so each test starts
// from a clean DOM (important for the brand <style id="brand-vars"> assertions).
afterEach(() => {
  cleanup();
  document.getElementById("brand-vars")?.remove();
});
