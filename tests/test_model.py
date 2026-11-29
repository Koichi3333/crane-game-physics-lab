"""Model structure: 3 independent fingers, finite torque, no welds (spec §2)."""

import math
from pathlib import Path

import mujoco
import numpy as np
import pytest

from crane_sim.model_builder import build_mjcf
from crane_sim.physics import PhysicsWorld
from crane_sim.scenario import Scenario, ScenarioError

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["bridge", "flat_grasp"])
def test_loads_and_steps_headless(name):
    world = PhysicsWorld(Scenario.load(ROOT / f"scenarios/{name}.yaml"))
    world.step(500)
    assert world.time == pytest.approx(1.0)
    assert np.all(np.isfinite(world.data.qpos))


def test_physics_options(bridge):
    m = PhysicsWorld(bridge).model
    assert m.opt.timestep == pytest.approx(0.002)
    assert m.opt.gravity[2] == pytest.approx(-9.81)


def test_three_independent_fingers_at_120_degrees(bridge):
    world = PhysicsWorld(bridge)
    m, d = world.model, world.data
    hinges = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"finger_{i}_hinge") for i in (1, 2, 3)]
    assert all(h >= 0 for h in hinges)
    assert all(m.jnt_type[h] == mujoco.mjtJoint.mjJNT_HINGE for h in hinges)
    # one actuator per finger, each on its own joint, each torque-limited
    acts = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, f"finger_{i}_act") for i in (1, 2, 3)]
    assert sorted(m.actuator_trnid[a][0] for a in acts) == sorted(hinges)
    for a in acts:
        assert m.actuator_forcelimited[a]
        np.testing.assert_allclose(m.actuator_forcerange[a], [-0.15, 0.15])
        assert m.actuator_gear[a][0] == 1.0
    # no equality constraints can couple fingers or weld prizes
    assert m.neq == 0
    # hinge axes are tangential and the fingers are 120 degrees apart
    head = d.xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "claw_head")]
    azimuths = []
    for i, h in enumerate(hinges, start=1):
        anchor = d.xanchor[h]
        radial = anchor[:2] - head[:2]
        axis = d.xaxis[h]
        assert abs(axis[2]) < 1e-9
        assert abs(np.dot(axis[:2], radial / np.linalg.norm(radial))) < 1e-7
        azimuths.append(math.degrees(math.atan2(radial[1], radial[0])) % 360)
    np.testing.assert_allclose(sorted(azimuths), [0, 120, 240], atol=1e-6)


def test_prizes_are_free_bodies_with_declared_mass(bridge):
    world = PhysicsWorld(bridge)
    m = world.model
    for p in bridge.prizes:
        b = world.prize_body[p.id]
        assert m.body_parentid[b] == 0  # child of the world, never of the claw
        assert m.jnt_type[m.body_jntadr[b]] == mujoco.mjtJoint.mjJNT_FREE
        assert m.body_mass[b] == pytest.approx(p.mass)


def test_visual_geoms_do_not_collide_or_add_mass(bridge):
    m = PhysicsWorld(bridge).model
    for g in range(m.ngeom):
        name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or ""
        if name.startswith("VIS_"):
            assert m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0
    total = sum(m.body_mass)
    c = bridge.claw
    expected = c.carriage_x_mass + c.carriage_y_mass + c.hub_mass + 3 * c.finger_mass + sum(p.mass for p in bridge.prizes)
    assert total == pytest.approx(expected)


def test_friction_is_set_per_contact_pair(bridge):
    s = bridge.with_overrides({"friction": {"prize_bar": 0.9, "prize_claw": 0.2}})
    m = PhysicsWorld(s).model
    by_name = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_PAIR, i): m.pair_friction[i] for i in range(m.npair)}
    assert by_name["prize_001__bar_front"][0] == pytest.approx(0.9)
    assert by_name["prize_001__finger_1_tip"][0] == pytest.approx(0.2)


def test_committed_models_match_generator():
    for path in sorted((ROOT / "scenarios").glob("*.yaml")):
        s = Scenario.load(path)
        committed = (ROOT / "models" / f"{s.name}.xml").read_text(encoding="utf-8")
        assert committed == build_mjcf(s), f"run: uv run python -m crane_sim build-models ({s.name})"


def test_scenario_validation_rejects_bad_values(bridge):
    with pytest.raises(ScenarioError, match="inside the prize"):
        bridge.with_overrides({"prizes": {0: {"com_offset": [0.2, 0, 0]}}})
    with pytest.raises(ScenarioError, match="unknown keys"):
        Scenario.from_dict({"claw": {"fingers": 2}})
    with pytest.raises(ScenarioError, match="mass"):
        bridge.with_overrides({"prizes": {0: {"mass": 0.0}}})
    with pytest.raises(ScenarioError, match="expected a number"):
        bridge.with_overrides({"claw": {"max_torque": "strong"}})


def test_bridge_has_a_passable_orientation(bridge):
    check = bridge.bridge_passable()
    assert check["rests_on_bars"] is True
    assert check["passable_orientation_exists"] is True
