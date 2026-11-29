"""How often does one coin win a plush? Grid of aim points around each plush.

    uv run python scripts/plush_difficulty.py [--scenario scenarios/plush.yaml] [--grid 5] [--span 0.02]
        [--yaw 0 --yaw 90 ...] [--set claw.max_torque=0.1]

Each kind is tested alone on the stage (the other prizes are removed), sitting
upright at the same spot and yaw. A play aims at ``plush + offset`` for every
offset on a ``grid x grid`` lattice of half-width ``span``, drops, and counts
a win when the physics delivers the plush to the exit. The aim offset is
relative to the plush's centre of mass, which is where a player would aim.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crane_sim import plush  # noqa: E402
from crane_sim.autoplay import ScriptedPlayer  # noqa: E402
from crane_sim.game import Game  # noqa: E402
from crane_sim.scenario import Scenario  # noqa: E402

SPOT = (0.08, 0.06)


def single(base: Scenario, kind: str, yaw: float = 0.0, overrides: dict | None = None) -> Scenario:
    proto = next(p for p in base.prizes if p.kind == kind)
    data = base.to_dict()
    prize = next(p for p in data["prizes"] if p["id"] == proto.id)
    prize["pos"] = [SPOT[0], SPOT[1], base.deck.height + plush.rest_height(plush.kind(kind)) + 0.0005]
    prize["euler_deg"] = [0.0, 0.0, yaw]
    data["prizes"] = [prize]
    s = Scenario.from_dict(data)
    return s.with_overrides(overrides) if overrides else s


def one(args: tuple) -> dict:
    scenario, dx, dy = args
    game = Game(scenario)
    game.advance(0.5)
    pid = scenario.prizes[0].id
    com = game.physics.data.xipos[game.physics.prize_body[pid]]
    result = ScriptedPlayer(game).play(float(com[0] + dx), float(com[1] + dy))
    return {"dx": dx, "dy": dy, "won": bool(result["success"]), "stop": result.get("descend_stop")}


def sweep(scenario: Scenario, grid: int, span: float, workers: int) -> list[dict]:
    offs = np.linspace(-span, span, grid) if grid > 1 else np.array([0.0])
    jobs = [(scenario, float(dx), float(dy)) for dy in offs for dx in offs]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(one, jobs))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default=str(ROOT / "scenarios/plush.yaml"))
    ap.add_argument("--grid", type=int, default=5)
    ap.add_argument("--span", type=float, default=0.02)
    ap.add_argument("--yaw", type=float, action="append", help="plush yaw in degrees (repeatable; default 0)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--set", action="append", default=[], help="override, e.g. claw.max_torque=0.1")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    base = Scenario.load(a.scenario)
    overrides: dict = {}
    for item in a.set:
        path, value = item.split("=")
        node = overrides
        *parents, leaf = path.split(".")
        for p in parents:
            node = node.setdefault(int(p) if p.isdigit() else p, {})
        node[leaf] = float(value)
    out = {}
    yaws = a.yaw or [0.0]
    for kind in sorted({p.kind for p in base.prizes if p.shape == "plush"}):
        rows = []
        for yaw in yaws:
            part = sweep(single(base, kind, yaw, overrides), a.grid, a.span, a.workers)
            rows += [{**r, "yaw": yaw} for r in part]
            if not a.json:
                won = sum(r["won"] for r in part)
                print(f"{kind:6s} yaw {yaw:5.0f}: {won:3d}/{len(part)} wins")
                n = a.grid
                for j in reversed(range(n)):
                    print("   " + " ".join("W" if part[j * n + i]["won"] else "." for i in range(n)))
        won = sum(r["won"] for r in rows)
        out[kind] = {"won": won, "plays": len(rows), "rate": won / len(rows), "rows": rows}
        if not a.json:
            print(f"{kind:6s} total: {won}/{len(rows)} wins ({100 * won / len(rows):.0f} %)")
    if a.json:
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in out.items()}))


if __name__ == "__main__":
    main()
