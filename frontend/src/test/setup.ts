import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

// Unmount React trees and reset the document between tests so each test starts
// from a clean DOM (important for the brand <style id="brand-vars"> assertions).
afterEach(() => {
  cleanup();
  document.getElementById("brand-vars")?.remove();
});
