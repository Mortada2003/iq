"""Paper trading: the REAL live market from MT5 (prices, closed bars, spreads), but virtual money.

Orders never reach the broker. A virtual position opens at the live bid/ask and closes when a
later closed MT5 bar touches its stop or target - the same rule the firm uses everywhere else.
The firm runs exactly the same algorithm as on a real account; only the money is pretend.
"""
from __future__ import annotations

from types import SimpleNamespace as NS

from .broker_backtest import BacktestBroker
from .exits import mark_price


class PaperBroker(BacktestBroker):
    def __init__(self, live, balance: float):
        super().__init__(None, float(balance))  # symbol specs are filled in by the engine (self.specs)
        self.live = live
        self.fed = {}      # symbol -> time of the last closed bar given to the virtual book
        self.closed = []   # virtual closes waiting to be reported
        self.next_ticket = 900_000_001  # never collides with tickets of other brokers

    def connect(self, account=None):
        self.live.connect(account)

    def shutdown(self):
        self.live.shutdown()

    def account(self) -> dict:
        a = self.live.account()
        return {**a, "balance": round(self.balance, 2), "equity": round(self.equity, 2), "mode": "paper",
                "broker_mode": a["mode"]}

    def bars(self, symbol, timeframe, count):
        df = self.live.bars(symbol, timeframe, count)
        if len(df):
            last = self.fed.get(symbol)
            new = df.iloc[-1:] if last is None else df[df["time"] > last]
            bid, ask = self.live.quote(symbol)
            for bar in new.to_dict("records"):
                self.closed += self.set_bar(bar, max(ask - bid, 0.0), symbol)
            self.fed[symbol] = df["time"].iloc[-1]
        return df

    def quote(self, symbol=None):
        return self.live.quote(symbol)

    def my_positions(self):
        out = []
        for t, p in self.positions.items():
            bar, spread = self.last[p["symbol"]]
            out.append(NS(identifier=t, symbol=p["symbol"], type=0 if p["dir"] > 0 else 1, volume=p["volume"],
                          price_open=p["entry"], sl=p["sl"], tp=p["tp"],
                          profit=round(self._pnl(p, mark_price(p["dir"], bar, spread)), 2)))
        return out

    def closed_trades(self, tickets):
        out, self.closed = self.closed, []
        return out
