"""Record one coin play on the plush stage as the messages the server would send.

    uv run python scripts/demo_gif/record.py OUT.json [--prize bear_005] [--dx 0.005] [--dy 0]

The play is simulated here, not in the browser: the aim is scripted (the
prize's centre of mass plus an offset) and everything after the drop is
MuJoCo. Every 80 ms of simulation time one frame is stored: the events since
the previous frame plus a full ``state`` message, built by the real
``Session`` so the client sees exactly what the server would send.
Exits non-zero if the play does not win, so the README never shows a loss
labelled as a win.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "backend")]

from crane_backend.server import Session, _json_safe  # noqa: E402
from crane_sim.autoplay import ScriptedPlayer  # noqa: E402
from crane_sim.game import Game  # noqa: E402
from crane_sim.scenario import Scenario  # noqa: E402

FRAME_TICKS = 4  # control ticks are 20 ms: one frame per 80 ms


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--scenario", default=str(ROOT / "scenarios/plush.yaml"))
    ap.add_argument("--prize", default="bear_005")
    # a winning aim found with a grid around the bear's centre of mass (wins at
    # (0, 0), (+5, 0) and (+5, -5) mm of the 3 x 3 grid at 5 mm spacing)
    ap.add_argument("--dx", type=float, default=0.005)
    ap.add_argument("--dy", type=float, default=0.0)
    ap.add_argument("--idle", type=float, default=2.0, help="seconds of idle heap before the coin")
    a = ap.parse_args()

    game = Game(Scenario.load(a.scenario))
    session = Session("demo", Path(a.scenario).stem, game)
    pending: list[dict] = []
    frames: list[dict] = []
    ticks = 0
    step_one = game.step

    def step(n: int = 1) -> list[dict]:
        nonlocal ticks
        out: list[dict] = []
        for _ in range(n):
            ev = step_one(1)
            out += ev
            pending.extend(ev)
            ticks += 1
            if ticks % FRAME_TICKS == 0:
                msgs = [_json_safe(m) for m in [*pending, session.state()]]
                frames.append({"t": round(game.physics.time, 4), "phase": game.phase.name, "msgs": msgs})
                pending.clear()
        return out

    game.step = step  # record every tick the scripted player runs

    hello = session.hello()
    game.advance(a.idle)
    com = game.physics.data.xipos[game.physics.prize_body[a.prize]]
    x, y = float(com[0] + a.dx), float(com[1] + a.dy)
    player = ScriptedPlayer(game)
    pending.extend(m for m in player.insert_coin() if m.get("type") == "event")
    step(10)
    player.aim(x, y)
    player.input((0, 0), "drop")
    game.run_until(lambda g: g.controller.idle, timeout=60.0)
    step(100)  # 2 s to show the result

    results = [m for f in frames for m in f["msgs"] if m.get("event") == "play_result"]
    Path(a.out).write_text(json.dumps({"hello": _json_safe(hello), "frames": frames}))
    print(json.dumps({"aim": [round(x, 4), round(y, 4)], "frames": len(frames), "result": results}))
    if not results or not results[-1]["success"]:
        sys.exit("the recorded play did not win")


if __name__ == "__main__":
    main()
