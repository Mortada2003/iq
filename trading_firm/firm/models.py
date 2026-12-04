from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

import pandas as pd


@dataclass
class SymbolSpec:
    point: float
    tick_size: float
    tick_value: float
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01
    stops_level: int = 0
    digits: int = 5


@dataclass
class Vote:
    """A maker's opinion: +1 buy, -1 sell, 0 no idea."""
    agent: str
    direction: int
    confidence: float
    reason: str
    weight: float = 1.0


@dataclass
class Opinion:
    """A reviewer's / leader's verdict on a proposal."""
    agent: str
    approve: bool
    reason: str
    metric: Optional[float] = None
    learnable: bool = True


@dataclass
class Context:
    symbol: str
    time: pd.Timestamp
    row: dict
    prev: dict
    bid: float
    ask: float
    spec: SymbolSpec
    balance: float
    equity: float
    open_total: int
    open_symbol: int
    account_mode: str  # demo / real / contest / backtest

    @property
    def spread(self) -> float:
        return max(self.ask - self.bid, 0.0)


@dataclass
class Proposal:
    id: str
    symbol: str
    time: str
    direction: int
    score: float
    entry: float
    sl: float
    tp: float
    sl_dist: float
    spread: float
    hour: int
    features: dict = field(default_factory=dict)
    votes: list = field(default_factory=list)
    reviews: list = field(default_factory=list)
    leaders: list = field(default_factory=list)
    approved: bool = False
    verdict: str = ""
    volume: float = 0.0
    risk_money: float = 0.0
    ticket: Optional[int] = None
    account_mode: str = ""

    @property
    def side(self) -> str:
        return "BUY" if self.direction > 0 else "SELL"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Proposal":
        d = dict(d)
        d["votes"] = [Vote(**v) for v in d.get("votes", [])]
        d["reviews"] = [Opinion(**o) for o in d.get("reviews", [])]
        d["leaders"] = [Opinion(**o) for o in d.get("leaders", [])]
        return Proposal(**d)
