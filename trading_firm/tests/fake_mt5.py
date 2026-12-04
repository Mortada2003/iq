"""Minimal stand-in for the MetaTrader5 package, driven by synthetic bars (tests only)."""
from types import SimpleNamespace as NS

import numpy as np

from firm.data import synthetic
from firm.exits import check_exit

TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_M30 = 1, 5, 15, 30
TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1 = 16385, 16388, 16408
TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL, ORDER_TIME_GTC = 1, 0, 1, 0
ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
TRADE_RETCODE_DONE, TRADE_RETCODE_INVALID_FILL = 10009, 10030
DEAL_ENTRY_IN, DEAL_ENTRY_OUT, DEAL_ENTRY_OUT_BY = 0, 1, 3

SPREAD_PTS, POINT = 12, 0.00001
S = NS(trade_mode=0, cursor=600, positions={}, deals=[], next_id=1000, bars=None, balance=1000.0,
       supported_fill=ORDER_FILLING_IOC)


def reset(trade_mode=0, n=6000):
    df = synthetic(n=n, seed=3)
    df["spread"] = SPREAD_PTS
    S.bars = df.to_dict("records")
    S.trade_mode, S.cursor, S.positions, S.deals, S.balance = trade_mode, 600, {}, [], 1000.0


def initialize(**kw): return True
def shutdown(): return True
def last_error(): return (0, "ok")
def symbol_select(sym, on): return True


def account_info():
    return NS(login=123, server="JustMarkets-Demo", currency="USD", balance=S.balance, equity=S.balance,
              trade_mode=S.trade_mode, leverage=500)


def symbol_info(sym):
    return NS(point=POINT, trade_tick_size=POINT, trade_tick_value=1.0, volume_min=0.01, volume_max=100,
              volume_step=0.01, trade_stops_level=0, digits=5)


def _bar(i):
    return S.bars[i]


def symbol_info_tick(sym):
    c = _bar(S.cursor - 1)["close"]  # current price = last closed close
    return NS(bid=c, ask=c + SPREAD_PTS * POINT)


def copy_rates_from_pos(sym, tf, start, count):
    rows = S.bars[max(0, S.cursor - count):S.cursor]
    dt = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
          ("tick_volume", "i8"), ("spread", "i4"), ("real_volume", "i8")]
    return np.array([(int(r["time"].timestamp()), r["open"], r["high"], r["low"], r["close"], 1, r["spread"], 0)
                     for r in rows], dtype=dt)


def positions_get(symbol=None, ticket=None):
    return [p for p in S.positions.values() if symbol in (None, p.symbol)]


def order_send(req):
    if req["type_filling"] != S.supported_fill:
        return NS(retcode=TRADE_RETCODE_INVALID_FILL, comment="unsupported filling", order=0)
    S.next_id += 1
    d = 1 if req["type"] == ORDER_TYPE_BUY else -1
    S.positions[S.next_id] = NS(identifier=S.next_id, ticket=S.next_id, symbol=req["symbol"], magic=req["magic"],
                                comment=req["comment"], dir=d, price=req["price"], sl=req["sl"], tp=req["tp"],
                                volume=req["volume"], open_index=S.cursor)
    S.deals.append(NS(position_id=S.next_id, entry=DEAL_ENTRY_IN, profit=0.0, commission=-0.07, swap=0.0,
                      fee=0.0, time=int(_bar(S.cursor - 1)["time"].timestamp())))
    return NS(retcode=TRADE_RETCODE_DONE, comment="done", order=S.next_id)


def history_deals_get(position=None):
    return [d for d in S.deals if d.position_id == position]


def advance():
    """One more bar closes; positions hit SL/TP like on a real server."""
    bar = _bar(S.cursor)
    S.cursor += 1
    for pid, p in list(S.positions.items()):
        px = check_exit(p.dir, p.sl, p.tp, bar, SPREAD_PTS * POINT)
        if px is not None:
            profit = p.dir * (px - p.price) / POINT * 1.0 * p.volume
            S.balance += profit - 0.07
            S.deals.append(NS(position_id=pid, entry=DEAL_ENTRY_OUT, profit=profit, commission=0.0, swap=0.0,
                              fee=0.0, time=int(bar["time"].timestamp())))
            del S.positions[pid]
