"""P04: a prize counts only after it has passed the boundary, once, and only inside the exit."""

import numpy as np

from crane_sim.detection import points_inside_zone
from crane_sim.game import Game
from crane_sim.scenario import DropZone

from helpers import events, wait_idle


def _coin(game):
    return game.handle({"type": "coin_insert", "request_id": "c-001"})


def test_p04_whole_prize_must_pass_the_boundary():
    zone = DropZone(x=(-1, 1), y=(-1, 1), z_boundary=0.3)
    box = np.array([[0, 0, 0.25], [0, 0, 0.31]])  # centre 0.28 is below, top corner is not
    assert not points_inside_zone(box, zone)
    assert points_inside_zone(box - [0, 0, 0.02], zone)
    outside = np.array([[1.2, 0, 0.1], [0.9, 0, 0.1]])
    assert not points_inside_zone(outside, zone)


def test_p04_box_resting_on_bars_is_never_acquired(bridge):
    game = Game(bridge)
    _coin(game)
    game.advance(15.0)
    assert game.judge.passed == set()
    assert game.credits.obtained == 0


def test_p04_dropped_box_is_counted_exactly_once(bridge):
    # a box released above the pit (outside the bars) falls in during the play
    s = bridge.with_overrides({"prizes": {0: {"pos": [0.0, 0.2, 0.55]}}})
    game = Game(s)
    replies = _coin(game)
    replies += game.advance(3.0)
    replies += game.handle({"type": "input", "seq": 1, "move": [0, 0], "action": "drop"})
    replies += wait_idle(game)
    replies += game.advance(5.0)  # keep simulating: no second count
    assert len(events(replies, "prize_dropped")) == 1
    acquired = events(replies, "prize_acquired")
    assert len(acquired) == 1 and acquired[0]["play_id"] == 1
    assert game.credits.obtained == 1
    result = events(replies, "play_result")[0]
    assert result["acquired"] == ["prize_001"]
    # acquisition comes after the drop and after the prize settled
    drop_t = events(replies, "prize_dropped")[0]["time"]
    assert acquired[0]["time"] >= drop_t + s.drop_zone.settle_time - 1e-6


def test_p04_box_falling_through_the_gap_upright(bridge):
    """Turned on its side (0.12 m across a 0.13 m gap) the box passes between the bars."""
    s = bridge.with_overrides({"prizes": {0: {"pos": [0.0, 0.0, 0.48], "euler_deg": [90, 0, 0]}}})
    game = Game(s)
    _coin(game)
    game.advance(4.0)
    assert "prize_001" in game.judge.acquired
    assert game.credits.obtained == 1


def test_p04_prize_outside_exit_is_not_counted(bridge):
    s = bridge.with_overrides({
        "prizes": {0: {"pos": [0.0, 0.2, 0.55]}},
        "drop_zone": {"x": [-0.40, 0.40], "y": [-0.325, 0.0]},  # exit only in the front half
    })
    game = Game(s)
    _coin(game)
    game.advance(6.0)
    assert game.judge.passed == set()
    assert game.credits.obtained == 0
