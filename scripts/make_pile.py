"""Build the plush stage's starting heap by piling plush up in MuJoCo.

    uv run python scripts/make_pile.py [--scenario scenarios/plush.yaml] [--seed 1] [--check]

Plush are dropped one at a time, in random orientations, near the back-right
corner of the deck, the way staff heap plush up in a real machine. Each one
falls, rolls and settles before the next one is dropped (the same placement
as dropping a plush into the machine, D19). The back and side walls hold the
heap up; it slopes down towards the player. Finally the whole heap settles.

Seeds are tried in turn until the heap rests on the deck, clear of the chute,
below the claw, with several plush lying on other plush only, and does not
creep. The settled
poses are written into the scenario's ``prizes:`` block, so the stage starts
as a heap that is already at rest. Nothing holds it together but contacts
and friction: every plush is a free body (D20).

``--check`` builds the heap and prints it without writing the scenario.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crane_sim import plush  # noqa: E402
from crane_sim.physics import PhysicsWorld  # noqa: E402
from crane_sim.scenario import Scenario  # noqa: E402

#: where the plush are dropped: far enough from the walls that a plush in any
#: orientation clears them, so they fall and roll into the corner
DROP_AT = (0.22, 0.15)
DROP_SPREAD = 0.03
#: plush heaped up, in drop order
HEAP = ("panda", "bear", "bunny") * 4
#: plush standing on their own, away from the heap: (kind, (x, y), yaw)
LOOSE = (("bear", (0.05, -0.10), 15.0),)
#: highest allowed point of the heap: the finger tips hang at 0.522 m when the
#: claw is at the top of its travel, and must pass over the heap
MAX_TOP = 0.50
#: at least this many plush must rest on other plush only (not on the deck)
MIN_ON_TOP = 3
SPAWN_Z = 0.85
SETTLE_EACH = 0.8
SETTLE_END = 6.0
#: after settling, no plush may move more than CREEP_MAX metres in CREEP_TIME
#: seconds (soft contacts let a loaded plush slip very slowly, D20)
CREEP_TIME = 10.0
CREEP_MAX = 0.0003


def euler_from_quat(q: np.ndarray) -> list[float]:
    """MuJoCo quaternion (w, x, y, z) -> extrinsic XYZ Euler angles in degrees (R = Rz Ry Rx)."""
    w, x, y, z = q / np.linalg.norm(q)
    r00 = 1 - 2 * (y * y + z * z)
    r10 = 2 * (x * y + w * z)
    r20 = 2 * (x * z - w * y)
    r21 = 2 * (y * z + w * x)
    r22 = 1 - 2 * (x * x + y * y)
    ry = -math.asin(max(-1.0, min(1.0, r20)))
    rx = math.atan2(r21, r22)
    rz = math.atan2(r10, r00)
    return [math.degrees(a) for a in (rx, ry, rz)]


def random_euler(rng: np.random.Generator) -> list[float]:
    """A uniformly random orientation as extrinsic XYZ Euler angles (degrees)."""
    u1, u2, u3 = rng.random(3)
    q = np.array([
        math.sqrt(1 - u1) * math.sin(2 * math.pi * u2),
        math.sqrt(1 - u1) * math.cos(2 * math.pi * u2),
        math.sqrt(u1) * math.sin(2 * math.pi * u3),
        math.sqrt(u1) * math.cos(2 * math.pi * u3),
    ])
    return euler_from_quat(q)


def build(base: Scenario, seed: int) -> tuple[list[dict], PhysicsWorld]:
    """Drop the heap and the loose plush; return their settled specs and the world."""
    rng = np.random.default_rng(seed)
    data = base.to_dict()
    counts: dict[str, int] = {}
    specs: list[dict] = []
    world: PhysicsWorld | None = None

    def add(kind: str, x: float, y: float, euler: list[float]) -> None:
        nonlocal world
        counts[kind] = counts.get(kind, 0) + 1
        pid = f"{kind}_{counts[kind]:03d}"
        specs.append({"id": pid, "shape": "plush", "kind": kind, "mass": plush.kind(kind).mass,
                      "pos": [x, y, SPAWN_Z], "euler_deg": euler})
        data["prizes"] = specs
        new = PhysicsWorld(Scenario.from_dict(data))
        if world is not None:
            new.transfer_state(world)
        if not new.lower_until_contact(pid, clearance=0.02, floor_z=base.deck.height):
            raise RuntimeError(f"{pid} touches something at its spawn pose")
        world = new
        world.step(round(SETTLE_EACH / world.model.opt.timestep))

    for kind in HEAP:
        r = DROP_SPREAD * math.sqrt(rng.random())
        a = rng.uniform(0, 2 * math.pi)
        add(kind, DROP_AT[0] + r * math.cos(a), DROP_AT[1] + r * math.sin(a), random_euler(rng))
    for kind, (x, y), yaw in LOOSE:
        add(kind, x, y, [0.0, 0.0, yaw])
    assert world is not None
    world.step(round(SETTLE_END / world.model.opt.timestep))
    out = []
    for s in specs:
        pose = world.prize_pose(s["id"])
        out.append({**s, "pos": [round(float(v), 4) for v in pose.pos],
                    "euler_deg": [round(v, 2) for v in euler_from_quat(np.asarray(pose.quat_wxyz))]})
    return out, world


def problems(world: PhysicsWorld, scenario: Scenario, specs: list[dict], verbose: bool) -> list[str]:
    """Why a heap is not usable as a starting layout (empty when it is)."""
    deck = scenario.deck
    out, top, on_top = [], 0.0, 0
    for s in specs:
        pid = s["id"]
        pts = world.prize_points(pid)
        lin, ang = world.prize_velocity(pid)
        resting_on_plush = "world" not in set(world.body_contacts(pid))
        on_top += resting_on_plush
        top = max(top, float(pts[:, 2].max()))
        if verbose:
            print(f"  {pid:10s} pos {s['pos']}  top {pts[:, 2].max():.3f}  v {lin:.1e} w {ang:.1e}"
                  + ("  (on other plush)" if resting_on_plush else ""))
        x, y = s["pos"][:2]
        (cx0, cx1), (cy0, cy1) = deck.chute_x, deck.chute_y
        if pts[:, 2].min() < deck.height - 0.005:
            out.append(f"{pid} fell off the deck")
        elif cx0 - 0.09 < x < cx1 + 0.09 and cy0 - 0.09 < y < cy1 + 0.09:
            out.append(f"{pid} rests next to the chute")
        if lin > 2e-3 or ang > 2e-2:
            out.append(f"{pid} still moving")
    start = {s["id"]: world.prize_pose(s["id"]).pos for s in specs}
    world.step(round(CREEP_TIME / world.model.opt.timestep))
    creep = max(float(np.linalg.norm(np.subtract(world.prize_pose(p).pos, q))) for p, q in start.items())
    if verbose:
        print(f"creep: at most {creep * 1000:.2f} mm in {CREEP_TIME:.0f} s")
    if creep > CREEP_MAX:
        out.append(f"creeps {creep * 1000:.1f} mm in {CREEP_TIME:.0f} s")
    if top > MAX_TOP:
        out.append(f"heap too high ({top:.3f} m > {MAX_TOP} m)")
    if on_top < MIN_ON_TOP:
        out.append(f"only {on_top} plush rest on other plush (want {MIN_ON_TOP})")
    if verbose:
        print(f"heap top {top:.3f} m (limit {MAX_TOP}), {on_top} plush resting on other plush")
    return out


def write(path: Path, specs: list[dict], seed: int) -> None:
    text = path.read_text(encoding="utf-8")
    lines = [f"# generated by scripts/make_pile.py --seed {seed}: settled poses, do not edit by hand",
             "prizes:"]
    for s in specs:
        lines.append(
            f"  - {{id: {s['id']}, shape: plush, kind: {s['kind']}, mass: {s['mass']}, "
            f"pos: [{', '.join(f'{v:.4f}' for v in s['pos'])}], "
            f"euler_deg: [{', '.join(f'{v:.2f}' for v in s['euler_deg'])}]}}"
        )
    block = re.compile(r"(?:# generated by scripts/make_pile\.py[^\n]*\n)?prizes:\n(?:  .*\n)+")
    if not block.search(text):
        raise SystemExit(f"no prizes: block found in {path}")
    path.write_text(block.sub(lambda _: "\n".join(lines) + "\n", text, count=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default=str(ROOT / "scenarios/plush.yaml"))
    ap.add_argument("--seed", type=int, default=1, help="first seed to try")
    ap.add_argument("--tries", type=int, default=30)
    ap.add_argument("--check", action="store_true", help="build and print the heap only")
    a = ap.parse_args()
    path = Path(a.scenario)
    base = Scenario.load(path)
    for seed in range(a.seed, a.seed + a.tries):
        specs, world = build(base, seed)
        bad = problems(world, base, specs, verbose=False)
        if bad:
            print(f"seed {seed}: " + "; ".join(bad))
            continue
        print(f"seed {seed}: ok")
        problems(world, base, specs, verbose=True)
        if not a.check:
            write(path, specs, seed)
            print(f"wrote {len(specs)} prizes to {path}")
        return
    raise SystemExit("no usable heap found: change the heap or try more seeds")


if __name__ == "__main__":
    main()
