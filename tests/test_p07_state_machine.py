"""P07: state transitions incl. WAIT_COIN, input rejection, disconnect stop, timeout recovery."""

import math

import numpy as np
import pytest

from crane_sim.controller import Phase
from crane_sim.game import Game

from helpers import events, phases, wait_idle, wait_phase

FULL_CYCLE = ["AIM", "DESCEND", "CLOSE", "LIFT", "RETURN", "RELEASE", "SETTLE", "RESULT", "WAIT_COIN"]


def _coin(game, rid="c-001"):
    return game.handle({"type": "coin_insert", "request_id": rid})


def test_p07_full_cycle_from_wait_coin_back_to_wait_coin(bridge):
    game = Game(bridge)
    assert game.phase is Phase.WAIT_COIN
    replies = _coin(game)
    replies += game.handle({"type": "input", "seq": 1, "move": [0, 0], "action": "drop"})
    replies += wait_idle(game)
    assert phases(replies) == FULL_CYCLE
    assert len(events(replies, "play_result")) == 1


def test_p07_inputs_rejected_outside_aim(bridge):
    game = Game(bridge)
    _coin(game)
    game.handle({"type": "input", "seq": 1, "action": "drop"})
    wait_phase(game, Phase.CLOSE)
    r = game.handle({"type": "input", "seq": 2, "move": [1, 0], "action": "aim"})
    assert events(r, "input_rejected")[0]["reason"] == "not_aiming"
    r = game.handle({"type": "input", "seq": 3, "action": "drop"})
    assert events(r, "input_rejected")[0]["reason"] == "not_aiming"
    r = game.handle({"type": "reset"})
    assert events(r, "input_rejected")[0]["reason"] == "only_when_idle"


def test_p07_move_input_expires_without_refresh(bridge):
    game = Game(bridge)
    _coin(game)
    game.handle({"type": "input", "seq": 1, "move": [1, 0], "action": "aim"})
    game.advance(2.0)
    x1 = game.physics.claw_state()["x"]
    game.advance(2.0)
    x2 = game.physics.claw_state()["x"]
    hold, c = bridge.timing.move_hold, bridge.claw
    assert x1 - c.home[0] < c.speed_xy * hold + 0.01  # moved only for about move_hold
    assert abs(x2 - x1) < 1e-3


def test_p07_disconnect_in_aim_stops_motion_and_reconnect_continues(bridge):
    game = Game(bridge)
    _coin(game)
    seq = 0
    for _ in range(50):  # hold "right" for 1 s
        seq += 1
        game.handle({"type": "input", "seq": seq, "move": [1, 0], "action": "aim"})
        game.step(1)
    game.disconnect()
    game.advance(1.0)  # decelerate and stop
    x_stopped = game.physics.claw_state()["x"]
    game.advance(40.0)  # longer than aim_timeout, shorter than disconnect_grace
    assert game.phase is Phase.AIM, "AIM timer is paused while disconnected"
    assert abs(game.physics.claw_state()["x"] - x_stopped) < 1e-4
    replies = game.reconnect()
    assert replies[-1]["phase"] == "AIM" and replies[-1]["coins_used"] == 1
    seq += 1
    r = game.handle({"type": "input", "seq": seq, "move": [0, 1], "action": "aim"})
    assert not events(r, "input_rejected")


def test_p07_disconnect_grace_auto_drops_and_completes(bridge):
    game = Game(bridge)
    _coin(game)
    game.disconnect()
    replies = game.advance(bridge.timing.disconnect_grace + 0.1)
    assert any(e.get("phase") == "DESCEND" and e.get("reason") == "disconnect_timeout" for e in replies)
    wait_idle(game)
    assert game.phase is Phase.WAIT_COIN


def test_p07_aim_timeout_auto_drops(bridge):
    game = Game(bridge)
    _coin(game)
    replies = game.advance(bridge.timing.aim_timeout + 0.1)
    assert events(replies, "timeout")[0]["phase"] == "AIM"
    assert game.phase is not Phase.AIM
    wait_idle(game)
    assert game.phase is Phase.WAIT_COIN


def test_p07_descend_timeout_is_a_safe_path(bridge):
    s = bridge.with_overrides({"timing": {"descend_timeout": 0.6}})
    game = Game(s)
    _coin(game)
    game.handle({"type": "input", "seq": 1, "action": "drop"})
    replies = wait_idle(game)
    stop = events(replies, "descend_stopped")[0]
    assert stop["reason"] == "timeout"
    assert phases(replies)[-1] == "WAIT_COIN"


def test_p07_transitions_follow_simulation_time_not_call_pattern(bridge):
    a, b = Game(bridge), Game(bridge)
    for g in (a, b):
        _coin(g)
        g.handle({"type": "input", "seq": 1, "action": "drop"})
    a.step(600)
    for _ in range(600):
        b.step(1)
        b.state()  # extra reads must not change anything
    assert a.phase is b.phase
    np.testing.assert_array_equal(a.physics.state_vector(), b.physics.state_vector())


def test_p07_physics_error_recovers_to_idle_and_refunds(bridge):
    game = Game(bridge)
    _coin(game)
    game.advance(0.5)
    game.physics.data.qvel[:] = math.nan  # simulate a blow-up
    replies = game.step(1)
    err = events(replies, "error")
    assert err and err[0]["reason"] == "physics_divergence" and err[0]["play_id"] == 1
    assert game.phase is Phase.WAIT_COIN
    np.testing.assert_allclose(game.physics.prize_pose("prize_001").pos, bridge.prizes[0].pos)
    refund = events(replies, "coin_refunded")
    assert refund and refund[0]["play_id"] == 1
    st = game.state()
    assert st["coins_used"] == 0 and st["coins_refunded"] == 1 and st["play_id"] == 1
    # the next coin is a normal new play with a fresh play id
    r = _coin(game, "c-002")
    assert events(r, "coin_accepted")[0]["play_id"] == 2 and game.credits.coins_used == 1


def test_p07_physics_error_while_idle_refunds_nothing(bridge):
    game = Game(bridge)
    game.physics.data.qvel[:] = math.nan
    replies = game.step(1)
    assert events(replies, "error") and not events(replies, "coin_refunded")
    assert game.credits.coins_used == 0 and game.credits.coins_refunded == 0


def test_p07_experiment_trial_error_has_nothing_to_refund(flat):
    game = Game(flat, mode="experiment")
    game.handle({"type": "trial_start"})
    game.physics.data.qvel[:] = math.nan
    replies = game.step(1)
    assert events(replies, "error") and not events(replies, "coin_refunded")
    assert game.phase is Phase.READY and game.credits.coins_refunded == 0


@pytest.mark.parametrize("msg,reason", [
    ({"type": "input", "seq": "1", "move": [1, 0]}, "invalid_seq"),
    ({"type": "input", "seq": True, "move": [1, 0]}, "invalid_seq"),
    ({"type": "input", "seq": 5, "move": [2, 0]}, "invalid_move"),
    ({"type": "input", "seq": 5, "move": [float("nan"), 0]}, "invalid_move"),
    ({"type": "input", "seq": 5, "move": [1]}, "invalid_move"),
    ({"type": "input", "seq": 5, "action": "grab"}, "invalid_action"),
    ({"type": "teleport_prize"}, "unknown_type"),
    ({"no_type": 1}, "malformed"),
    ("not a dict", "malformed"),
])
def test_p07_invalid_messages_are_rejected_without_state_change(bridge, msg, reason):
    game = Game(bridge)
    _coin(game)
    before = game.state()
    r = game.handle(msg)
    assert events(r, "input_rejected")[0]["reason"] == reason
    after = game.state()
    for key in ("phase", "coins_used", "play_id", "claw", "bodies"):
        assert after[key] == before[key]


def test_p07_stale_seq_is_rejected(bridge):
    game = Game(bridge)
    _coin(game)
    game.handle({"type": "input", "seq": 10, "move": [1, 0]})
    r = game.handle({"type": "input", "seq": 9, "move": [-1, 0]})
    assert events(r, "input_rejected")[0]["reason"] == "stale_seq"
    r = game.handle({"type": "input", "seq": 10, "move": [-1, 0]})
    assert events(r, "input_rejected")[0]["reason"] == "stale_seq"
