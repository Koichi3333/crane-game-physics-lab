"""Command line entry point: ``python -m crane_sim <command>``.

Commands
--------
build-models   Regenerate ``models/<scenario>.xml`` from ``scenarios/*.yaml``.
export-layout  Write the physics layout JSON that the Blender scene builder reads.
demo           Run one scripted coin play headlessly and print the event log.
render         Save front/side/top PNG snapshots (needs an OpenGL backend,
               e.g. ``MUJOCO_GL=osmesa``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .model_builder import build_mjcf
from .scenario import Scenario

ROOT = Path(__file__).resolve().parents[2]


def cmd_build_models(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(Path(args.scenarios).glob("*.yaml")):
        scenario = Scenario.load(path)
        target = out_dir / f"{scenario.name}.xml"
        target.write_text(build_mjcf(scenario), encoding="utf-8")
        print(f"wrote {target}")
    return 0


def cmd_export_layout(args: argparse.Namespace) -> int:
    from .layout import write_layout

    path = write_layout(Scenario.load(args.scenario), args.out)
    print(f"wrote {path}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .autoplay import ScriptedPlayer
    from .game import Game

    scenario = Scenario.load(args.scenario)
    game = Game(scenario)
    player = ScriptedPlayer(game)
    x, y = args.aim if args.aim else scenario.prizes[0].pos[:2]
    result = player.play(x, y)
    for ev in player.events:
        if ev.get("type") == "event":
            print(json.dumps(ev))
    pose = game.physics.prize_pose(scenario.prizes[0].id)
    print(json.dumps({"result": result, "prize_pos": pose.pos, "prize_quat_wxyz": pose.quat_wxyz,
                      "coins_used": game.credits.coins_used, "obtained": game.credits.obtained}))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    import mujoco
    import numpy as np

    from .physics import PhysicsWorld

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover
        print("render needs Pillow (uv sync installs it in the dev group)", file=sys.stderr)
        return 1
    world = PhysicsWorld(Scenario.load(args.scenario))
    world.step(int(0.5 / world.scenario.physics.timestep))
    renderer = mujoco.Renderer(world.model, 480, 640)
    tiles = []
    for cam in ("front", "side", "top"):
        renderer.update_scene(world.data, camera=cam)
        tiles.append(renderer.render())
    Image.fromarray(np.concatenate(tiles, axis=1)).save(args.out)
    print(f"wrote {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="crane_sim", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-models", help="regenerate models/*.xml")
    b.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    b.add_argument("--out", default=str(ROOT / "models"))
    b.set_defaults(func=cmd_build_models)
    e = sub.add_parser("export-layout", help="write the layout JSON for Blender")
    e.add_argument("--scenario", default=str(ROOT / "scenarios/bridge.yaml"))
    e.add_argument("--out", required=True)
    e.set_defaults(func=cmd_export_layout)
    d = sub.add_parser("demo", help="run one scripted play")
    d.add_argument("--scenario", default=str(ROOT / "scenarios/bridge.yaml"))
    d.add_argument("--aim", type=float, nargs=2, metavar=("X", "Y"))
    d.set_defaults(func=cmd_demo)
    r = sub.add_parser("render", help="save a PNG snapshot (needs MUJOCO_GL)")
    r.add_argument("--scenario", default=str(ROOT / "scenarios/bridge.yaml"))
    r.add_argument("--out", default="snapshot.png")
    r.set_defaults(func=cmd_render)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
