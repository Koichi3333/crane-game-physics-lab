"""C01-C06: one virtual coin = one play; duplicates, reconnects and experiment mode."""

import numpy as np

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.controller import Phase
from crane_sim.game import Game

from helpers import events, wait_idle


def coin(game, rid):
    return game.handle({"type": "coin_insert", "request_id": rid})


def test_c01_no_control_before_coin(bridge):
    game = Game(bridge)
    claw0 = game.physics.claw_state()
    prize0 = game.physics.prize_pose("prize_001")
    for seq, msg in enumerate([{"move": [1, 0], "action": "aim"}, {"move": [0, 0], "action": "drop"}], start=1):
        r = game.handle({"type": "input", "seq": seq, **msg})
        assert events(r, "input_rejected")[0]["reason"] == "insert_coin_first"
    assert game.handle({"type": "trial_start"})[0]["reason"] == "insert_coin_to_play"
    game.advance(3.0)
    st = game.state()
    assert st["phase"] == "WAIT_COIN" and st["controls_enabled"] is False and st["coin_accepted_now"] is True
    claw1 = game.physics.claw_state()
    assert abs(claw1["x"] - claw0["x"]) < 1e-6 and abs(claw1["y"] - claw0["y"]) < 1e-6
    assert np.allclose(game.physics.prize_pose("prize_001").pos, prize0.pos, atol=1e-4)  # contact settling only
    assert st["coins_used"] == 0


def test_c02_one_coin_starts_aim_and_counts_once(bridge):
    game = Game(bridge)
    r = coin(game, "c-001")
    acc = events(r, "coin_accepted")[0]
    assert acc["coins_used"] == 1 and acc["play_id"] == 1
    st = r[-1]
    assert st["type"] == "state" and st["phase"] == "AIM" and st["controls_enabled"] is True
    assert game.credits.coins_used == 1


def test_c03_duplicates_and_mid_play_coins_are_not_charged(bridge):
    game = Game(bridge)
    coin(game, "c-001")
    # resend of the same request id
    r = coin(game, "c-001")
    assert events(r, "coin_duplicate")[0]["original"] == {"accepted": True, "play_id": 1}
    # rapid burst of new coins during the play
    for i in range(10):
        r = coin(game, f"burst-{i}")
        assert events(r, "coin_rejected")[0]["reason"] == "play_in_progress"
    game.advance(0.2)
    assert game.credits.coins_used == 1 and game.credits.play_id == 1
    # a rejected request id stays rejected when resent later (no reservation)
    game.handle({"type": "input", "seq": 1, "action": "drop"})
    wait_idle(game)
    r = coin(game, "burst-0")
    assert events(r, "coin_duplicate")[0]["original"]["accepted"] is False
    assert game.credits.coins_used == 1
    r = coin(game, "c-002")
    assert events(r, "coin_accepted")[0]["coins_used"] == 2


def test_c03_invalid_request_id(bridge):
    game = Game(bridge)
    for rid in (None, "", 7, "x" * 65):
        r = game.handle({"type": "coin_insert", "request_id": rid})
        assert events(r, "coin_rejected")[0]["reason"] == "invalid_request_id"
    assert game.credits.coins_used == 0


def test_c04_back_to_wait_coin_after_failure_keeping_layout(bridge):
    game = Game(bridge)
    player = ScriptedPlayer(game)
    result = player.play(-0.05, 0.12)
    assert not result["success"]
    assert game.phase is Phase.WAIT_COIN
    pose = game.physics.prize_pose("prize_001")
    game.advance(2.0)
    np.testing.assert_allclose(game.physics.prize_pose("prize_001").pos, pose.pos, atol=2e-4)
    assert game.credits.coins_used == 1  # no refund on failure


def test_c04_after_success_stage_is_empty_until_restocked(flat):
    game = Game(flat)
    player = ScriptedPlayer(game)
    x, y, _ = flat.prizes[0].pos
    result = player.play(x, y)
    assert result["success"]
    assert any(e.get("event") == "stage_cleared" for e in player.events)
    assert game.phase is Phase.WAIT_COIN
    r = coin(game, "after-win")
    assert events(r, "coin_rejected")[0]["reason"] == "no_prizes_remaining"
    assert game.state()["coin_accepted_now"] is False
    game.handle({"type": "reset"})  # restock
    assert game.credits.coins_used == 1 and game.credits.obtained == 1  # counters survive a stage reset
    r = coin(game, "after-restock")
    assert events(r, "coin_accepted")


def test_c05_reconnect_restores_state_without_charging(bridge):
    game = Game(bridge)
    coin(game, "c-001")
    game.handle({"type": "input", "seq": 1, "move": [1, 0]})
    game.step(5)
    game.disconnect()
    game.advance(2.0)
    replies = game.reconnect()
    st = replies[-1]
    assert st["phase"] == "AIM" and st["coins_used"] == 1 and st["play_id"] == 1
    assert st["last_seq"] == 1 and st["connected"] is True
    assert {b["id"] for b in st["bodies"]} >= {"prize_001", "claw_head", "finger_1", "finger_2", "finger_3"}
    # the client resends its coin request after reconnecting: still one coin
    r = coin(game, "c-001")
    assert events(r, "coin_duplicate")
    assert game.credits.coins_used == 1


def test_c05_disconnect_during_auto_phase_completes_safely(bridge):
    game = Game(bridge)
    coin(game, "c-001")
    game.handle({"type": "input", "seq": 1, "action": "drop"})
    game.advance(1.0)
    game.disconnect()
    wait_idle(game)
    assert game.phase is Phase.WAIT_COIN
    st = game.reconnect()[-1]
    assert st["coins_used"] == 1 and st["phase"] == "WAIT_COIN"


def test_c06_experiment_mode_is_free_and_separate(flat):
    game = Game(flat)
    r = game.handle({"type": "set_mode", "mode": "experiment"})
    assert events(r, "mode_changed")
    assert game.phase is Phase.READY
    r = coin(game, "c-001")
    assert events(r, "coin_rejected")[0]["reason"] == "experiment_mode_is_free"
    player = ScriptedPlayer(game)
    x, y, _ = flat.prizes[0].pos
    result = player.play(x, y, start="trial")
    assert result["mode"] == "experiment" and result["success"]
    assert game.experiment.trials == 1 and game.experiment.obtained == 1
    assert game.credits.coins_used == 0 and game.credits.obtained == 0 and game.credits.play_id == 0
    # parameters may be changed in experiment mode (applied by rebuilding at reset)
    r = game.handle({"type": "reset", "params": {"claw": {"max_torque": 0.05}, "prizes": {0: {"mass": 0.15}}}})
    assert events(r, "stage_reset")
    assert game.scenario.claw.max_torque == 0.05
    # back to the game: original parameters and an untouched game layout
    game.handle({"type": "set_mode", "mode": "game"})
    assert game.scenario.claw.max_torque == flat.claw.max_torque
    assert game.phase is Phase.WAIT_COIN and game.judge.remaining == ["prize_001"]


def test_c06_mode_change_and_params_only_when_allowed(bridge):
    game = Game(bridge)
    coin(game, "c-001")
    r = game.handle({"type": "set_mode", "mode": "experiment"})
    assert events(r, "input_rejected")[0]["reason"] == "only_when_idle"
    wait_idle(game)  # AIM times out and the play completes
    r = game.handle({"type": "reset", "params": {"claw": {"max_torque": 1.0}}})
    assert events(r, "input_rejected")[0]["reason"] == "params_locked_in_game_mode"
    game.handle({"type": "set_mode", "mode": "experiment"})
    r = game.handle({"type": "reset", "params": {"claw": {"max_torque": -1}}})
    assert events(r, "input_rejected")[0]["reason"] == "invalid_params"


def test_stage_change_keeps_session_counters(bridge, flat):
    game = Game(bridge)
    ScriptedPlayer(game).play(-0.05, 0.12)
    coin(game, "c-2")
    r = game.change_stage(flat)
    assert events(r, "input_rejected")[0]["reason"] == "only_when_idle"
    wait_idle(game)
    r = game.change_stage(flat)
    assert events(r, "stage_changed")[0]["stage"] == "flat_grasp"
    assert game.credits.coins_used == 2 and game.state()["scene"]["name"] == "flat_grasp"
    assert game.phase is Phase.WAIT_COIN
