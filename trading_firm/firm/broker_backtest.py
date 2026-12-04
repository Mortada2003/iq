"""Simulated broker for testing the firm on historical bars."""
from __future__ import annotations

from .exits import check_exit, mark_price
from .models import SymbolSpec


class BacktestBroker:
    def __init__(self, spec: SymbolSpec, balance: float):
        self.spec = spec
        self.balance = balance
        self.equity = balance
        self.positions = {}   # ticket -> dict
        self.next_ticket = 1
        self.spread = 0.0
        self.bar = None

    def set_bar(self, bar: dict, spread: float) -> list:
        """Advance to a new closed bar. Returns closed trades [(ticket, profit, time)]."""
        self.bar, self.spread = bar, spread
        closed = []
        for t, p in list(self.positions.items()):
            if bar["time"] <= p["time"]:
                continue
            px = check_exit(p["dir"], p["sl"], p["tp"], bar, p["spread"])
            if px is not None:
                profit = self._pnl(p, px)
                self.balance += profit
                del self.positions[t]
                closed.append((t, profit, bar["time"]))
        self.equity = self.balance + sum(
            self._pnl(p, mark_price(p["dir"], bar, spread)) for p in self.positions.values())
        return closed

    def _pnl(self, p, px):
        return p["dir"] * (px - p["entry"]) / self.spec.tick_size * self.spec.tick_value * p["volume"]

    def quote(self):
        return self.bar["close"], self.bar["close"] + self.spread

    def open_position(self, symbol, direction, volume, sl, tp, comment=""):
        bid, ask = self.quote()
        t = self.next_ticket
        self.next_ticket += 1
        self.positions[t] = {"dir": direction, "entry": ask if direction > 0 else bid, "sl": sl, "tp": tp,
                             "volume": volume, "time": self.bar["time"], "spread": self.spread}
        return t

    def close_all(self) -> list:
        out = []
        for t, p in list(self.positions.items()):
            profit = self._pnl(p, mark_price(p["dir"], self.bar, self.spread))
            self.balance += profit
            out.append((t, profit, self.bar["time"]))
            del self.positions[t]
        self.equity = self.balance
        return out
