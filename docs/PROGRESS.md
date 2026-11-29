# Progress and hand-over

Read this before starting work; append to it when you finish (AGENTS.md).

## Current status (2026-11-29)

| Phase | Status |
|---|---|
| 1 Physics PoC | **done**: P01–P07 and C01–C06 pass headless |
| 2 Visuals | **done**: Blender scene builder, exporter, GLB + manifest, P08 checks |
| 3 Game | **done**: FastAPI WebSocket backend, Three.js client, coin flow; end-to-end test in a real browser |
| 4 Experiments | **mostly done**: parameter panel (D16), contact points and forces, centre of mass, pause / step / slow motion (D17). Condition comparison and recording not started |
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
uv run pytest                                    # Python: physics, game, assets, backend, experiment tools (~45 s)
uv run pytest -m "not slow"                      # quick (~15 s)
BLENDER=/path/to/blender uv run pytest -m blender   # exporter rule checks (needs Blender 4.2)
(cd frontend && npm test)                        # Vitest unit tests incl. P08 shared fixtures
(cd frontend && npm run typecheck)
(cd frontend && npm run e2e)                     # Playwright: game flow and experiment tools (~5 min)
```

Assets (only after changing scenarios, the generator or the Blender scripts):

```bash
BLENDER=/path/to/blender-4.2/blender scripts/build_assets.sh [--preview]
```

## Latest results (2026-11-29, Codespace: 2 vCPU, Linux x86_64)

- `BLENDER=... uv run pytest`: **128 passed** (64.6 s); without Blender the exporter test is skipped.
- `npm test`: 14 passed; `npm run typecheck`: clean; `npm run e2e`: 3 passed (game 3.3 min, experiment 2.4 min,
  plush 2.2 min; software WebGL,
  one worker: two real-time simulations in parallel starved each other on this 2 vCPU host).
- Bridge difficulty: greedy look-ahead wins on play 3; 1 of 299 first-play aim points wins.
- Flat grasp: 18 of 25 aim points within ±2 cm deliver the ball.
- Plush (torque 0.10 N·m, 4 yaws x 25 aim points): bear 46 %, bunny 25 % (D18).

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

## Phase 4 notes

- AIM countdown in the viewport (`state.timer`), from simulation time (D17).
- Parameters: registry in `src/crane_sim/params.py`, sent in `hello.tunables`; current values in
  `state.params`. Only the bar gap changes geometry; the client follows it with
  `state.geom_offsets` and `manifest.static_follow` (D16).
- Experiment-only state: `contacts` (point, force on the moving body, N) and `com`.
- `{"type": "sim_control", "pause": bool, "speed": 1|0.5|0.25|0.1, "step": 1..50}`.
- Tests: `tests/test_experiment.py`, `tests/test_backend.py` (sim control over the wire),
  `frontend/src/hud.test.ts`, `frontend/e2e/experiment.spec.ts`.

## Plush notes

- Stage `plush`: two bears (fairly stable) and two bunnies (top-heavy, slippery), D18.
  Difficulty: `uv run python scripts/plush_difficulty.py --yaw 0 --yaw 45 --yaw 90 --yaw 180`.
- Dropping plush in while idle (`add_prize`, all stages, at most 12 prizes), D19. In the client:
  *Experiment mode / stage / settings → Drop in a plush* (random spot, or *Pick a spot* and click).
- Tests: `tests/test_plush.py`, `tests/test_backend.py`, P08 template checks, `frontend/e2e/plush.spec.ts`.

## Known issues / not verified

- All physical values are provisional (spec §9); changes are listed in `docs/decisions.md`.
- The end-to-end test uses software WebGL and takes about 2 minutes; frame rates were not measured
  on real GPUs.
- Sounds are synthesized beeps; no recorded audio yet.
- Parameters that would resize or rotate geometry (prize size, bar diameter) are not offered:
  the exported meshes cannot follow them (D16).
- Contact arrows are drawn from 30 Hz states; fast impacts between two states are not shown.
- Plush are rigid clusters: no squashing or floppy limbs. Difficulty was measured for a single upright
  plush and precise aim; piles and plush lying on their side are not measured.
- Dropped-in plush are not kept across a reset, a mode change or a server restart.
- Exported GLBs grew to 0.9-1.5 MB per stage (plush meshes and templates).
- Server restart loses sessions (out of MVP scope per spec §10).
- Python test client warns that `httpx` with Starlette's TestClient is deprecated (harmless).

## Next tasks

1. Phase 4 rest: compare conditions (run a batch of trials per parameter set and tabulate the
   results), record and replay a trial (`Game.replay` exists; needs a UI and a file format).
2. Softer plush: jointed limbs or squashable contacts; measure difficulty in piles.
3. Phase 5: Gymnasium wrapper around `Game` (no coins), recorder.

## History

- v0.2 (spec): three fingers made standard. v0.3 (spec): virtual coin flow.
- 2026-11-29: Phase 1 implemented (physics core, state machine, coin session, acceptance tests).
- 2026-11-29: Refund on physics error (user decision). Phase 2 (Blender pipeline, assets, P08)
  and Phase 3 (backend, browser game, e2e) implemented.
- 2026-11-29: AIM countdown (user request), Japanese README (`README.ja.md`, user request),
  Phase 4 experiment tools (parameters, contact forces, centre of mass, pause / step / slow motion).
- 2026-11-29: Plush stage with two kinds, one unstable, and dropping plush into the machine
  (user requests, D18, D19).
