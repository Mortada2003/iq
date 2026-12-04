"""Shared SL/TP simulation for the backtest broker and for shadow (paper) trades.

Bars are BID prices. Buys open at ask and close at bid; sells open at bid and close at ask.
If SL and TP are both touched in one bar we assume SL first (conservative).
"""
from __future__ import annotations

from typing import Optional


def check_exit(direction: int, sl: float, tp: float, bar: dict, spread: float) -> Optional[float]:
    o, h, l = bar["open"], bar["high"], bar["low"]
    if direction > 0:
        if o <= sl:
            return o
        if l <= sl:
            return sl
        if o >= tp:
            return o
        if h >= tp:
            return tp
    else:
        ao, ah, al = o + spread, h + spread, l + spread
        if ao >= sl:
            return ao
        if ah >= sl:
            return sl
        if ao <= tp:
            return ao
        if al <= tp:
            return tp
    return None


def mark_price(direction: int, bar: dict, spread: float) -> float:
    """Price at which a position would close at this bar's close."""
    return bar["close"] if direction > 0 else bar["close"] + spread
