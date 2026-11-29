# Crane Physics Lab — instructions for Claude Code

Always read the [specification](docs/specification.md), [AGENTS.md](AGENTS.md),
[progress log](docs/PROGRESS.md) and [design decisions](docs/decisions.md).
Provisional values and open items in the specification are verified by
experiment.

## Status

Phases 1–3 (physics, Blender assets, browser game) are implemented and tested;
Phase 4 (experiment tooling) is mostly done. See `docs/PROGRESS.md`.

## Commands

```bash
uv sync                                   # set up .venv (Python 3.12, pinned deps)
uv run pytest                             # all tests (~40 s); -m "not slow" for the quick set
uv run python -m crane_sim build-models   # regenerate models/*.xml after changing the generator or scenarios
uv run python -m crane_sim demo           # one scripted coin play
uv run python scripts/bridge_difficulty.py
uv run python scripts/plush_difficulty.py  # win rate per plush kind
uv run python -m crane_backend            # game server on :8000 (serves frontend/dist)
(cd frontend && npm ci && npm test && npm run typecheck && npm run build)
(cd frontend && npm run e2e)              # browser end-to-end (~5 min)
BLENDER=/path/to/blender scripts/build_assets.sh   # after changing scenarios/generator/blender scripts
```

## Code map

- `src/crane_sim/scenario.py`: all tunable parameters plus YAML loading and validation.
- `src/crane_sim/model_builder.py`: scenario to MJCF (fingers, pairs, actuators).
- `src/crane_sim/physics.py`: MuJoCo wrapper, the only owner of physical state.
- `src/crane_sim/detection.py`: acquisition judgement from physical state.
- `src/crane_sim/controller.py`: claw state machine (simulation time only).
- `src/crane_sim/game.py`: coins, counters, message validation, reconnect, experiment mode.
- `src/crane_sim/params.py`: what experiment mode may change, validation, geometry offsets (D16).
- `src/crane_sim/plush.py`: plush kinds as sphere/capsule clusters and their mass properties (D18).
  Dropping plush in: `Game._on_add_prize`, `PhysicsWorld.transfer_state` (D19).
- `src/crane_sim/autoplay.py`: scripted player for tests and experiments.
- `src/crane_sim/layout.py`, `coords.py`, `gltf.py`: physics → Blender layout, axis conversion, GLB reading.
- `blender/`: `build_scene.py` (layout → .blend), `export_scene.py` (validate → GLB + manifest), `render_preview.py`.
- `backend/crane_backend/server.py`: sessions, real-time loop, WebSocket protocol.
- `frontend/src/`: `main.ts` (UI wiring), `scene.ts` (Three.js, contact overlays), `interp.ts`, `net.ts`,
  `input.ts`, `coords.ts`, `hud.ts` (countdown and parameter helpers).
- `README.ja.md` is the Japanese translation of `README.md` (the only non-English file); keep it in sync.

## Constraints

- MuJoCo is the single source of physical truth. Never decide a win by
  attachment, weld, forced movement or probability.
- Never report untested work as successful. Record reproduction commands,
  errors and anything unverified.
- Never publish externally, spend on cloud services, store secrets or make
  destructive changes without asking.
- The game uses one virtual coin per play, starting automatically from
  WAIT_COIN; no real payments. Implement input control, duplicate prevention,
  reconnection and experiment-mode separation (spec §10) and verify C01–C06.
- When the generator or a scenario changes, regenerate `models/*.xml` and the
  assets (tests enforce both).
- Win effects in the client fire only on the server's `prize_acquired` event.
- Do not prioritise detailed models or the browser UI over physics verification.
