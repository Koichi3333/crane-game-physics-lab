"""P01: the box rests on the bars for 10 s: no NaN, no blow-up, no drift, no fall-through."""

import numpy as np

from crane_sim.physics import PhysicsWorld

from helpers import quat_angle


def _rest(scenario, seconds):
    world = PhysicsWorld(scenario)
    world.step(int(1.0 / scenario.physics.timestep))  # initial contact settling (see PROGRESS: P01)
    p0 = world.prize_pose("prize_001")
    max_speed = 0.0
    for _ in range(int(seconds / 0.02)):
        world.step(10)
        max_speed = max(max_speed, world.prize_velocity("prize_001")[0])
    return world, p0, world.prize_pose("prize_001"), max_speed


def test_p01_box_rests_on_bars_for_10s(bridge):
    world, p0, p1, max_speed = _rest(bridge, 10.0)
    assert np.all(np.isfinite(world.data.qpos)) and np.all(np.isfinite(world.data.qvel))
    drift = np.linalg.norm(np.subtract(p1.pos, p0.pos))
    assert drift < 2e-4, f"box drifted {drift * 1000:.3f} mm"
    assert quat_angle(p0.quat_wxyz, p1.quat_wxyz) < np.radians(0.1)
    assert max_speed < 1e-3
    # still on top of the bars, i.e. not sunk through them
    bar_top = bridge.bars.height + bridge.bars.diameter / 2
    assert p1.pos[2] - bridge.prizes[0].size[2] / 2 > bar_top - 0.002


def test_p01_flat_prize_rests_on_deck(flat):
    world, p0, p1, max_speed = _rest(flat, 10.0)
    assert np.linalg.norm(np.subtract(p1.pos, p0.pos)) < 2e-4
    assert max_speed < 1e-3
