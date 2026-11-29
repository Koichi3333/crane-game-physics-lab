/// <reference types="vitest/config" />
import { defineConfig } from "vite";

// The Python backend (uv run python -m crane_backend) serves the game protocol
// and the exported assets; the dev server proxies to it.
const backend = process.env.CRANE_BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/ws": { target: backend.replace(/^http/, "ws"), ws: true },
      "/api": backend,
      "/assets": backend,
    },
  },
  // "/assets" is the exported 3D assets served by the backend; bundles go to "/static"
  build: { outDir: "dist", assetsDir: "static", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
