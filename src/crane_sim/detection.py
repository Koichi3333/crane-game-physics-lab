"""Prize acquisition judgement, derived only from physical state.

Spec §4: a prize counts only when the *whole* prize (not just its centre) has
passed the acquisition boundary and lies inside the exit volume, and only
after it has come to rest.  Each prize is counted at most once.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .physics import PhysicsWorld
from .scenario import DropZone


@dataclass(frozen=True)
class Acquisition:
    prize_id: str
    time: float


def points_inside_zone(points: np.ndarray, zone: DropZone) -> bool:
    """True when every point is below the boundary and inside the exit footprint."""
    tol = zone.xy_tolerance
    return bool(
        np.all(points[:, 2] < zone.z_boundary)
        and np.all(points[:, 0] >= zone.x[0] - tol)
        and np.all(points[:, 0] <= zone.x[1] + tol)
        and np.all(points[:, 1] >= zone.y[0] - tol)
        and np.all(points[:, 1] <= zone.y[1] + tol)
    )


class AcquisitionJudge:
    def __init__(self, physics: PhysicsWorld):
        self.physics = physics
        self.zone = physics.scenario.drop_zone
        self.passed: set[str] = set()
        self.acquired: dict[str, Acquisition] = {}
        self._rest_since: dict[str, float] = {}

    def update(self) -> tuple[list[str], list[Acquisition]]:
        """Evaluate all prizes; return (newly dropped ids, new acquisitions)."""
        ph, zone = self.physics, self.zone
        now = ph.time
        dropped: list[str] = []
        acquired: list[Acquisition] = []
        for pid in ph.prize_ids:
            if pid in self.acquired:
                continue
            inside = points_inside_zone(ph.prize_points(pid), zone)
            if not inside:
                self._rest_since.pop(pid, None)
                continue
            if pid not in self.passed:
                self.passed.add(pid)
                dropped.append(pid)
            lin, ang = ph.prize_velocity(pid)
            if lin < zone.settle_lin_vel and ang < zone.settle_ang_vel:
                since = self._rest_since.setdefault(pid, now)
                if now - since >= zone.settle_time - 1e-9:
                    rec = Acquisition(pid, now)
                    self.acquired[pid] = rec
                    acquired.append(rec)
            else:
                self._rest_since.pop(pid, None)
        return dropped, acquired

    def all_at_rest(self) -> bool:
        zone = self.zone
        for pid in self.physics.prize_ids:
            lin, ang = self.physics.prize_velocity(pid)
            if lin >= zone.settle_lin_vel or ang >= zone.settle_ang_vel:
                return False
        return True

    @property
    def remaining(self) -> list[str]:
        return [p for p in self.physics.prize_ids if p not in self.acquired]
