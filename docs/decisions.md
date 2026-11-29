# Design decisions

Each entry: what was decided, why, the evidence, and what it affects.
Values in the specification are provisional; when an experiment showed that a
value or modelling choice did not work, the change is recorded here.
Re-run any experiment with the commands given.

## D01 — Python 3.12 + MuJoCo 3.3.7 (pinned)

- The system Python is 3.14, but MuJoCo 3.3.x has no 3.14 wheels. MuJoCo 4.0.x
  exists on PyPI but restructures packaging (`mujoco-core`, `mujoco-studio`).
  Its API was not verified for this project, so it was not adopted yet.
- `requires-python = ">=3.12,<3.13"`; all runtime and dev dependencies are
  pinned in `pyproject.toml`, and `uv.lock` locks transitive dependencies.
- Upgrading MuJoCo is a separate task: bump the pin, run the full suite and
  compare `scripts/bridge_difficulty.py` output.

## D02 — The MJCF is generated from the scenario

- The spec requires parameter changes to be applied at reset by regenerating
  the model with consistent mass and inertia (§5). `crane_sim.model_builder`
  turns a validated `Scenario` into MJCF. `models/*.xml` are committed snapshots
  for inspection; `tests/test_model.py` fails if they are out of date.
  Regenerate with `uv run python -m crane_sim build-models`.
- The Blender exporter (Phase 2) will produce the visual GLB and manifest
  against these body names. The hand-written-first rule from §6 is met by the
  generator, which is the hand-made minimal model expressed as code.

## D03 — Friction per contact pair via explicit `<pair>` elements

- MuJoCo combines two geoms' friction with `max`, so per-pair values (§3:
  box-bar, box-claw, box-floor) cannot be set on geoms alone. Dynamic contacts
  between each prize and the world, claw head and fingers are excluded with
  `<exclude>`, and explicit `<pair>` elements with the scenario's friction
  replace them. Prize-to-prize contacts stay dynamic and use `friction.prize_prize`.
- Pairs use `condim=4` (torsional friction) so a prize cannot spin freely on a
  single contact point.

## D04 — Pyramidal friction cone (not elliptic)

- With `cone="elliptic"`, the box resting on the bars crept steadily along the
  bars at about 0.05 mm/s (1.4–1.7 mm over 28 s after settling). `noslip`
  iterations, `condim=3` and disabling `multiccd` did not change it. With
  `cone="pyramidal"` (MuJoCo's default) the drift was below 0.1 mm over 28 s and
  P01 now measures a peak speed below 1e-6 m/s after settling.
- `impratio=10` is kept. The cone can be switched per scenario (`physics.cone`).

## D05 — Bridge box orientation: the long side spans the bars

- With the spec's literal layout (0.16 m side across a 0.13 m gap, 0.22 m side
  along the bars), the box overhangs the bar centrelines by only 2.5 mm. A sweep
  of 40 aim points and a 12-play greedy look-ahead search moved the box by at
  most a few millimetres. Its across-the-bars span never dropped below
  0.16 m, so it could never be won.
- Rotating the box 90° in yaw (same dimensions, 0.22 m across the bars, 3.25 cm
  overhang on each side) matches how real bridge stages are set up. It also
  keeps the spec's passability rule: the 0.12 m thickness is narrower than the
  0.13 m gap, so a tipped box can drop through. `Scenario.bridge_passable()`
  checks this from the actual orientation.
- Affects: `scenarios/bridge.yaml` (`euler_deg: [0, 0, 90]`).

## D06 — Claw proportions and mass (not given in the spec)

- The first claw (hub r = 0.045 m, fingers 0.085 m, head 0.25 kg) was smaller
  than in the reference renders. Its fingertips always landed on the box top,
  never past an edge. A 12-play look-ahead search could not win the bridge.
- New defaults, sized after `docs/references/03_three_finger_claw.jpg`: hub
  radius 0.05 m, finger length 0.12 m plus a 0.03 × 0.025 m inward hook, head
  0.6 kg plus three 0.03 kg fingers. The per-finger torque limit stays at the
  spec's 0.15 N·m.
- Physics note: a fingertip resting on the box acts as a strut. Friction at
  the tip (up to μ·N) pushes sideways at the top of the box and resists tipping.
  Pressing on an overhang with the claw's weight alone therefore rarely tips
  the box. Plays move it by dragging and rotating it instead, which is the
  "push and rotate" mechanism described in §3.

## D07 — The lift is a winch that can only pull, and takes up slack before closing

- `act_lift` has `forcerange = [0, F]`. While the claw descends, its own weight
  pulls it down. When it lands on something the cable goes slack and the claw
  rests on it: that is the "stop on contact" (§2), detected as the tracking
  error exceeding `claw.blocked_error` for 60 ms.
- After the stop, the winch reels in `claw.slack_takeup` (default 0.02 m)
  before the fingers close. Without it the claw's weight sits on its
  fingertips. Closing swings the hooked tips about 1 cm downward, and with
  floor friction that needs more than 0.15 N·m, so the fingers jammed open: 2
  of 25 grasps succeeded with a 4 mm take-up versus 18 of 25 with 20 mm (sphere
  prize, aim error within ±2 cm). The pressing still happens at landing.
- `slack_takeup = 0` restores the "claw keeps resting on the prize" behaviour for
  experiments.

## D08 — Gantry acceleration limit

- Jumping the X/Y target straight to full speed jerked the claw and shook
  prizes loose during RETURN. The controller now ramps the commanded velocity
  with `claw.accel_xy = 0.4 m/s²` and decelerates on approach (AIM and RETURN).

## D09 — Flat-grasp test prize is a ball

- A flat-bottomed object (cylinder or box) on the deck can only be gripped near
  its base, below its centre of mass, because the fingertips reach the deck first.
  It then hangs like an inverted pendulum: small tilts during the carry grow
  until it falls out. That is realistic, but useless as the P03 reference case.
- The test prize is a rigid 9 cm, 0.10 kg ball, which §3 suggests as the first
  approximation of a plush toy. The hooks close under its equator and cradle it.
  Torque sweep (aimed at the centre): 0.005 and 0.01 N·m do not lift it, 0.02
  lifts it about 8 cm before it slips, 0.03 drops it during the carry, and 0.05 N·m
  and above deliver it. This is not a model of plush deformation.
- Chute walls under the deck keep a dropped prize inside the exit volume.

## D10 — Acquisition volume and tolerances

- Bridge: the whole pit under the bars is the exit (x ±0.40, y ±0.325). The
  boundary is `z < 0.29 m`, just under the bar bottoms at 0.3075 m. A dropped box
  can come to rest leaning on the front wall with a corner at about 0.27 m, and
  must still count.
- `drop_zone.xy_tolerance = 5 mm`: a prize resting against a wall that bounds
  the zone sits a fraction of a millimetre inside the wall through contact
  penetration.
- A prize counts once, after every point of its collision shape is inside and it
  has been at rest (< 0.03 m/s, < 0.5 rad/s) for 0.3 s. The judge runs on every
  control tick, not only in SETTLE, so a prize pushed off during DESCEND is
  credited to the play that dropped it.

## D11 — Session and coin rules that the spec left open

- **request_id is one-shot:** any `coin_insert` request id that was answered,
  whether accepted or rejected, returns its original outcome when resent
  (`coin_duplicate`). This means a coin rejected during a play is never "reserved"
  and silently consumed later.
- **AIM timer while disconnected:** the 30 s AIM timer pauses while the client
  is disconnected, so reconnecting continues the play (§10). After
  `timing.disconnect_grace = 60 s` without a client, the claw drops
  automatically and the play completes safely.
- **Move inputs expire:** each `move` input holds for `timing.move_hold = 0.3 s`
  of simulation time; the client must keep sending while a key is held. A lost
  connection or a stalled client can therefore never leave the claw moving.
- **Mode switch rebuilds the stage:** switching between game and experiment
  modes (only allowed while idle) rebuilds the stage. Experiment parameters and
  layouts never leak into the game, and the game always uses the base scenario.
- **Physics error:** if MuJoCo reports a bad state (NaN or a blow-up; MuJoCo
  then resets its data silently, so its warning counters are checked), the
  stage is rebuilt in its initial layout and the session returns to idle with
  an `error` event. **A game play interrupted this way is refunded** (decided
  by the user, 2026-11-29): `coins_used` goes back down by one,
  `coins_refunded` goes up by one, and a `coin_refunded` event names the play.
  The play id is not reused. Prizes already confirmed before the error stay
  won. Errors while idle or during free experiment trials refund nothing.
  Rebuilding the stage restores its initial layout, so it acts as a restock.

## D12 — Scripted look-ahead is a tuning tool, not game logic

- `scripts/bridge_difficulty.py` deep-copies the game to try aim points ahead
  of each play. It is used only to measure difficulty; the plays it commits are
  ordinary coin plays. Current bridge result with the default scenario: won on
  play 3 with greedy look-ahead. On a 2.5 cm × 2 cm grid of 299 first-play aim
  points, 1 wins outright (0.3%) and 33 move the box by more than 5 mm.

## D13 — Asset pipeline runs from physics to Blender, and is checked both ways

- The spec draws the pipeline as Blender → exporter → MJCF. Here the physics
  model is already generated from the scenario (D02), so the direction is:
  scenario → MJCF → layout JSON (`python -m crane_sim export-layout`) →
  `blender/build_scene.py` → `.blend` → `blender/export_scene.py` →
  `assets/<stage>/{scene.glb, collision.glb, manifest.json}`.
- `COL_` meshes, `JNT_` empties and `BODY_` nodes are placed from the compiled
  MuJoCo model. `VIS_` geometry is decorative and modelled around them after
  `docs/references/`.
- `tests/test_p08_assets.py` reads the GLB files back and checks every body
  node pose and every collision size and pose against MuJoCo. A stale asset
  therefore fails the tests.
- Body nodes are top-level with world poses, matching what the server streams.
  The renderer sets them directly and needs no hierarchy maths.
- `.blend` files are intermediates under `build/` (not tracked). The GLB files
  (about 0.5 MB each) are committed so the game runs without Blender. Hand-made
  `.blend` refinements should later be tracked with Git LFS.
- The lift cable is a unit-length mesh that the renderer stretches between the
  carriage and the claw head, declared in `manifest.stretch`.
- Blender 4.2.23 LTS (released 2026-07-21) is the reference version.

## D14 — Backend sessions

- One session per browser tab: the session id lives in `sessionStorage`, so
  reloading the page resumes the same game. A new tab is a new session with
  fresh counters (spec §10: "a new session initialises them").
- Each session runs its own real-time loop (2 ms physics, 50 Hz control,
  30 Hz state). When the host falls behind, the simulation slows down and
  `state.lag_ms` reports it; the timestep is never changed (spec §7).
- Limits: 8 sessions, 60 messages/s per socket. Sessions disconnected for
  10 minutes are dropped; the claw drops automatically 60 s after a
  disconnect during AIM (D11).
- Stage changes keep the session counters (`Game.change_stage`).
- Stack: FastAPI 0.162.0, uvicorn 0.54.0, websockets 17.3. The newest
  releases were skipped in favour of versions at least two weeks old.

## D15 — Frontend

- Vite 6.4.6, TypeScript 5.9.3, three 0.187.0, Vitest 4.1.12, Playwright
  1.64.1 (all pinned in `package.json` and `package-lock.json`).
- The client interpolates poses 100 ms behind the newest server state. It
  never predicts physics.
- Win sounds and effects play only on the server's `prize_acquired` event.
- Controls map to MuJoCo axes regardless of camera: right is +X, up is +Y
  (into the cabinet), as on an arcade panel.
- Vite bundles go to `/static` because `/assets` serves the exported 3D assets.
- `window.__craneState` exposes the last server state, read-only, for the
  end-to-end test.
