"""Connection to a MetaTrader 5 terminal (JustMarkets or any MT5 broker). Windows only."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pandas as pd

from .models import SymbolSpec

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover
    mt5 = None

TF = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "M30": "TIMEFRAME_M30",
      "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1"}
MODES = {0: "demo", 1: "contest", 2: "real"}


class MT5Broker:
    def __init__(self, cfg: dict):
        if mt5 is None:
            raise ImportError("MetaTrader5 package missing. It works on Windows only:  pip install MetaTrader5")
        self.cfg = cfg
        self.magic = cfg["magic"]
        self.names = {}       # firm's symbol -> this account's name for it (real JustMarkets: EURUSD -> EURUSD.m)

    def connect(self, account: dict = None) -> None:
        """account: {"login", "password", "server", "path"} - empty fields use the open terminal."""
        c = account or self.cfg.get("mt5", {})
        kw = {}
        if c.get("path"):
            kw["path"] = c["path"]
        if c.get("login"):
            kw.update(login=int(c["login"]), password=c.get("password", ""), server=c.get("server", ""))
        if not mt5.initialize(**kw):
            raise ConnectionError(f"Could not connect to MT5: {mt5.last_error()}. "
                                  "Is MetaTrader 5 installed/open and are login, password and server correct?")

    def shutdown(self) -> None:
        mt5.shutdown()

    def account(self) -> dict:
        a = mt5.account_info()
        if a is None:
            raise RuntimeError(f"account_info failed: {mt5.last_error()}")
        return {"login": a.login, "server": a.server, "currency": a.currency, "balance": a.balance,
                "equity": a.equity, "mode": MODES.get(a.trade_mode, "real"), "leverage": a.leverage}

    def _sym(self, symbol: str) -> str:
        if symbol in self.names:
            return self.names[symbol]
        name = symbol if mt5.symbol_info(symbol) is not None else None
        if name is None:
            from .brokers import pick_symbol
            name = pick_symbol(symbol, [x.name for x in (mt5.symbols_get() or [])])
        if name is None or not mt5.symbol_select(name, True):
            raise ValueError(f"Symbol {symbol} not found. Check the exact name in Market Watch (e.g. EURUSD.m).")
        if name != symbol:
            print(f"  {symbol} = {name} on this account")
        self.names[symbol] = name
        return name

    def spec(self, symbol: str) -> SymbolSpec:
        s = mt5.symbol_info(self._sym(symbol))
        return SymbolSpec(point=s.point, tick_size=s.trade_tick_size, tick_value=s.trade_tick_value,
                          volume_min=s.volume_min, volume_max=s.volume_max, volume_step=s.volume_step,
                          stops_level=s.trade_stops_level, digits=s.digits)

    def bars(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        """Closed bars only (position 1 skips the bar that is still forming)."""
        rates = mt5.copy_rates_from_pos(self._sym(symbol), getattr(mt5, TF[timeframe]), 1, count)
        if rates is None or len(rates) == 0:
            return pd.DataFrame()
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return df

    def quote(self, symbol: str):
        t = mt5.symbol_info_tick(self._sym(symbol))
        return t.bid, t.ask

    def my_positions(self):
        back = {v: k for k, v in self.names.items()}
        out = []
        for p in mt5.positions_get() or []:
            if p.magic != self.magic:
                continue
            if p.symbol in back:   # show the firm its own symbol name
                p = NS(**{**p._asdict(), "symbol": back[p.symbol]})
            out.append(p)
        return out

    def open_position(self, symbol, direction, volume, sl, tp, comment=""):
        info = mt5.symbol_info(self._sym(symbol))
        bid, ask = self.quote(symbol)
        price = ask if direction > 0 else bid
        min_gap = (info.trade_stops_level + 1) * info.point
        if abs(price - sl) < min_gap or abs(tp - price) < min_gap:
            print(f"  ! stop too close for broker rules ({symbol})")
            return None
        req = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self._sym(symbol), "volume": float(volume),
            "type": mt5.ORDER_TYPE_BUY if direction > 0 else mt5.ORDER_TYPE_SELL,
            "price": price, "sl": round(sl, info.digits), "tp": round(tp, info.digits),
            "deviation": 20, "magic": self.magic, "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
        }
        for filling in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
            req["type_filling"] = filling
            res = mt5.order_send(req)
            if res is None:
                print(f"  ! order_send failed: {mt5.last_error()}")
                return None
            if res.retcode == mt5.TRADE_RETCODE_DONE:
                return self._position_id(symbol, comment, res.order)
            if res.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
                print(f"  ! order rejected: {res.retcode} {res.comment}")
                return None
        return None

    def _position_id(self, symbol, comment, fallback):
        for _ in range(5):
            for p in mt5.positions_get(symbol=self._sym(symbol)) or []:
                if p.magic == self.magic and p.comment and comment.startswith(p.comment[:20]):
                    return p.identifier
            time.sleep(0.3)
        return fallback

    def closed_trades(self, tickets: list) -> list:
        """For tracked positions that are no longer open: [(ticket, net_profit, close_time)]."""
        open_ids = {p.identifier for p in self.my_positions()}
        out = []
        for t in tickets:
            if t in open_ids:
                continue
            deals = mt5.history_deals_get(position=t)
            if not deals:
                continue
            outs = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
            if not outs:
                continue
            profit = sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0) for d in deals)
            out.append((t, profit, pd.to_datetime(max(d.time for d in outs), unit="s")))
        return out
