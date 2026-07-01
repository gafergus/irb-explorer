/// <reference types="vitest/config" />
import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
  server: {
    // Bind all interfaces (IPv4 0.0.0.0 + IPv6 ::) so both
    // http://127.0.0.1:5173 (what DEMO.md/README point at) and
    // http://localhost:5173 reach the dev server. Vite's default binds
    // IPv6 ::1 only, so 127.0.0.1 was connection-refused.
    host: true,
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/healthz": "http://127.0.0.1:8000",
    },
  },
});
