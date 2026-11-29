"""P02: each finger's contacts are logged separately; the box moves only through contact."""

import numpy as np

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.controller import Phase
from crane_sim.game import Game

from helpers import quat_angle


def test_p02_finger_contacts_recorded_individually_and_box_moves(bridge):
    game = Game(bridge)
    player = ScriptedPlayer(game)
    player.insert_coin()
    player.aim(-0.05, 0.12)
    player.input((0, 0), "drop")
    p0 = game.physics.prize_pose("prize_001")
    per_finger: dict[int, list[float]] = {1: [], 2: [], 3: []}
    while not game.controller.idle:
        game.step(1)
        for c in game.physics.finger_contacts():
            if c.other == "prize_001":
                per_finger[c.finger].append(c.normal_force)
    p1 = game.physics.prize_pose("prize_001")
    touched = [f for f, forces in per_finger.items() if forces]
    assert touched, "no finger touched the box"
    assert all(max(per_finger[f]) > 0.1 for f in touched)
    moved = np.linalg.norm(np.subtract(p1.pos, p0.pos))
    assert moved > 0.01 or quat_angle(p0.quat_wxyz, p1.quat_wxyz) > np.radians(5)


def test_p02_box_does_not_follow_claw_without_contact(bridge):
    game = Game(bridge)
    player = ScriptedPlayer(game)
    game.advance(0.5)  # let the initial contact settle
    player.insert_coin()
    p0 = game.physics.prize_pose("prize_001")
    # sweep the raised claw back and forth right above the box
    for x, y in [(0.0, 0.0), (0.2, 0.15), (-0.2, -0.15), (0.0, 0.0)]:
        player.aim(x, y)
        assert not game.physics.claw_touching()
    p1 = game.physics.prize_pose("prize_001")
    assert game.phase is Phase.AIM
    assert np.linalg.norm(np.subtract(p1.pos, p0.pos)) < 2e-4
    assert quat_angle(p0.quat_wxyz, p1.quat_wxyz) < np.radians(0.1)


def test_p02_fingers_are_not_forced_to_the_same_angle(flat):
    """An off-centre grasp leaves the three fingers at different angles."""
    game = Game(flat)
    player = ScriptedPlayer(game)
    player.insert_coin()
    x, y, _ = flat.prizes[0].pos
    player.aim(x + 0.015, y)
    player.input((0, 0), "drop")
    game.run_until(lambda g: g.phase is Phase.LIFT, 20)
    q = game.physics.claw_state()["fingers"]
    assert max(q) - min(q) > 0.02, q
