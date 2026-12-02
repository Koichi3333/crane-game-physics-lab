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

## D16 — Experiment parameters and how the visuals follow geometry

- `src/crane_sim/params.py` is a registry of what experiment mode may change:
  friction (prize against bar, claw, floor), prize mass, centre-of-mass
  offset, finger torque limit, gantry and lift speed, and the bar gap
  (spec §5). Every `reset` with `params` is checked against it: unknown
  paths, out-of-range values and non-numbers are rejected with
  `invalid_params`, so a client cannot change the cabinet, the drop zone or
  the timing. Ranges are chosen to keep the model stable, not from a real
  machine.
- Changes are applied by rebuilding the model at reset (spec §5), so mass and
  inertia stay consistent and nothing changes during a play.
- Geometry: only changes that *move* a static geom without changing its shape
  are allowed. The server compares the compiled base and modified models and
  sends `geom_offsets` (MuJoCo frame) in the state. The client moves the
  geom's collision node and every visual node that follows it
  (`manifest.static_follow`, written from the Blender custom property
  `follows_geom`). A change that resizes or rotates a static geom is
  rejected, because the exported meshes could not show it. The bar gap is the
  only geometric parameter today; resizing parts would need runtime meshes or
  a per-variant export and is left for later.
- Contacts (point, and the full contact force on the moving body in the world
  frame) and prize centres of mass are streamed only in experiment mode. The
  test `test_contact_forces_balance_the_weight` checks that the forces on the
  resting box add up to m·g.

## D17 — Simulation control and the countdown

- Pause, single step and slow motion (1, 0.5, 0.25, 0.1x) are experiment-only
  and live in the server session's real-time loop: the simulation clock stops
  or slows, the 2 ms timestep and 20 ms control tick never change. A step runs
  whole control ticks (1–50) while paused. Switching to game mode always
  returns to 1x, running (`Session.sync_sim_control`).
- The client scales its interpolation delay and extrapolation by the
  simulation rate, so a paused stage shows exactly the newest state and slow
  motion stays smooth. Contact overlays use the state being shown, so arrows
  stay on the interpolated bodies.
- The AIM countdown (`state.timer.aim_remaining`) comes from the controller's
  simulation-time counter, so it pauses with the simulation and while the
  player is disconnected (D11). The client shows whole seconds rounded up,
  highlights and ticks the last 5 s, and hides the timer outside AIM.

## D18 — Plush prizes: two kinds, one of them unstable

- The owner found the plush (the rigid ball of `flat_grasp`) too easy to grab
  and asked for two kinds, one of them a little unstable (2026-11-29).
- A plush is one free body made of spheres and capsules (`src/crane_sim/plush.py`).
  Each part has a share of the mass (volume x relative density). MuJoCo
  computes the centre of mass and inertia from the parts, and the model
  writes them as an explicit `<inertial>`. The geoms carry no mass of their
  own, so nothing is counted twice. Each part gets the per-pair friction
  pairs (D03), scaled by the kind's `friction_scale` (fabric).
- **Bear**: round body, low centre of mass, normal fabric friction.
  **Bunny**: slim body, bean-filled head (3x density), long ears and
  smoother fabric (friction x0.85). Its centre of mass is about 4 cm higher
  than the bear's.
- Both sit on three supports (body bottom or feet, plus a tail). With only
  the feet touching, both fell on their backs at rest.
- The first bunny design had ears reaching 0.53 m, the height of the finger
  tips at the top of the lift. The moving claw knocked it over before every
  descent. The ears now end 3 cm lower.
- New stage `plush` (flat deck, chute front-left, 2 bears, 2 bunnies). Its
  finger torque is 0.10 N·m instead of 0.15.
- Measured with `scripts/plush_difficulty.py` (25 aim points within ±2 cm
  of the plush's centre of mass, plush alone, upright):

  | Finger torque | Bear | Bunny |
  |---|---|---|
  | 0.15 N·m | 68 % (yaw 0) | 4 % (yaw 0) |
  | 0.10 N·m | 46 % (yaws 0/45/90/180) | 25 % (yaws 0/45/90/180) |
  | 0.07 N·m | 4 % | 4 % |

  For comparison, the ball of `flat_grasp` is delivered by 72 % (18 of 25).
  A human aims less precisely than this, so real rates are lower. Crowded
  plush, plush lying on their side and plush in piles are not measured.
- Not modelled yet: soft or jointed plush (squashing, floppy limbs). Rigid
  parts are the spec's first approximation.
- Superseded by D20 (2026-12-02): plush masses, the bunny's fabric, the
  stage's deck height, cone and friction, and the starting layout changed.
  The table above is the D18 measurement.

## D19 — Dropping plush into the machine (stocking)

- The owner asked for a setting to drop plush freely into the machine
  (2026-11-29). Message: `{"type": "add_prize", "kind": "bear"|"bunny",
  "pos": [x, y]}`; without `pos` the server picks a random spot (seeded, so a
  replay is identical).
- Allowed while the machine is idle, in game and experiment mode. Stocking
  is not a play: it never touches coins or counters.
- MuJoCo models have a fixed number of bodies, so the model is regenerated
  with one more free body. `PhysicsWorld.transfer_state` copies every joint
  position and velocity, every actuator target and the time by name, so
  everything already in the machine continues exactly (tested to the bit).
  The judge keeps its acquired and dropped sets.
- Placement: the plush starts above the play field, tilted up to 15°, and is
  lowered until it would touch something (`lower_until_contact`). It then
  falls the last 2 cm. Only this setup step writes a prize's position, before
  the body takes part in the simulation; it never moves an existing prize.
- Refused: outside the glass, over the chute opening on flat stages, and
  more than 12 prizes in the machine (each plush adds about 160 contact
  pairs; 12 plush run at about 5x real time on the 2 vCPU host). On the
  bridge a plush may land beside the bars and fall into the pit. It is then
  judged acquired but credited to no play: after a drop-in, `last_play` is
  cleared, so no earlier play can collect it.
- Reset, a mode change and the safe stop after a physics error return the
  stage to its starting contents (dropped-in plush are removed).
- Visuals: every stage's GLB carries one hidden template per plush kind
  (`TPL_bear`, `TPL_bunny`, listed in `manifest.prize_templates`). The
  client clones it for a plush that is not in the exported scene. The state
  lists every plush and its kind in `prize_kinds`. P08 checks the templates'
  collision shapes against MuJoCo.

## D20 — Heavier plush, a panda, and plush heaps

The owner asked (2026-12-02) for three changes to the plush stage: a plush
that is fully grasped should still drop easily under its own weight (the stage
was "a bit too easy"); plush should pile up in a heap while the physics stays
real; and a panda plush.

**Weight.** Only physical parameters changed; there is no new mechanism. The
fingers keep the stage's finite torque (0.10 N·m), and a heavier plush pries
them open on the way up or during the carry.

- Masses: bear 0.14 → 0.16 kg, bunny 0.12 → 0.22 kg (bean-filled head) with
  smoother fabric (`friction_scale` 0.85 → 0.50), new panda 0.25 kg.
- Mass sweeps (bear, 2 yaws x 25 aim points, before the heap changes below):
  0.12 kg 72 % won, 0.16 kg 42 %, 0.20 kg 20 %, 0.24 kg 0 %. The share of
  plays where the plush rose more than 4 cm and was then lost grew with mass.
- Final result, `scripts/plush_difficulty.py --yaw 0 --yaw 45 --yaw 90 --yaw 180`
  (100 well-aimed plays per kind, plush alone, all settings below):

  | Kind | Won | Lifted > 4 cm, then lost |
  |---|---|---|
  | Bear | 18 % (D18: 46 %) | about 50 of 67 lifts |
  | Bunny | 16 % (D18: 25 %) | about 23 of 40 lifts |
  | Panda | 19 % | about 40 of 61 lifts |

  (The lifted-then-lost counts come from the same grid with a scratch
  script that tracks the plush's height; reproduce with
  `tests/test_plush.py::test_weight_pulls_a_grasped_plush_out_of_the_claw`
  for one case: a 0.10 kg bear is delivered, the 0.16 kg bear is lifted the
  full 0.3 m and slips out during the carry.)

**Heaps.** Rigid clusters of spheres behaved like balls: dropped onto each
other they rolled off, and a heap built inside a temporary bin spread into one
layer as soon as the bin was removed. Changes, each tested:

- *Rolling resistance of the fabric* (`PlushKind.rolling = 0.02 m`, condim 6)
  on plush-plush, plush-deck, plush-wall and plush-bar contacts. A soft plush
  flattens into a contact patch a few centimetres wide, and its normal force
  can shift across it. Contacts with the claw keep condim 4 (D03), so the
  grasp model is unchanged. On a tilted deck a lying panda rolled away at 10°
  with no rolling resistance; it stayed put with 0.02 m.
- *Fur-on-fur friction* `friction.prize_prize` 0.6 → 1.0 (plush stage).
- *Elliptic friction cone* for the plush stage. Test: a bear dropped into the
  groove between two lying pandas. Pyramidal cone (any friction and rolling
  tried): the pandas were pushed apart (11 → 20 cm) and the bear reached the
  deck. Elliptic cone, friction 1.0, rolling 0.02: the bear stayed 6.9 cm up.
  All three changes are needed together.
- *Creep:* with the elliptic cone a plush loaded sideways in the heap slipped
  slowly (soft contacts; compare D04): 0.5 mm/s at `impratio` 10, 0.1 mm/s at
  100, 0.03 mm/s at 300, 0.01 mm/s at 1000. `noslip_iterations` 4 also stopped
  it but halved the speed. 1000 ran 20 plush at only 1.2x real time on the
  2 vCPU host, 300 at 2.0x, so the plush stage uses `impratio: 300`. The
  starting heap moves at most 1.1 mm in 60 s.
- *Deck height* 0.30 → 0.20 m (plush stage only). The finger tips hang at
  0.522 m with the claw at the top and must pass over the heap; 22 cm of
  headroom was less than a sitting panda plus a plush on top. The claw still
  reaches the deck (tips at 0.17 m at full travel). The drop zone boundary
  moved down with it (0.25 → 0.15 m).
- *The starting heap* is generated, not hand-placed: `scripts/make_pile.py`
  drops 12 plush (4 of each kind) in random orientations at one spot near
  the back-right corner, one at a time. Each one settles before the next. The
  walls hold the heap up and it slopes towards the player, as heaps are
  stocked in real machines. A free-standing heap (no walls) was tried and
  collapsed. Seeds are tried until the heap is on the deck, clear of the chute,
  below 0.50 m, has at least 3 plush resting only on other plush, and creeps
  less than 0.3 mm in 10 s (seed 14). The settled poses are written into
  `scenarios/plush.yaml`. A 13th plush (a bear) stands on its own.
- *Dropping plush in:* a dropped-in plush starts with its lowest point at
  0.48 m, and higher (0.58, 0.68 m) when that is already occupied by a tall
  heap. It is lowered until it would touch something, as before (D19). The
  client's *Pick a spot* now picks the first opaque surface under the cursor
  (a plush on the heap, or the deck) and stays on, so repeated clicks pile
  plush up. Tested: a bear dropped onto the heap at (0.22, 0.12) comes to rest
  15 cm above the deck, touching only other plush.
- `MAX_PRIZES` 12 → 20: 20 plush in a heap run at about 2x real time on the
  2 vCPU host (D14 reports any lag).

**Panda.** A third kind in `crane_sim/plush.py`: a bigger body (r 5 cm) and
head than the bear, black ears, arms and legs, white body. Visuals in
`blender/build_scene.py` (eye patches, muzzle, nose). Every stage's GLB
carries a `TPL_panda` template for plush dropped in at run time (D19).

**Not done / limits.** Plush are still rigid; rolling resistance and high
friction stand in for squashing. Heaps can only lean on the cabinet walls;
a free-standing mound in the middle of the deck does not hold. On the fresh
heap, one play aimed at each plush's centre of mass won 1 of the 8 plush in
reach (panda_004); 5 of the 13 lie deeper in the corner than the gantry
reaches (x > 0.29 or y > 0.22) and can only be pushed or dragged by the
fingers. The rates in the table are for one plush alone and precise aim.

