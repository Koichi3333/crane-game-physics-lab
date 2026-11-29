"""Spec §3: the bridge layout must be winnable over several plays, not a free win.

Marked slow (~30 s). Deselect with ``-m "not slow"``.
"""

import importlib.util
from pathlib import Path

import pytest

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.game import Game

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("bridge_difficulty", ROOT / "scripts/bridge_difficulty.py")
bridge_difficulty = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bridge_difficulty)


@pytest.mark.slow
def test_bridge_first_play_rarely_wins(bridge):
    game = Game(bridge)
    aims = bridge_difficulty.candidates(game)
    wins = 0
    for aim in aims:
        g = Game(bridge)
        wins += bool(ScriptedPlayer(g).play(*aim)["acquired"])
    assert wins / len(aims) < 0.05, f"{wins}/{len(aims)} first plays win"


@pytest.mark.slow
def test_bridge_is_winnable_within_a_few_plays(bridge):
    out = bridge_difficulty.run(bridge, max_plays=6, verbose=False)
    assert out["won"], out["history"]
    assert out["plays"] >= 2
    assert out["coins_used"] == out["plays"]
