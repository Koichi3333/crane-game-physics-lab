"""Scripted player used by tests and experiments (no AI, just aiming at a point)."""

from __future__ import annotations

import math
from typing import Any

from .controller import Phase
from .game import Game


class ScriptedPlayer:
    """Sends coin/input messages like a client would, aiming at a target XY."""

    def __init__(self, game: Game, seq_start: int = 0):
        self.game = game
        self.seq = max(seq_start, game.last_seq)
        self.events: list[dict[str, Any]] = []

    def _send(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        replies = self.game.handle(msg)
        self.events += replies
        return replies

    def input(self, move: tuple[float, float], action: str = "aim") -> list[dict[str, Any]]:
        self.seq += 1
        return self._send({"type": "input", "seq": self.seq, "move": list(move), "action": action})

    def insert_coin(self) -> list[dict[str, Any]]:
        # request ids must be unique per session; derive from the session counter
        rid = f"auto-{self.game.credits.coins_used + len(self.game.processed_requests) + 1:05d}"
        return self._send({"type": "coin_insert", "request_id": rid})

    def aim(self, x: float, y: float, timeout: float = 15.0, tol: float = 0.002) -> bool:
        g = self.game
        end = g.physics.time + timeout
        while g.phase is Phase.AIM and g.physics.time < end:
            st = g.physics.claw_state()
            dx, dy = x - st["x"], y - st["y"]
            d = math.hypot(dx, dy)
            if d < tol:
                self.input((0, 0))
                return True
            # slow down near the goal (the gantry has an acceleration limit)
            k = min(1.0, d / 0.06) / d
            self.input((dx * k, dy * k))
            self.events += g.step(1)
        return False

    def play(self, x: float, y: float, start: str = "coin") -> dict[str, Any]:
        """One full play aimed at (x, y). Returns the play_result event."""
        g = self.game
        replies = self.insert_coin() if start == "coin" else self._send({"type": "trial_start"})
        if g.phase is not Phase.AIM:
            raise RuntimeError(f"play did not start: {replies}")
        self.aim(x, y)
        self.input((0, 0), "drop")
        start_idx = len(self.events)
        self.events += g.run_until(lambda gg: gg.controller.idle, timeout=60.0)
        for ev in self.events[start_idx:]:
            if ev.get("event") == "play_result":
                return ev
        raise RuntimeError("play did not finish")
