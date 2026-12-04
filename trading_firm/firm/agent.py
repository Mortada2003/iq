from __future__ import annotations

import math


def fnum(x, default=0.0) -> float:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(x) or math.isinf(x) else x


class Agent:
    name = "Agent"
    floor = ""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state: dict = {}
        self.stats: dict = {"right": 0, "wrong": 0}

    def load(self, d: dict) -> None:
        self.state.update(d.get("state", {}))
        self.stats.update(d.get("stats", {}))

    def dump(self) -> dict:
        return {"state": self.state, "stats": self.stats}

    def score(self, right: bool) -> None:
        self.stats["right" if right else "wrong"] += 1

    @property
    def accuracy(self) -> float:
        n = self.stats["right"] + self.stats["wrong"]
        return self.stats["right"] / n if n else 0.0
