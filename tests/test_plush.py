"""Plush prizes (D18), dropping plush into the machine (D19), weight and heaps (D20)."""

import mujoco
import numpy as np
import pytest

from crane_sim import plush
from crane_sim.controller import Phase
from crane_sim.game import MAX_PRIZES, Game
from crane_sim.physics import PhysicsWorld
from crane_sim.scenario import Scenario, ScenarioError

from helpers import events, wait_idle, wait_phase


# ------------------------------------------------------------- the model
def test_plush_mass_properties_come_from_the_parts(plush_stage):
    world = PhysicsWorld(plush_stage)
    m = world.model
    for p in plush_stage.prizes:
        b = world.prize_body[p.id]
        mp = plush.mass_properties(p.kind, p.mass)
        assert m.body_mass[b] == pytest.approx(p.mass)
        np.testing.assert_allclose(m.body_ipos[b], mp["ipos"], atol=1e-9)
        # the geoms carry no extra mass
        geoms = range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b])
        assert len(geoms) == len(plush.kind(p.kind).parts)
    bear, bunny = plush.mass_properties("bear", 0.16), plush.mass_properties("bunny", 0.22)
    # the bunny's bean-filled head puts its centre of mass much higher
    assert bunny["ipos"][2] > bear["ipos"][2] + 0.03
    # the panda is the biggest and heaviest
    panda = plush.kind("panda")
    assert panda.mass > max(k.mass for k in plush.KINDS.values() if k is not panda)
    assert plush.footprint_radius(panda) > plush.footprint_radius(plush.kind("bear"))


def test_plush_contacts_resist_rolling(plush_stage):
    """Soft fabric: plush contacts with the deck and with each other carry rolling friction (D20)."""
    world = PhysicsWorld(plush_stage)
    m = world.model
    for p in plush_stage.prizes:
        g = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{p.id}_col_body")
        assert m.geom_condim[g] == 6 and m.geom_friction[g][2] == pytest.approx(plush.kind(p.kind).rolling)
        deck = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_PAIR, f"{p.id}_col_body__deck_main")
        claw = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_PAIR, f"{p.id}_col_body__finger_1_tip")
        assert m.pair_dim[deck] == 6 and m.pair_friction[deck][3] == pytest.approx(plush.kind(p.kind).rolling)
        assert m.pair_dim[claw] == 4  # against the claw: unchanged (D03)


def test_starting_heap_rests(plush_stage):
    """The stage starts as a heap (scripts/make_pile.py): plush lie on other plush and stay put (D20)."""
    world = PhysicsWorld(plush_stage)
    world.step(1)
    on_top = [p for p in world.prize_ids if "world" not in world.body_contacts(p)]
    assert len(on_top) >= 3, on_top
    top = max(world.prize_points(p)[:, 2].max() for p in world.prize_ids)
    assert top < 0.50  # under the finger tips of the claw at the top of its travel
    start = {p: world.prize_pose(p) for p in world.prize_ids}
    world.step(2500)  # 5 s
    for p in world.prize_ids:
        np.testing.assert_allclose(world.prize_pose(p).pos, start[p].pos, atol=1.5e-3)
        lin, ang = world.prize_velocity(p)
        assert lin < 1e-3 and ang < 1e-2
    # they still rest on each other
    assert all("world" not in world.body_contacts(p) for p in on_top)


def test_a_plush_dropped_on_the_heap_stays_on_top(plush_stage):
    """Piling up: a plush dropped onto the heap comes to rest on other plush, off the deck (D20)."""
    game = Game(plush_stage)
    game.advance(0.2)
    pid = events(game.handle({"type": "add_prize", "kind": "bear", "pos": [0.22, 0.12]}), "prize_added")[0]["id"]
    game.advance(4.0)
    w = game.physics
    assert w.prize_points(pid)[:, 2].min() > plush_stage.deck.height + 0.10
    touching = set(w.body_contacts(pid))
    assert touching and "world" not in touching
    assert w.prize_velocity(pid)[0] < 1e-3


def test_plush_points_bound_every_part(plush_stage):
    world = PhysicsWorld(plush_stage)
    world.step(200)
    m, d = world.model, world.data
    for p in plush_stage.prizes:
        pts = world.prize_points(p.id)
        b = world.prize_body[p.id]
        for g in range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b]):
            # the geom's own world AABB lies inside the points' AABB
            r = m.geom_size[g][0]
            c = d.geom_xpos[g]
            assert np.all(pts.min(axis=0) <= c - r + 1e-9) and np.all(pts.max(axis=0) >= c + r - 1e-9)


def test_unknown_plush_kind_is_rejected(plush_stage):
    data = plush_stage.to_dict()
    data["prizes"][0]["kind"] = "dragon"
    with pytest.raises(ScenarioError):
        Scenario.from_dict(data)


def _difficulty():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import plush_difficulty

    return plush_difficulty


@pytest.mark.slow
def test_every_kind_is_winnable_but_none_is_easy(plush_stage):
    """Grid of well-aimed plays (scripts/plush_difficulty.py, D18, D20)."""
    d = _difficulty()
    offs = np.linspace(-0.02, 0.02, 4)
    for kind in plush.KINDS:
        s = d.single(plush_stage, kind)
        wins = [d.one((s, float(dx), float(dy)))["won"] for dy in offs for dx in offs]
        rate = sum(wins) / len(wins)
        assert 0.0 < rate <= 0.35, (kind, rate)


@pytest.mark.slow
def test_weight_pulls_a_grasped_plush_out_of_the_claw(plush_stage):
    """The same well-aimed play: a light bear is delivered, the real (heavier) bear is
    lifted all the way and then slips out of the claw on the way to the chute (D20)."""
    from crane_sim.autoplay import ScriptedPlayer

    d = _difficulty()

    def play(mass: float | None) -> tuple[bool, float]:
        s = d.single(plush_stage, "bear", overrides={"prizes": {0: {"mass": mass}}} if mass else None)
        game = Game(s)
        game.advance(0.5)
        pid = s.prizes[0].id
        b = game.physics.prize_body[pid]
        com = game.physics.data.xipos[b].copy()
        player = ScriptedPlayer(game)
        player.insert_coin()
        player.aim(float(com[0] - 0.01), float(com[1]))
        player.input((0, 0), "drop")
        rise, won = 0.0, False
        while not game.controller.idle:
            for ev in game.step(1):
                won = won or (ev.get("event") == "play_result" and ev["success"])
            if game.phase in (Phase.LIFT, Phase.RETURN):
                rise = max(rise, float(game.physics.data.xipos[b][2] - com[2]))
        return won, rise

    assert play(0.10) == (True, pytest.approx(0.3, abs=0.03))
    won, rise = play(None)
    assert not won and rise > 0.2


# ------------------------------------------------------------- drop in
def test_drop_in_keeps_everything_else_exactly(plush_stage):
    game = Game(plush_stage)
    game.advance(0.5)
    before = game.physics.state_vector().copy()
    ids = list(game.physics.prize_ids)
    poses = {p: game.physics.prize_pose(p) for p in ids}
    t = game.physics.time
    r = game.handle({"type": "add_prize", "kind": "panda", "pos": [0.0, -0.05]})
    ev = events(r, "prize_added")[0]
    assert ev["id"] == "panda_005" and ev["kind"] == "panda"
    assert game.physics.time == t
    assert {p: game.physics.prize_pose(p) for p in ids} == poses
    assert game.physics.prize_ids == ids + ["panda_005"]
    assert len(game.physics.state_vector()) == len(before) + 13  # one more free joint (7 qpos + 6 qvel)
    st = game.state()
    assert st["prize_kinds"]["panda_005"] == "panda" and st["prizes_remaining"] == len(ids) + 1
    # it falls in and comes to rest on the deck
    game.advance(4.0)
    pose = game.physics.prize_pose("panda_005")
    assert pose.pos[2] < 0.30 and game.physics.prize_velocity("panda_005")[0] < 0.01


def test_drop_in_rules(plush_stage):
    game = Game(plush_stage)
    assert events(game.handle({"type": "add_prize", "kind": "dragon"}), "input_rejected")[0]["reason"] == "invalid_kind"
    for pos, reason in (([-0.3, -0.25], "over_exit"), ([0.45, 0.0], "outside_play_field"),
                        ([0.0, float("nan")], "invalid_pos"), (["a", 0], "invalid_pos")):
        r = game.handle({"type": "add_prize", "kind": "bear", "pos": pos})
        assert events(r, "input_rejected")[0]["reason"] == reason, pos
    # dropping onto another plush puts it on top, never inside (bear_005 sits alone)
    target = game.physics.prize_pose("bear_005").pos
    r = game.handle({"type": "add_prize", "kind": "bear", "pos": [target[0], target[1]]})
    assert events(r, "prize_added")[0]["id"] == "bear_006"
    assert game.physics.prize_pose("bear_006").pos[2] > target[2] + 0.08
    assert not game.physics.body_contacts("bear_006")
    # not while a play is running
    game.handle({"type": "coin_insert", "request_id": "c-1"})
    wait_phase(game, Phase.AIM)
    r = game.handle({"type": "add_prize", "kind": "bear"})
    assert events(r, "input_rejected")[0]["reason"] == "only_when_idle"
    game.handle({"type": "input", "seq": 1, "move": [0, 0], "action": "drop"})
    wait_idle(game)
    # coins are untouched by stocking the machine
    assert game.credits.coins_used == 1


def test_machine_full_and_reset_restores_the_stage(plush_stage):
    game = Game(plush_stage)
    added = []
    for i in range(MAX_PRIZES):
        r = game.handle({"type": "add_prize", "kind": ("bear", "bunny", "panda")[i % 3]})
        if events(r, "prize_added"):
            added.append(events(r, "prize_added")[0]["id"])
        game.advance(0.6)
    assert len(game.scenario.prizes) == MAX_PRIZES
    assert events(game.handle({"type": "add_prize", "kind": "bear"}), "input_rejected")[0]["reason"] == "machine_full"
    game.advance(1.0)  # a crowded machine stays stable
    game.handle({"type": "reset"})
    assert [p.id for p in game.scenario.prizes] == [p.id for p in plush_stage.prizes]
    assert game.added == []


def test_drop_in_replays_identically(plush_stage):
    game = Game(plush_stage)
    game.advance(0.3)
    game.handle({"type": "add_prize", "kind": "bear"})
    game.advance(0.5)
    game.handle({"type": "add_prize", "kind": "panda"})
    game.advance(1.0)
    replay = Game.replay(plush_stage, game.input_log, game.tick)
    np.testing.assert_array_equal(replay.physics.state_vector(), game.physics.state_vector())


def test_drop_in_works_on_every_stage(bridge, flat):
    for s, pos in ((bridge, [0.0, 0.0]), (flat, [0.15, 0.1])):
        game = Game(s)
        r = game.handle({"type": "add_prize", "kind": "bear", "pos": pos})
        assert events(r, "prize_added"), r
        game.advance(3.0)
        # it comes to rest wherever the physics takes it (on the bridge a round,
        # tilted bear may roll off the box top and fall into the pit)
        assert game.physics.prize_velocity("bear_001")[0] < 0.01
    assert game.physics.prize_pose("bear_001").pos[2] > 0.3  # flat stage: on the deck


def test_acquisitions_after_drop_in_are_not_credited_to_an_old_play(plush_stage):
    game = Game(plush_stage)
    game.handle({"type": "coin_insert", "request_id": "c-1"})
    wait_phase(game, Phase.AIM)
    game.handle({"type": "input", "seq": 1, "move": [0, 0], "action": "drop"})
    wait_idle(game)
    assert game.last_play is not None
    added = events(game.handle({"type": "add_prize", "kind": "bear"}), "prize_added")[0]["id"]
    assert game.last_play is None
    ev = game._credit("bear_001")[0]
    assert ev["note"].startswith("acquired before any play") and game.credits.obtained == 0
    # (the internal credit call above only checks the attribution rule)
    assert mujoco.mj_name2id(game.physics.model, mujoco.mjtObj.mjOBJ_BODY, added) >= 0
