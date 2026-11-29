"""Difficulty probe for the bridge stage (spec §3: "winnable over several plays").

For each play, a greedy look-ahead tries a grid of aim points around the box
on deep copies of the game, keeps the one that makes the most progress, and
commits it.  Progress = how close the box is to passing the bars:
``min(span_across_bars - gap, bar_y - |com_y|)`` (negative => falls).
This is a planning tool, not part of the game: the committed plays are
ordinary coin plays, so the result is purely physical.

Usage:
    uv run python scripts/bridge_difficulty.py [--max-plays 15] [--override JSON]
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path

import numpy as np

from crane_sim.autoplay import ScriptedPlayer
from crane_sim.game import Game
from crane_sim.scenario import Scenario


def progress(game: Game) -> float:
    ph = game.physics
    pid = ph.prize_ids[0]
    if pid in game.judge.acquired or pid in game.judge.passed:
        return -1.0
    pts = ph.prize_points(pid)
    span = pts[:, 1].max() - pts[:, 1].min()
    com_y = ph.prize_pose(pid).pos[1]
    s = game.scenario
    return float(min(span - s.bars.gap, s.bar_y - abs(com_y)))


def candidates(game: Game) -> list[tuple[float, float]]:
    c = game.scenario.claw
    bx, by, _ = game.physics.prize_pose(game.physics.prize_ids[0]).pos
    out = []
    for dx in (-0.10, -0.05, 0.0, 0.05, 0.10):
        for dy in (-0.16, -0.12, -0.08, -0.04, 0.0, 0.04, 0.08, 0.12, 0.16):
            x = min(max(bx + dx, c.x_range[0]), c.x_range[1])
            y = min(max(by + dy, c.y_range[0]), c.y_range[1])
            out.append((round(x, 4), round(y, 4)))
    return sorted(set(out))


def run(scenario: Scenario, max_plays: int, verbose: bool = True) -> dict:
    game = Game(scenario)
    history = []
    t0 = time.time()
    for n in range(1, max_plays + 1):
        best = None
        for aim in candidates(game):
            trial = copy.deepcopy(game)
            ScriptedPlayer(trial).play(*aim)
            score = progress(trial)
            if best is None or score < best[0]:
                best = (score, aim)
        assert best is not None
        result = ScriptedPlayer(game).play(*best[1])
        pose = game.physics.prize_pose(game.physics.prize_ids[0])
        history.append({"play": n, "aim": best[1], "progress": round(best[0], 4),
                        "acquired": result["acquired"], "box_pos": [round(v, 4) for v in pose.pos]})
        if verbose:
            print(f"play {n:2d} aim={best[1]} progress={best[0]:+.4f} box={history[-1]['box_pos']} "
                  f"acquired={result['acquired']}", flush=True)
        if result["acquired"]:
            break
    won = bool(history and history[-1]["acquired"])
    return {"won": won, "plays": len(history), "history": history,
            "coins_used": game.credits.coins_used, "seconds": round(time.time() - t0, 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default=str(Path(__file__).resolve().parents[1] / "scenarios/bridge.yaml"))
    ap.add_argument("--max-plays", type=int, default=15)
    ap.add_argument("--override", default="{}", help="JSON overrides, e.g. '{\"prizes\":{\"0\":{\"mass\":0.5}}}'")
    args = ap.parse_args()
    scenario = Scenario.load(args.scenario).with_overrides(json.loads(args.override))
    out = run(scenario, args.max_plays)
    print(json.dumps({k: v for k, v in out.items() if k != "history"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
