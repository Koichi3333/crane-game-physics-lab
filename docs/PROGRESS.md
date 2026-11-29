# Progress and hand-over

Read this before starting work; append to it when you finish (AGENTS.md).

## Current status (2026-11-29)

| Phase | Status |
|---|---|
| 1 Physics PoC | **done**: P01–P07 and C01–C06 pass headless |
| 2 Visuals | **done**: Blender scene builder, exporter, GLB + manifest, P08 checks |
| 3 Game | **done**: FastAPI WebSocket backend, Three.js client, coin flow; end-to-end test in a real browser |
| 4 Experiments | started: free trials, separate counters, collision-shape view. Parameter panel, contact/force display, pause/step not started |
| 5 AI | not started |

## How to run

```bash
uv sync                                          # Python 3.12 env (pinned)
(cd frontend && npm ci && npm run build)         # build the web client once
uv run python -m crane_backend                   # http://127.0.0.1:8000
```

Development with hot reload: run the backend as above and `cd frontend && npm run dev`
(Vite on http://127.0.0.1:5173 proxies `/ws`, `/api` and `/assets` to the backend).

Tests:

```bash
uv run pytest                                    # Python: physics, game, assets, backend (~45 s)
uv run pytest -m "not slow"                      # quick (~15 s)
BLENDER=/path/to/blender uv run pytest -m blender   # exporter rule checks (needs Blender 4.2)
(cd frontend && npm test)                        # Vitest unit tests incl. P08 shared fixtures
(cd frontend && npm run typecheck)
(cd frontend && npm run e2e)                     # Playwright: coin → aim → drop → result → resume (~2 min)
```

Assets (only after changing scenarios, the generator or the Blender scripts):

```bash
BLENDER=/path/to/blender-4.2/blender scripts/build_assets.sh [--preview]
```

## Latest results (2026-11-29, Codespace: 2 vCPU, Linux x86_64)

- `BLENDER=... uv run pytest`: **92 passed** (49.8 s); without Blender the exporter test is skipped.
- `npm test`: 10 passed; `npm run typecheck`: clean; `npm run e2e`: 1 passed (2.3 min, software WebGL).
- Bridge difficulty: greedy look-ahead wins on play 3; 1 of 299 first-play aim points wins.
- Flat grasp: 18 of 25 aim points within ±2 cm deliver the ball.

## Phase 2 notes

- Pipeline: see D13. Each stage has 7 body nodes. Collision geoms: bridge 17,
  flat grasp 21. All are checked against MuJoCo by `tests/test_p08_assets.py`.
- The exporter rejects: unknown prefixes, unapplied scale, orphan meshes,
  duplicate body ids, unsupported collision shapes (`tests/test_exporter.py`).
- Previews: `docs/figures/preview_bridge.png`, `docs/figures/preview_flat_grasp.png`.

## Phase 3 notes

- Protocol: `hello` (session id, stage, scene version, manifest URL) and then
  `state` at 30 Hz and `event` messages. The client checks the manifest's scene
  version against `hello` and shows a banner when they differ.
- Covered over the wire: C01, C02, C03, C05 (`tests/test_backend.py`), and in
  the browser: coin → aim → drop → result → resume → next coin (`frontend/e2e`).
- Refunds: a play interrupted by a physics error returns its coin (D11).

## Known issues / not verified

- All physical values are provisional (spec §9); changes are listed in `docs/decisions.md`.
- The end-to-end test uses software WebGL and takes about 2 minutes; frame rates were not measured
  on real GPUs.
- Sounds are synthesized beeps; no recorded audio yet.
- Changing bar gap or other geometry in experiment mode would need re-exported
  visuals (the physics would change, the GLB would not). The parameter panel is
  therefore deferred until Phase 4 decides how visuals follow geometry changes.
- No contact-point or force-vector display yet (Phase 4).
- Server restart loses sessions (out of MVP scope per spec §10).
- Python test client warns that `httpx` with Starlette's TestClient is deprecated (harmless).

## Next tasks

1. Phase 4: experiment panel (friction, mass, COM, torque, speed; geometry changes need a visual
   strategy), contact points and forces streamed in experiment mode, pause / single step / slow motion.
2. A plush stage with a jointed or capsule-cluster prize (spec §3, later).
3. Phase 5: Gymnasium wrapper around `Game` (no coins), recorder.

## History

- v0.2 (spec): three fingers made standard. v0.3 (spec): virtual coin flow.
- 2026-11-29: Phase 1 implemented (physics core, state machine, coin session, acceptance tests).
- 2026-11-29: Refund on physics error (user decision). Phase 2 (Blender pipeline, assets, P08)
  and Phase 3 (backend, browser game, e2e) implemented.
