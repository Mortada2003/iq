"""Simulated broker for backtests and the 3D simulation mode (supports several symbols)."""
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
        self.last = {}        # symbol -> (bar, spread)
        self.current = None   # symbol of the latest set_bar call
        self.specs = {}       # symbol -> SymbolSpec when symbols differ (gold vs EURUSD)

    @property
    def bar(self):
        return self.last[self.current][0]

    def set_bar(self, bar: dict, spread: float, symbol: str = "") -> list:
        """Advance `symbol` to a new closed bar. Returns closed trades [(ticket, profit, time)]."""
        self.last[symbol] = (bar, spread)
        self.current = symbol
        closed = []
        for t, p in list(self.positions.items()):
            if p["symbol"] != symbol or bar["time"] <= p["time"]:
                continue
            px = check_exit(p["dir"], p["sl"], p["tp"], bar, p["spread"])
            if px is not None:
                profit = self._pnl(p, px)
                self.balance += profit
                del self.positions[t]
                closed.append((t, profit, bar["time"]))
        self._mark()
        return closed

    def _mark(self):
        floating = 0.0
        for p in self.positions.values():
            bar, spread = self.last[p["symbol"]]
            floating += self._pnl(p, mark_price(p["dir"], bar, spread))
        self.equity = self.balance + floating

    def _pnl(self, p, px):
        sp = self.specs.get(p["symbol"], self.spec)
        return p["dir"] * (px - p["entry"]) / sp.tick_size * sp.tick_value * p["volume"]

    def quote(self, symbol: str = None):
        bar, spread = self.last[symbol if symbol is not None else self.current]
        return bar["close"], bar["close"] + spread

    def count(self, symbol: str = None) -> int:
        return sum(1 for p in self.positions.values() if symbol is None or p["symbol"] == symbol)

    def open_position(self, symbol, direction, volume, sl, tp, comment=""):
        bid, ask = self.quote(symbol)
        bar, spread = self.last[symbol]
        t = self.next_ticket
        self.next_ticket += 1
        self.positions[t] = {"symbol": symbol, "dir": direction, "entry": ask if direction > 0 else bid,
                             "sl": sl, "tp": tp, "volume": volume, "time": bar["time"], "spread": spread}
        return t

    def position_list(self) -> list:
        out = []
        for t, p in self.positions.items():
            bar, spread = self.last[p["symbol"]]
            out.append({"ticket": t, "symbol": p["symbol"], "side": "BUY" if p["dir"] > 0 else "SELL",
                        "volume": p["volume"], "entry": p["entry"], "sl": p["sl"], "tp": p["tp"],
                        "profit": round(self._pnl(p, mark_price(p["dir"], bar, spread)), 2)})
        return out

    def close_all(self) -> list:
        out = []
        for t, p in list(self.positions.items()):
            bar, spread = self.last[p["symbol"]]
            profit = self._pnl(p, mark_price(p["dir"], bar, spread))
            self.balance += profit
            out.append((t, profit, bar["time"]))
            del self.positions[t]
        self.equity = self.balance
        return out
