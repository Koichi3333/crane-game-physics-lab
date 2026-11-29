# Crane Physics Lab — Development Specification v0.3 (three fingers, coin-operated)

Blender × MuJoCo × Three.js, written for Claude Code.

Design draft; implementation not yet verified when written (2026-11-29).

> This is the English edition of the v0.3 specification. The original Japanese
> source documents are not kept in this repository. Where the implementation
> had to deviate from or refine a provisional value, the reason and the
> evidence are recorded in [decisions.md](decisions.md). This file still
> describes the specification as written.

---

## 01. Project overview and architecture

### Concept

Crane Physics Lab is a real-time physics simulator built around a claw
(crane) game. Detailed cabinets and prizes are modelled in Blender, and
MuJoCo computes contact, friction, gravity and joint motion. Player input
makes prizes get pushed, rotate, slide and fall. Whether a prize is won is
decided by the physics alone. There are no probability-based wins and no
"sticky" prize attachment.

```mermaid
flowchart LR
    B["Blender<br/><small>visuals · collision shapes · joint origins</small>"] --> E["Exporter<br/><small>MJCF / GLB / manifest</small>"]
    S["Stage definition<br/><small>YAML · parameters</small>"] --> E
    E --> M["MuJoCo + Python<br/><small>the single source of physical truth</small>"]
    E --> T["Three.js<br/><small>display · cameras · user input</small>"]
    M -- state --> T
    T -- input --> M
```

*Figure 1. System architecture.*

### Principles

- The first version (MVP) is limited to the bridge stage, box prizes, three
  fingers, a virtual coin and local execution. Three fingers are the standard
  claw on every stage. Physics behaviour is verified with MuJoCo alone first.
- Then the Blender models and the browser view are connected to turn this into
  a playable game. Display and physics are separated, and MuJoCo is the single
  source of truth for physical state.
- Later: more stages, physics experiments, and AI-driven object manipulation.
  Cloud hosting, real-money payments, online play and trained AI are out of
  scope for the MVP.

### Proposed technology stack

| Layer | Technology / purpose |
|---|---|
| Asset creation | Blender, Python (bpy), GLB, OBJ/STL |
| Physics and control | Python, MuJoCo, MJCF, NumPy |
| Web display | Three.js, TypeScript, Vite |
| Communication | FastAPI + WebSocket, JSON (initial version) |
| Testing / learning | pytest; Gymnasium if needed (later) |

---

## 02. Physical mechanism and claw design

![Figure 2. Side and top concept view of the three-finger claw (not to scale)](figures/02_mechanics.svg)

### MJCF model structure

| Mechanism | Implementation notes |
|---|---|
| X/Y gantry | Two slide joints. Position control with speed and travel limits. |
| Z lift | Slide joint. Lower stop height, stop on contact, speed limit. |
| Three fingers | Three hinge joints spaced 120° apart. Independent finite-torque control, damping and joint range per finger. |
| Cable and sway | The MVP approximates the cable as a rigid vertical post. Passive ball joints or tendons may be considered later. |
| Prizes | Free joint, mass, inertia, centre of mass, collision geoms. |
| Bars and cabinet | Fixed geoms, mainly cylinders and boxes. Floor, walls and drop opening are explicit. |

### Mandatory physics rules

- All three fingers receive the same open/close command, but each finger is
  driven by its own actuator. On contact a finger pushes with finite torque.
  The finger angles are never forcibly synchronised. Joint torque is checked
  taking `forcerange` and `gear` into account.
- A prize is never re-parented to the claw or fixed with a weld. Pushing,
  pulling, grasping and slipping must all be results of contact forces.
- Visual-only geoms do not collide, and mass and inertia are never counted
  twice. Each finger is built from several convex shapes. Each hinge axis is
  tangential, at azimuths 0°/120°/240°. Verify the closing direction and
  finger-to-finger collisions.
- Initial values are in SI units: gravity 9.81 m/s², fixed timestep 0.002 s as
  a starting point. If contacts are unstable, investigate the timestep,
  damping and solver.

---

## 03. Stages, prizes and difficulty

![Figure 3. Four game styles](figures/03_modes.svg)

| Mode | Gameplay / main physics | Priority |
|---|---|---|
| Bridge | Push and rotate a box resting on bars until it drops through the gap | MVP |
| Plush | Grasp with three fingers and carry; slipping, snagging | Later |
| Slide | Push a box off a slope; effect of friction and incline | Extension |
| Ball holes | Scoop balls and drop them into a winning hole; restitution, rolling | Extension |

### Initial parameters (provisional tuning values, not measurements of a real machine)

| Item | MVP default / tuning range |
|---|---|
| Cabinet inner size (W × D × H) | 0.8 × 0.65 × 0.75 m |
| Box size and mass | 0.22 × 0.16 × 0.12 m, 0.30 kg (0.05–1.0 kg) |
| Bar diameter and effective gap | 0.025 m and 0.13 m (0.05–0.25 m) |
| Sliding friction | Set per contact pair (box, bar, claw). Initial 0.5, range 0.1–1.2 |
| Centre of mass | Box centre; adjustable per axis (limited to the inside of the box) |
| Claw and travel speed | Provisional maximum joint torque 0.15 N·m per finger. X/Y/Z at 0.15 m/s |

### Difficulty design

Bar gap, initial pose, friction, centre of mass and torque limit are stored in
the scenario. Conditions are never changed secretly during a play. The bridge
stage must have an initial layout that can be won over several plays: check the
box's short side and thickness against the gap so that a physically passable
orientation exists.

In Phase 1, three-finger grasping is first verified with a rigid prize on a
flat surface. Plush prizes are initially approximated by spheres, capsules and
similar shapes, moving to articulated multi-body models or Flex soft bodies as
needed. A rigid approximation is not to be presented as a reproduction of
cloth or stuffing deformation.

---

## 04. Game loop and controls

```mermaid
flowchart LR
    W["Insert coin<br/>WAIT_COIN"] --> A["Aim<br/>AIM"] --> D["Descend<br/>DESCEND"] --> C["Close<br/>CLOSE"] --> L["Lift<br/>LIFT"] --> R["Return<br/>RETURN"] --> O["Open<br/>RELEASE"] --> S["Judge<br/>SETTLE"]
    S -- "record result → back to coin wait (unwon prizes stay where they are)" --> W
```

*Figure 4. From coin insertion to the end of one play. One coin starts the play automatically.*

### State transitions and input control

| State | Behaviour / transition |
|---|---|
| WAIT_COIN / AIM | No movement while waiting. One coin starts the play automatically. In AIM the claw moves in X/Y, and confirming starts the descent. |
| DESCEND | Stops at the lower limit, on contact, or on timeout. |
| CLOSE | Close command to all three joints. After a set time, keep the finite torque and start lifting. |
| LIFT / RETURN | Raise Z, then move to the carry position. On the bridge stage the prize normally stays on the bars. |
| RELEASE / SETTLE | Open the claw. Decide from the physical state whether a prize passed through the drop area. |
| RESULT / WAIT_COIN | Record the won IDs exactly once. Unwon prizes keep their pose; wait for the next coin. |

See chapter 10 for coin acceptance, reconnection and counters.

### Controls and acquisition

- Insert a coin with the on-screen button or the C key. On PC: arrow keys/WASD
  plus Space. On touch: direction buttons plus a confirm button. The MVP allows
  free X/Y movement; the arcade-style one-way X-then-Y control is an
  additional mode.
- Acquisition checks the whole prize, not only its centre: it must have passed
  the acquisition boundary and be inside the exit. The drop is recorded, and
  the prize is counted once, after it has come to rest. The ball-holes stage
  uses its own hole-specific judgement.
- A failed play keeps the prize layout. Only a reset or a stage change
  re-initialises it. Errors and timeouts have a safe stop and recovery path.
- State transitions use simulation time and never depend on browser FPS or
  WebSocket latency. Repeated rapid input and disconnects stop movement input.

---

## 05. Screen design and experiment mode

![Figure 5. Coin-wait screen (design draft)](figures/05_ui.svg)

### Display and controls

- Front, side, top and free camera views. The glass cabinet, lighting and
  prize textures are made in Blender and exported as GLB. Switching cameras
  never affects the physical state.
- Game mode: insert coin, coins used, prizes won, control buttons, state
  display. Parameter changes are hidden. No control before a coin is inserted.
- Experiment mode: adjust friction, mass, centre of mass, bar gap, torque and
  travel speed. Visualise contact points, force vectors, centre of mass and
  collision shapes. Slow motion, pause and single-step.
- Parameter changes are, as a rule, applied at reset: the model is regenerated
  with consistent mass and inertia. This prevents unintended changes during a
  play.

### Save and replay

Local browser storage keeps prizes won, settings and the selected stage.
Restoring physical state and replay come later and will record the model
version, seed, initial state and tick-stamped inputs. Reproducibility is
verified with the same version, settings and runtime conditions. Exact
agreement across different environments is not guaranteed.

### Sound and effects

Coin insertion, motor, contact and win sounds and effects are added. A win
effect plays only after the physics has decided the win. Effects that only make
it look as if a prize was won are forbidden.

---

## 06. Blender assets, coordinates and conversion

```mermaid
flowchart LR
    BL["Blender .blend<br/><small>VIS / COL / JNT / SITE</small>"] --> EX["Exporter<br/><small>ID · coordinate · dimension checks</small>"]
    EX --> MF["manifest.json<br/><small>IDs · poses · asset references</small>"]
    EX --> XM["scene.xml + meshes<br/><small>physics · simple shapes first</small>"]
    EX --> GL["scene.glb<br/><small>display · PBR materials</small>"]
```

*Figure 6. Asset conversion pipeline.*

### Asset naming

| Prefix | Content / examples |
|---|---|
| `VIS_` | Rendering only. `VIS_Cabinet`, `VIS_Claw_01`–`03`, `VIS_Prize_001` |
| `COL_` | Collision. `COL_Claw_01`–`03`, `COL_Prize_001` |
| `JNT_` | Empty marking a joint origin and axis. `JNT_Claw_01`–`03` |
| `SITE_` | Judgement / observation positions. `SITE_DropZone` |

### Exporter requirements

- Blender units are metres; right-handed, Z-up (X right, Y away from the
  viewer, Z up). Apply scale and rotation; keep parent transforms and joint
  origins. Convert COL shapes to primitives, splitting into convex meshes when
  needed.
- MuJoCo uses a Z-up world as well; convert to GLB's Y-up. Vector example:
  (x, y, z) → (x, z, −y). Orientation uses the basis change
  R_gl = C R_mj C⁻¹. Account for the quaternion order difference: MuJoCo is
  wxyz and Three.js is xyzw.
- Do not apply the GLB export axis conversion twice. Align each moving node
  with its body origin and store any required mesh offset in the manifest.
- `manifest.json` contains body IDs, render node names, asset references,
  origin offsets, and the unit and coordinate conventions. Duplicate IDs,
  unapplied scale, unsupported shapes and missing files are reported as
  errors.

### Outputs

`scene.xml` (MJCF), `scene.glb` (display), collision meshes, `manifest.json`
(mapping). A hand-made minimal MJCF comes first; the exporter is built after
that.

---

## 07. Runtime architecture and data contract

### Separating simulation and rendering

| Process | Initial implementation |
|---|---|
| Physics loop | `mj_step` at a fixed 2 ms. Control input is applied on tick boundaries. |
| Control loop | About 50 Hz. Updates the state machine and position/force limits. |
| State broadcast | About 30 Hz. Sends body poses; the renderer interpolates. |
| Rendering | `requestAnimationFrame`, target 60 FPS (device dependent). |
| Session | MVP: one local player. The backend owns all state. |

### WebSocket message examples

```json
{"type":"input","seq":17,"move":[1,0],"action":"aim"}
{"type":"state","tick":1500,"time":3.0,"phase":"AIM",
 "bodies":[{"id":"prize_001","pos":[0,0,0.2],
 "quat_wxyz":[1,0,0,0]}],"obtained":0,"coins_used":1,"play_id":1}
{"type":"event","event":"prize_acquired","id":"prize_001"}
```

- Inputs are validated against the allowed actions, numeric ranges and the
  current state. Old `seq` values and abnormal values are rejected. On first
  connection, check the scene version and manifest, then send the full state.
- Only the server issues prize-acquired events. State updates and inputs are
  asynchronous; physics time stays constant even if rendering is slow. Under
  overload, report the delay explicitly; never change the timestep silently.

### Connecting AI (later)

Add Gymnasium-style `reset`/`step`. Observations: joint and prize poses, camera
RGB (depth if needed), contact information. Actions: X/Y movement and start,
later continuous control. Learning environments do not need virtual coins. The
reward is mainly acquisition success, optionally with a per-play penalty.
Distinguish termination from timeout.

Datasets store episode ID, tick, images, actions, physical state, contact
forces, success, model version and seed. Imitation learning, reinforcement
learning, VLA, CBD and similar integrations live in separate adapters and add
no dependencies to the MVP.

---

## 08. Repository and Claude Code development rules

### Proposed repository layout

```text
crane-game-simulator/
├── README.md / CLAUDE.md / AGENTS.md
├── docs/                 # this spec, design decisions, progress, figures
├── blender/              # .blend, export_scene.py
├── assets/               # generated GLB, collision meshes, manifest
├── models/               # MJCF, base mechanism, stages
├── src/crane_sim/        # physics.py, controller.py, scenario.py
├── backend/              # FastAPI, WebSocket
├── frontend/             # TypeScript, Three.js, Vite
├── scenarios/            # bridge.yaml etc.
├── learning/             # later: Gymnasium env, recorder
├── tests/                # physics, control, communication, integration
└── pyproject.toml / lockfile
```

Do not name a Python package `mujoco` (it would shadow the official library).
State in the README how large `.blend` files, videos and generated files are
managed; use Git LFS when needed.

### Instructions for Claude Code

- First read this spec, CLAUDE.md and AGENTS.md. Check the environment and
  dependency versions; record the development plan and design decisions.
  Check unverified APIs against official documentation.
- Phase 1 first: minimal MJCF, finite-torque three-finger control, box and
  bars, acquisition judgement and headless tests. A finished renderer is not a
  substitute for physics verification.
- Implement in small feature steps and run the tests. Record successes,
  failures, known issues and reproduction steps in `docs/PROGRESS.md`.
- Pin dependency versions. The README lists setup, run, test and asset
  generation commands. No public release, cloud spending, storing secrets or
  destructive file changes without the user's permission.

### Runtime environment

Aim for local CPU execution in a Python virtual environment first. Blender
runs with the GUI or in background mode. The browser view is served by a local
server. In headless environments such as Codespaces, provide GUI-independent
physics tests and check separately whether image rendering is available.

---

## 09. Roadmap and acceptance

### Phases and deliverables

| Phase | Scope | Done when |
|---|---|---|
| 1 Physics PoC | Box, bars, three fingers, flat grasp test, acquisition judgement | Finger contacts, grasping, slipping and box movement are confirmed in logs |
| 2 Visuals | Blender, GLB, conversion, mapping to physics | Pose, origin and size of every body match |
| 3 Game | Three.js, networking, coin insertion, prize count, saved settings | Playable from coin insertion through result to the next coin |
| 4 Experiments | Contact and centre-of-mass display, stage and condition changes | Behaviour can be compared across conditions |
| 5 AI | Recording, Gymnasium, learning adapters | Automatic play and data export work |

### Acceptance tests for Phases 1–3

| ID | Check / pass condition |
|---|---|
| P01 | The box stays stable on the bars for 10 s. No NaN, no explosive divergence, no falling through the floor. |
| P02 | Contacts of the three fingers are recorded individually. The box pose changes, and the box does not unnaturally follow the claw without contact. |
| P03 | A test prize on a flat surface is grasped and lifted by three fingers. A comparison case confirms that a weak torque lets it slip. |
| P04 | A box counts only when it passed the acquisition boundary. No count without passing, no double counting. |
| P05 | Unwon prize poses are kept between plays. Reset restores the initial layout. |
| P06 | Same settings and input sequence reproduce the result in the same environment within a numerical tolerance. |
| P07 | State transitions including coin wait, input rejection, stop on disconnect and timeout recovery. |
| P08 | Rendered pose matches physical pose for known coordinates and 90° rotations. |

### Open items and tuning policy

Dimensions, friction, torque and so on are provisional. Without measurements of
a real machine, real-machine behaviour is not guaranteed. Tune from logs and
videos of minimal cases. Soft bodies and the cable will be refined step by
step. Balance physics accuracy against rendering performance by measurement.

### Official references

- MuJoCo Modeling: <https://mujoco.readthedocs.io/en/stable/modeling.html>
- MuJoCo XML Reference: <https://mujoco.readthedocs.io/en/stable/XMLreference.html>
- Blender glTF: <https://docs.blender.org/manual/en/latest/addons/scene_gltf2.html>

---

## 10. Coin insertion and credit management (mandatory)

### Basic rules

One virtual coin buys one play. The initial screen is WAIT_COIN. The insert
button or the C key is accepted and moves straight to AIM; there is no separate
START button. Real money, purchases, cash-out and a physical coin slot are out
of MVP scope. Virtual coins are free and can be inserted any number of times.

### Restrictions during a play

Coins outside WAIT_COIN are rejected (no reservation, no extra charge). Move
and drop commands are accepted only in AIM. After the drop the machine runs
automatically and returns to WAIT_COIN after RESULT. A failed play does not
return the coin, and unwon prizes keep their layout. When every prize has been
won, prompt for a new stage or a restock; coins cannot be inserted into an
empty stage.

### Counters and reconnection

The server manages `coins_used`, `play_id` and `phase`. Accepting a coin
increments `coins_used` by one and issues a `play_id`. A `request_id` prevents
duplicate processing of an insert request within the session. Reconnecting
fetches the same session state again and never charges again. A disconnect
during AIM stops movement; the play continues after reconnecting. Automatic
phases always complete safely. Restoring a play after a server restart is out
of MVP scope.

### Screen and experiment mode

Before a coin and during automatic phases, the direction and drop buttons are
disabled. The coin sound and "controls enabled" indication appear only after a
coin is accepted. Experiment mode is free, and independent of the game's coin
and prize counters. Mode changes and resets are allowed only while idle. A
stage reset does not clear the coin total; a new session initialises it.

### Messages and implementation

Example: `{"type":"coin_insert","request_id":"c-001"}`. The reply is a `state`
with `phase`, `coins_used` and `play_id`. A rejection returns an `event` with a
reason and changes nothing. Acceptance, counting and the AIM transition happen
in one control step. The state machine is tested in Phase 1; UI and sound
effects are connected in Phase 3.

### Acceptance tests

| ID | Pass condition |
|---|---|
| C01 | Moving and dropping are rejected before a coin; neither prizes nor the claw can be operated. |
| C02 | One coin moves to AIM and increases the coin total by exactly one. |
| C03 | Rapid repeats, resending the same `request_id` and coins during a play cause no extra charge. |
| C04 | After success or failure the game returns to coin wait and the unwon prize layout is kept. |
| C05 | Reconnecting restores the state without charging another coin. |
| C06 | Experiment-mode trials are free and do not change the game counters. |
