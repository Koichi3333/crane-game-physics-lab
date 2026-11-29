"""Shared helpers for the acceptance tests."""

from __future__ import annotations

import math

import numpy as np

from crane_sim.controller import Phase
from crane_sim.game import Game


def events(replies, name):
    return [r for r in replies if r.get("type") == "event" and r.get("event") == name]


def phases(replies):
    return [r["phase"] for r in replies if r.get("event") == "phase"]


def quat_angle(q1, q2) -> float:
    """Rotation angle (rad) between two wxyz quaternions."""
    d = abs(float(np.dot(q1, q2)))
    return 2 * math.acos(min(1.0, d))


def wait_idle(game: Game, timeout: float = 60.0):
    return game.run_until(lambda g: g.controller.idle, timeout)


def wait_phase(game: Game, phase: Phase, timeout: float = 30.0):
    return game.run_until(lambda g: g.phase is phase, timeout)
