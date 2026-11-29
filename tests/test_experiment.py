"""Phase 4: experiment parameters, the AIM countdown, contact forces and the centre of mass."""

import pytest

from crane_sim import params
from crane_sim.controller import Phase
from crane_sim.game import Game
from crane_sim.params import ParamError

from helpers import events, wait_phase


def experiment(scenario):
    game = Game(scenario)
    game.handle({"type": "set_mode", "mode": "experiment"})
    return game


def test_aim_countdown_runs_on_simulation_time(bridge):
    game = Game(bridge)
    assert game.state()["timer"]["aim_remaining"] is None
    game.handle({"type": "coin_insert", "request_id": "c-1"})
    wait_phase(game, Phase.AIM)
    t0 = game.state()["timer"]["aim_remaining"]
    assert t0 == pytest.approx(bridge.timing.aim_timeout, abs=0.05)
    game.advance(2.0)
    assert game.state()["timer"]["aim_remaining"] == pytest.approx(t0 - 2.0, abs=0.03)
    # the countdown pauses while disconnected; the grace period counts instead
    game.disconnect()
    game.advance(1.0)
    st = game.state()["timer"]
    assert st["aim_remaining"] == pytest.approx(t0 - 2.0, abs=0.03)
    assert st["disconnect_remaining"] == pytest.approx(bridge.timing.disconnect_grace - 1.0, abs=0.03)
    game.reconnect()
    game.handle({"type": "input", "seq": 1, "move": [0, 0], "action": "drop"})
    game.advance(0.1)
    assert game.state()["timer"]["aim_remaining"] is None


def test_tunables_cover_the_spec_list(bridge, flat):
    paths = {t["path"] for t in params.schema(bridge)}
    # spec §5: friction, mass, centre of mass, bar gap, torque, travel speed
    assert {"friction.prize_bar", "prizes.0.mass", "prizes.0.com_offset", "bars.gap",
            "claw.max_torque", "claw.speed_xy"} <= paths
    assert "bars.gap" not in {t["path"] for t in params.schema(flat)}
    for t in params.schema(bridge):
        d = t["default"] if t["size"] == 1 else t["default"][0]
        assert t["min"] <= d <= t["max"], t["path"]


def test_param_validation(bridge):
    assert params.to_overrides(bridge, {"prizes": {"0": {"mass": 0.2}}}) == {"prizes": {0: {"mass": 0.2}}}
    assert params.to_overrides(bridge, {"claw.max_torque": 0.05}) == {"claw": {"max_torque": 0.05}}
    for bad in ({"cabinet": {"width": 1.0}}, {"claw.max_torque": 5.0}, {"claw.max_torque": True},
                {"prizes.0.com_offset": [0, 0]}, {"prizes.0.mass": float("nan")}, {"timing.aim_timeout": 1}):
        with pytest.raises(ParamError):
            params.to_overrides(bridge, bad)


def test_reset_rejects_untunable_params(bridge):
    game = experiment(bridge)
    r = game.handle({"type": "reset", "params": {"drop_zone": {"x": [-1, 1]}}})
    assert events(r, "input_rejected")[0]["reason"] == "invalid_params"
    assert game.scenario is game.base_scenario


def test_params_apply_at_reset_and_show_in_state(bridge):
    game = experiment(bridge)
    r = game.handle({"type": "reset", "params": {"prizes.0.mass": 0.5, "prizes.0.com_offset": [0.02, 0, 0],
                                                 "friction.prize_bar": 0.2}})
    assert events(r, "stage_reset")
    st = game.state()
    assert st["params"]["prizes.0.mass"] == 0.5 and st["params"]["friction.prize_bar"] == 0.2
    m = game.physics.model
    assert m.body_mass[game.physics.prize_body["prize_001"]] == pytest.approx(0.5)
    # the centre of mass is reported where the physics puts it
    com = st["com"]["prize_001"]
    centre = game.physics.prize_pose("prize_001").pos
    assert abs(com[0] - centre[0]) + abs(com[1] - centre[1]) == pytest.approx(0.02, abs=1e-4)
    # leaving experiment mode restores the stage defaults
    game.handle({"type": "set_mode", "mode": "game"})
    assert game.state()["params"]["prizes.0.mass"] == pytest.approx(bridge.prizes[0].mass)
    assert "contacts" not in game.state()


def test_bar_gap_moves_only_the_bars(bridge):
    game = experiment(bridge)
    assert game.state()["geom_offsets"] == {}
    game.handle({"type": "reset", "params": {"bars.gap": 0.15}})
    off = game.state()["geom_offsets"]
    assert off == {"bar_front": [0.0, pytest.approx(-0.01), 0.0], "bar_back": [0.0, pytest.approx(0.01), 0.0]}


def test_contact_forces_balance_the_weight(bridge):
    """The box rests on two bars: the contact forces on it add up to m g."""
    game = experiment(bridge)
    game.advance(1.0)
    st = game.state()
    on_prize = [c for c in st["contacts"] if c["body"] == "prize_001"]
    assert len(on_prize) >= 2 and all(c["other"] == "world" for c in on_prize)
    fz = sum(c["force"][2] for c in on_prize)
    assert fz == pytest.approx(bridge.prizes[0].mass * 9.81, rel=0.02)
    assert all(c["pos"][2] == pytest.approx(bridge.bars.height + bridge.bars.diameter / 2, abs=2e-3) for c in on_prize)
