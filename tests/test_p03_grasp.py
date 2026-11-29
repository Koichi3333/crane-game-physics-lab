"""P03: three-finger grasp and lift on a flat deck; weak torque slips."""

import pytest

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.controller import Phase
from crane_sim.game import Game


def _grasp(scenario, torque):
    s = scenario.with_overrides({"claw": {"max_torque": torque}})
    game = Game(s)
    player = ScriptedPlayer(game)
    player.insert_coin()
    x, y, z0 = s.prizes[0].pos
    player.aim(x, y)
    player.input((0, 0), "drop")
    max_z, max_torque, three_contacts = z0, 0.0, False
    while not game.controller.idle:
        game.step(1)
        st = game.physics.claw_state()
        max_torque = max(max_torque, *(abs(t) for t in st["finger_torque"]))
        max_z = max(max_z, game.physics.prize_pose("prize_001").pos[2])
        if game.phase is Phase.LIFT:
            fingers = {c.finger for c in game.physics.finger_contacts() if c.other == "prize_001"}
            three_contacts |= fingers == {1, 2, 3}
    return game, max_z - z0, max_torque, three_contacts


def test_p03_nominal_torque_grasps_lifts_and_delivers(flat):
    game, lift, max_torque, three = _grasp(flat, 0.15)
    assert three, "all three fingers should hold the prize during the lift"
    assert lift > 0.15
    assert max_torque <= 0.15 + 1e-9  # finite torque is respected
    assert game.credits.obtained == 1


@pytest.mark.parametrize("weak", [0.005, 0.01])
def test_p03_very_weak_torque_cannot_lift(flat, weak):
    game, lift, max_torque, _ = _grasp(flat, weak)
    assert lift < 0.02, f"prize rose {lift:.3f} m with {weak} N·m"
    assert max_torque <= weak + 1e-9
    assert game.credits.obtained == 0


def test_p03_weak_torque_slips_out_during_lift(flat):
    game, lift, max_torque, _ = _grasp(flat, 0.02)
    assert 0.0 < lift < 0.15, f"expected a partial lift then a slip, rose {lift:.3f} m"
    assert game.physics.prize_pose("prize_001").pos[2] < flat.prizes[0].pos[2] + 0.01  # back on the deck
    assert game.credits.obtained == 0
