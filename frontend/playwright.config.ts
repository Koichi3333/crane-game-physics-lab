import { defineConfig } from "@playwright/test";

// End-to-end: real backend (simulation at 4x speed) serving the built frontend.
// Run with `npm run e2e` (builds first). Needs `uv` and the Python environment.
const port = 8123;

export default defineConfig({
  testDir: "e2e",
  timeout: 240_000, // software WebGL (SwiftShader) in CI is slow
  workers: 1, // each test drives a real-time simulation; parallel runs starve each other on small hosts
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1280, height: 800 },
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
  },
  webServer: {
    command: `cd .. && uv run --frozen python -m crane_backend --port ${port} --time-scale 4`,
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
