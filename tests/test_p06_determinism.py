"""P06: same scenario + same tick-stamped inputs => same result on the same machine."""

import numpy as np

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.game import Game


def _session(scenario):
    game = Game(scenario)
    player = ScriptedPlayer(game)
    player.play(-0.05, 0.12)
    player.play(0.02, 0.0)
    return game


def test_p06_identical_runs_match(bridge):
    a, b = _session(bridge), _session(bridge)
    np.testing.assert_allclose(a.physics.state_vector(), b.physics.state_vector(), rtol=0, atol=1e-9)
    assert a.tick == b.tick


def test_p06_replay_from_input_log(bridge):
    original = _session(bridge)
    replayed = Game.replay(bridge, original.input_log, until_tick=original.tick)
    np.testing.assert_allclose(original.physics.state_vector(), replayed.physics.state_vector(),
                               rtol=0, atol=1e-9)
    assert replayed.credits == original.credits
