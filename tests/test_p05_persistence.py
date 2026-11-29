"""P05: unobtained prizes keep their pose between plays; reset restores the initial layout."""

import numpy as np

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.game import Game

from helpers import quat_angle


def test_p05_pose_is_kept_between_plays_and_reset_restores(bridge):
    game = Game(bridge)
    player = ScriptedPlayer(game)
    initial = game.physics.prize_pose("prize_001")
    result = player.play(-0.05, 0.12)
    assert result["acquired"] == []
    after_play = game.physics.prize_pose("prize_001")
    assert np.linalg.norm(np.subtract(after_play.pos, initial.pos)) > 0.01  # the play moved it

    game.advance(3.0)  # idle in WAIT_COIN
    player.insert_coin()  # next play starts from the same layout
    at_next_start = game.physics.prize_pose("prize_001")
    assert np.linalg.norm(np.subtract(at_next_start.pos, after_play.pos)) < 2e-4
    assert quat_angle(at_next_start.quat_wxyz, after_play.quat_wxyz) < np.radians(0.1)

    # finish that play, then reset: back to the scenario layout, coins kept
    game.run_until(lambda g: g.controller.idle, 60)  # AIM timeout -> auto drop -> done
    coins = game.credits.coins_used
    game.handle({"type": "reset"})
    reset_pose = game.physics.prize_pose("prize_001")
    np.testing.assert_allclose(reset_pose.pos, initial.pos, atol=1e-12)
    np.testing.assert_allclose(reset_pose.quat_wxyz, initial.quat_wxyz, atol=1e-12)
    assert game.credits.coins_used == coins
