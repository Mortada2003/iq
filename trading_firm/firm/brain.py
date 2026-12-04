"""The firm's memory: learned state (JSON) plus human-readable journals (CSV)."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path


class Brain:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.dir / "state.json"

    def load(self) -> dict:
        if self.state_path.exists():
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save(self, state: dict) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, self.state_path)

    def _append(self, name: str, row: dict) -> None:
        path = self.dir / name
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            if new:
                w.writeheader()
            w.writerow(row)

    def log_decision(self, prop) -> None:
        self._append("decisions.csv", {
            "time": prop.time, "id": prop.id, "symbol": prop.symbol, "side": prop.side,
            "score": round(prop.score, 3), "approved": prop.approved, "verdict": prop.verdict,
            "volume": prop.volume, "ticket": prop.ticket, "account": prop.account_mode,
            "makers": " | ".join(f"{v.agent}:{v.direction:+d}({v.reason})" for v in prop.votes if v.direction),
            "reviewers": " | ".join(f"{o.agent}:{'OK' if o.approve else 'NO'}({o.reason})" for o in prop.reviews),
            "leadership": " | ".join(f"{o.agent}:{'OK' if o.approve else 'NO'}({o.reason})" for o in prop.leaders),
        })

    def log_outcome(self, time, prop, kind: str, r_mult: float, profit, lesson: str) -> None:
        self._append("lessons.csv", {
            "closed": time, "id": prop.id, "symbol": prop.symbol, "side": prop.side, "kind": kind,
            "R": round(r_mult, 3), "profit": profit, "lesson": lesson,
        })
