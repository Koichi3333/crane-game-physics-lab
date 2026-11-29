# Crane Physics Lab

A claw-machine simulator in which **physics alone decides every win**. MuJoCo
computes contact, friction, gravity and joint motion. A prize drops only
because the three-finger claw pushed, rotated, dragged or lifted it. There are
no probability rolls, no sticky attachment and no teleporting.

The game is one virtual coin per play: insert a coin, aim, drop, and the
machine runs the rest automatically before waiting for the next coin.

**Status:** playable in the browser. Phases 1–3 are complete and tested:
the physics proof of concept, the Blender assets, and the web game with
virtual coins. Experiment tooling (Phase 4) has started. See
[docs/PROGRESS.md](docs/PROGRESS.md).

![Bridge stage rendered from the exported assets](docs/figures/preview_bridge.png)

| Document | Content |
|---|---|
| [docs/specification.md](docs/specification.md) | Development specification v0.3 (authoritative design) |
| [docs/decisions.md](docs/decisions.md) | Design decisions and the experiments behind them |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Plan, test results, known issues, next tasks |
| [docs/references/](docs/references/) | Reference renders for the Phase 2 Blender models |
| [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) | Rules for coding agents |

## Play

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the
pinned dependencies) and Node.js 20 or newer.

```bash
uv sync
(cd frontend && npm ci && npm run build)
uv run python -m crane_backend          # then open http://127.0.0.1:8000
```

Insert a coin (button or **C**), aim with the arrows or **WASD**, drop with
**Space**. The claw descends, closes, lifts and returns by itself; a prize is
counted only when the physics has dropped it into the exit. Experiment mode
(free trials), stage selection, reset and the collision-shape view are under
*Experiment mode / stage / settings*.

For frontend development, run the backend and `npm run dev` in `frontend/`
(http://127.0.0.1:5173, proxied to the backend).

## Test and tools

```bash
uv run pytest                          # physics, game rules, assets, backend (~45 s)
uv run pytest -m "not slow"            # quick set (~15 s)
(cd frontend && npm test)              # unit tests (coordinate conversion, interpolation, input)
(cd frontend && npm run e2e)           # real browser: coin -> play -> result -> resume (~2 min)

# one scripted coin play on the bridge stage, printed as JSON events
uv run python -m crane_sim demo
uv run python -m crane_sim demo --scenario scenarios/flat_grasp.yaml

# how many plays a greedy look-ahead player needs to win the bridge
uv run python scripts/bridge_difficulty.py --max-plays 10

# regenerate models/*.xml after changing scenarios or the generator
uv run python -m crane_sim build-models

# optional: PNG snapshot (headless Linux needs libosmesa6)
MUJOCO_GL=osmesa uv run python -m crane_sim render --out snapshot.png

# rebuild Blender scenes and exported assets (Blender 4.2 LTS)
BLENDER=/path/to/blender scripts/build_assets.sh --preview
```

## How it works

```text
scenarios/*.yaml ──> Scenario ──> model_builder ──> MJCF ──> PhysicsWorld (MuJoCo, 2 ms steps)
                                                                 │
           client messages ──> Game (coins, validation) ──> ClawController (50 Hz state machine)
                                      │                          │
                                      └──── AcquisitionJudge <───┘  (reads physical state only)
```

- **Claw:** X/Y gantry and a lift winch (slide joints) carry a hub with three
  hinged fingers at 0°/120°/240°. Each finger has its own position actuator
  capped at 0.15 N·m, so on contact a finger stops at its own angle. The winch
  can only pull: when the claw lands on something, the cable goes slack.
- **Stages:** `bridge` (a box across two bars over a prize pit) and
  `flat_grasp` (a ball on a deck with a front-left chute, for grasp tests).
- **Acquisition:** every point of the prize must be below the boundary and
  inside the exit, and the prize must have come to rest. Each prize counts once.
- **Session:** `coin_insert` carries a `request_id`, and duplicates never
  charge twice. Inputs have increasing `seq` numbers and are accepted only in
  AIM. Reconnecting restores the session without charging. Experiment mode is
  free and keeps separate counters.

- **Assets:** the compiled physics model is exported as a layout, Blender
  builds the scene around it (white cabinet, pink lighting, chrome claw), and
  the exporter writes `scene.glb`, `collision.glb` and `manifest.json`. Tests
  read the GLB files back and check every pose and collision size against MuJoCo.
- **Web:** FastAPI streams state at 30 Hz over a WebSocket; the Three.js client
  converts MuJoCo Z-up poses to glTF Y-up, interpolates them and renders them.

WebSocket message examples:

```json
{"type": "coin_insert", "request_id": "c-001"}
{"type": "input", "seq": 17, "move": [1, 0], "action": "aim"}
{"type": "input", "seq": 18, "move": [0, 0], "action": "drop"}
{"type": "event", "event": "prize_acquired", "id": "prize_001", "play_id": 3}
```

## Repository layout

```text
src/crane_sim/   physics core, state machine, coin session (Python package)
backend/         FastAPI + WebSocket server (crane_backend)
frontend/        TypeScript + Three.js + Vite client, unit and e2e tests
blender/         scene builder, exporter and preview renderer (run inside Blender)
assets/          exported GLB + manifest per stage (generated, committed)
scenarios/       stage definitions (YAML): bridge.yaml, flat_grasp.yaml
models/          generated MJCF snapshots (do not edit by hand)
scripts/         asset build, experiments and tuning tools
tests/           Python tests (acceptance P01-P08, C01-C06, backend)
docs/            specification, decisions, progress, figures, references
```

Planned: `learning/` (Phase 5).

## Large files

Reference images in `docs/references/` are 1600 px JPEGs, about 150 KB each.
Exported GLB files (about 0.5 MB per stage) are committed so the game runs
without Blender. `.blend` files are generated under `build/` and not tracked;
hand-made `.blend` files or videos should go through Git LFS. Every generated
file can be rebuilt with a command listed here.

## License

Apache License 2.0. See [LICENSE](LICENSE).
