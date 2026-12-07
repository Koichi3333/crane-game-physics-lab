# Crane Physics Lab

**English** | [日本語](README.ja.md)

[![Status: experimental](https://img.shields.io/badge/status-experimental-orange)](docs/PROGRESS.md)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Physics: MuJoCo](https://img.shields.io/badge/physics-MuJoCo%203.3-2E7D32)](https://github.com/google-deepmind/mujoco)
[![Contributors wanted](https://img.shields.io/badge/contributors-wanted-ff69b4)](CONTRIBUTING.md)

A claw-machine simulator in which **physics alone decides every win**. MuJoCo
computes contact, friction, gravity and joint motion. A prize drops only
because the three-finger claw pushed, rotated, dragged or lifted it. There are
no probability rolls, no sticky attachment and no teleporting.

The game is one virtual coin per play: insert a coin, aim, drop, and the
machine runs the rest automatically before waiting for the next coin.

**Status:** playable in the browser. Phases 1–3 are complete and tested:
the physics proof of concept, the Blender assets, and the web game with
virtual coins. Experiment tooling (Phase 4) offers parameter changes,
contact-force and centre-of-mass views, pause, single step and slow motion.
See [docs/PROGRESS.md](docs/PROGRESS.md).

![One coin on the plush stage: the claw lifts a bear and drops it into the chute](docs/figures/play_plush.gif)

<sub>One coin on the plush stage, in the browser client. The aim is scripted;
everything after the drop is MuJoCo. This aim is one of 3 of the 9 points
tried within 5 mm of the bear that win. Rebuild with `scripts/make_demo_gif.sh`.</sub>

| Document | Content |
|---|---|
| [docs/specification.md](docs/specification.md) | Development specification v0.3 (authoritative design) |
| [docs/decisions.md](docs/decisions.md) | Design decisions and the experiments behind them |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Plan, test results, known issues, next tasks |
| [docs/references/](docs/references/) | Reference renders for the Phase 2 Blender models |
| [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) | Rules for coding agents |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to report findings and contribute |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Third-party software and the AI-generated reference images |

## Play

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the
pinned dependencies) and Node.js 20 or newer.

```bash
uv sync
(cd frontend && npm ci && npm run build)
uv run python -m crane_backend          # then open http://127.0.0.1:8000
```

Insert a coin (button or **C**), aim with the arrows or **WASD**, drop with
**Space**. The countdown at the top right shows the aiming time left; it turns
pink for the last 5 seconds, and the claw drops by itself at zero. The claw
descends, closes, lifts and returns by itself; a prize is counted only when the
physics has dropped it into the exit.

Experiment mode (free trials), stage selection, reset and the collision-shape
view are under *Experiment mode / stage / settings*. There you can also
**drop plush into the machine** while it is idle: choose a bear, a bunny or a
panda, then *Random spot*, or *Pick a spot* and click in the view (the top view
is easiest). *Pick a spot* stays on until you press *Done picking*: click the
same spot again and again to pile plush up. The plush falls in under physics
and lands on whatever is below it, the deck or other plush. Up to 20 prizes
fit; *Reset stage* returns the stage to its starting contents. In experiment mode the
panel adds:

- **Pause** (**P**), **Step** (**N**, one 20 ms control tick) and slow motion
  (1x, 0.5x, 0.25x, 0.1x).
- Contact points (red), contact forces on the touched body (yellow, 4 cm per
  newton) and each prize's centre of mass (blue).
- Parameters: friction (prize against bar, claw, floor), prize mass, centre of
  mass offset, finger torque limit, gantry and lift speed, bar gap. *Apply and
  reset* rebuilds the stage with them; *Defaults* restores the stage.

For frontend development, run the backend and `npm run dev` in `frontend/`
(http://127.0.0.1:5173, proxied to the backend).

## Test and tools

```bash
uv run pytest                          # physics, game rules, assets, backend (~45 s)
uv run pytest -m "not slow"            # quick set (~15 s)
(cd frontend && npm test)              # unit tests (coordinate conversion, interpolation, input)
(cd frontend && npm run e2e)           # real browser: coin -> play -> result -> resume, experiment tools

# one scripted coin play on the bridge stage, printed as JSON events
uv run python -m crane_sim demo
uv run python -m crane_sim demo --scenario scenarios/flat_grasp.yaml

# how many plays a greedy look-ahead player needs to win the bridge
uv run python scripts/bridge_difficulty.py --max-plays 10

# how often a well-aimed play wins each plush kind
uv run python scripts/plush_difficulty.py --yaw 0 --yaw 90

# rebuild the README GIF: one winning plush play rendered by the browser client (~10 min)
scripts/make_demo_gif.sh

# rebuild the plush stage's starting heap (writes scenarios/plush.yaml)
uv run python scripts/make_pile.py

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
- **Stages:** `bridge` (a box across two bars over a prize pit),
  `plush` (a heap of bears, bunnies and pandas on a deck with a front-left
  chute) and
  `flat_grasp` (a ball on the same deck, for grasp tests).
- **Plush:** each plush is one rigid body built from spheres and capsules,
  with its mass spread over the parts. The **bear** has a low centre of mass.
  The **bunny** has a heavy head and smooth fabric, so it is top-heavy and
  slippery. The **panda** is the biggest and heaviest. All three are heavy
  enough for the finite finger torque that a plush often comes up in the claw
  and then slips out under its own weight. With well-aimed drops the bear is
  won about 18 % of the time, the bunny 16 % and the panda 19 %
  (`scripts/plush_difficulty.py`).
- **Heaps:** plush fabric resists rolling and grips other plush (rolling
  friction, fur-on-fur friction 1.0), so plush can rest on each other. The
  plush stage starts as a heap in the back-right corner, built by dropping
  plush in MuJoCo (`scripts/make_pile.py`); nothing holds it but contacts.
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
{"type": "sim_control", "pause": true}
{"type": "sim_control", "step": 1}
{"type": "reset", "params": {"bars.gap": 0.15, "prizes.0.mass": 0.5}}
{"type": "add_prize", "kind": "panda", "pos": [0.05, 0.10]}
```

## Repository layout

```text
src/crane_sim/   physics core, state machine, coin session (Python package)
backend/         FastAPI + WebSocket server (crane_backend)
frontend/        TypeScript + Three.js + Vite client, unit and e2e tests
blender/         scene builder, exporter and preview renderer (run inside Blender)
assets/          exported GLB + manifest per stage (generated, committed)
scenarios/       stage definitions (YAML): bridge.yaml, plush.yaml, flat_grasp.yaml
models/          generated MJCF snapshots (do not edit by hand)
scripts/         asset build, experiments and tuning tools
tests/           Python tests (acceptance P01-P08, C01-C06, backend)
docs/            specification, decisions, progress, figures, references
```

Planned: `learning/` (Phase 5).

## Large files

Reference images in `docs/references/` are 1600 px JPEGs, about 150 KB each.
Exported GLB files (0.9-1.5 MB per stage) are committed so the game runs
without Blender. The README GIF (`docs/figures/play_plush.gif`, about 0.8 MB)
is generated by `scripts/make_demo_gif.sh`. `.blend` files are generated under `build/` and not tracked;
hand-made `.blend` files or videos should go through Git LFS. Every generated
file can be rebuilt with a command listed here.

## License and third-party materials

The repository's original source code and documentation are licensed under
**Apache-2.0** ([`LICENSE`](LICENSE)) unless otherwise noted.

Third-party software and the AI-generated reference images in
`docs/references/` may carry separate terms. See
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) before redistributing them.
Contributions are welcome under the same license; see
[`CONTRIBUTING.md`](CONTRIBUTING.md).
