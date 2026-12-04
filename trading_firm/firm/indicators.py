"""Causal indicators (each value only uses past bars, so no look-ahead)."""
from __future__ import annotations

import numpy as np
import pandas as pd

WARMUP_BARS = 210


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1.0 / n, adjust=False).mean()


def true_range(h, l, c):
    pc = c.shift(1)
    return pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    gain = wilder(d.clip(lower=0), n)
    loss = wilder(-d.clip(upper=0), n)
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50.0)


def adx(h, l, c, n: int = 14) -> pd.Series:
    up = h.diff()
    dn = -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=h.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=h.index)
    atr_w = wilder(true_range(h, l, c), n).replace(0, np.nan)
    pdi = 100 * wilder(pdm, n) / atr_w
    mdi = 100 * wilder(mdm, n) / atr_w
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return wilder(dx.fillna(0), n)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    o, h, l, c = d["open"], d["high"], d["low"], d["close"]
    d["ema_fast"] = ema(c, 20)
    d["ema_slow"] = ema(c, 50)
    d["ema200"] = ema(c, 200)
    d["rsi"] = rsi(c, 14)
    d["atr"] = wilder(true_range(h, l, c), 14)
    d["adx"] = adx(h, l, c, 14)
    macd = ema(c, 12) - ema(c, 26)
    d["macd_hist"] = macd - ema(macd, 9)
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    d["bb_mid"], d["bb_up"], d["bb_lo"] = mid, mid + 2 * sd, mid - 2 * sd
    d["don_hi"] = h.rolling(20).max().shift(1)
    d["don_lo"] = l.rolling(20).min().shift(1)
    atr_safe = d["atr"].replace(0, np.nan)
    d["atr_rank"] = d["atr"].rolling(200, min_periods=50).rank(pct=True)
    d["dist200"] = (c - d["ema200"]) / atr_safe
    d["body"] = (c - o) / atr_safe
    d["macd_atr"] = d["macd_hist"] / atr_safe
    return d
