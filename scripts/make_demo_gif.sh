#!/usr/bin/env bash
# Rebuild docs/figures/play_plush.gif: one winning coin play on the plush stage,
# simulated in Python and rendered frame by frame by the real browser client.
# Needs the frontend dependencies and Playwright's Chromium:
#   (cd frontend && npm ci && npx playwright install chromium && npm run build)
# Takes about 10 minutes on a 2 vCPU host (software WebGL, ~1.8 s per frame).
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
port=${PORT:-8199}
uv run --frozen python -m crane_backend --port "$port" >"$work/server.log" 2>&1 &
server=$!
trap 'kill $server 2>/dev/null; rm -rf "$work"' EXIT
uv run --frozen python scripts/demo_gif/record.py "$work/play.json"
for _ in $(seq 60); do curl -sf "http://127.0.0.1:$port/api/health" >/dev/null && break; sleep 1; done
node scripts/demo_gif/replay.mjs "$work/play.json" "$work/frames" "http://127.0.0.1:$port/"
uv run --frozen python scripts/demo_gif/make_gif.py "$work/frames" docs/figures/play_plush.gif
