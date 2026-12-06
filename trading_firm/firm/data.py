"""Loading historical bars for backtests."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .models import SymbolSpec


def load_csv(path: str) -> pd.DataFrame:
    """Reads an MT5 'Export Bars' file (<DATE> <TIME> <OPEN>...) or a plain time,open,high,low,close csv."""
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        head = f.readline()
    sep = "\t" if "\t" in head else ("," if "," in head else ";")
    df = pd.read_csv(path, sep=sep)
    df.columns = [c.strip("<>").strip().lower() for c in df.columns]
    if "date" in df.columns and "time" in df.columns:
        df["time"] = pd.to_datetime(df["date"].astype(str) + " " + df["time"].astype(str).str.strip(),
                                    format="mixed", dayfirst=False)
    else:
        df["time"] = pd.to_datetime(df["time"] if "time" in df.columns else df[df.columns[0]])
    keep = ["time", "open", "high", "low", "close"] + (["spread"] if "spread" in df.columns else [])
    return df[keep].sort_values("time").reset_index(drop=True)


TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")


def bundled_history(folder) -> list:
    """Real market files in data/ and its subfolders: named SYMBOL_TIMEFRAME....csv (e.g. EURUSD_H1_2017-2018.csv,
    data/dukascopy/XAUUSD_H1_2024.csv). Drop more MT5 'Export Bars' files there and the firm trains on them too."""
    out = []
    for f in sorted(Path(folder).rglob("*.csv")):
        parts = f.stem.upper().split("_")
        if len(parts) >= 2 and parts[1] in TIMEFRAMES:
            out.append((parts[0], parts[1], f))
    return out


def guess_spec(symbol: str, price: float, b: dict) -> SymbolSpec:
    """Contract details for a symbol when no broker is connected (a standard 1-lot contract in USD)."""
    sym = symbol.upper()
    if sym.startswith("XAU"):
        return SymbolSpec(point=0.01, tick_size=0.01, tick_value=1.0, digits=2)
    if sym.startswith("XAG"):
        return SymbolSpec(point=0.001, tick_size=0.001, tick_value=5.0, digits=3)
    if sym.endswith("JPY"):
        return SymbolSpec(point=0.001, tick_size=0.001, tick_value=0.67, digits=3)
    if price > 100:  # indices / crypto style quotes
        return SymbolSpec(point=0.01, tick_size=0.01, tick_value=0.01, digits=2)
    return SymbolSpec(point=b["point"], tick_size=b["tick_size"], tick_value=b["tick_value"],
                      volume_min=b["volume_min"], volume_max=b["volume_max"], volume_step=b["volume_step"])


def synthetic(n: int = 20000, seed: int = 7, start_price: float = 1.10) -> pd.DataFrame:
    """Random market with alternating trending/ranging regimes - only for testing the code."""
    rng = np.random.default_rng(seed)
    drift = np.zeros(n)
    i = 0
    while i < n:
        length = rng.integers(150, 900)
        drift[i:i + length] = rng.choice([-1, 0, 0, 1]) * rng.uniform(0.00002, 0.00008)
        i += length
    vol = 0.0006 * (1 + 0.5 * np.sin(np.arange(n) / 96 * 2 * np.pi)) * rng.uniform(0.7, 1.3, n)
    close = start_price + np.cumsum(drift + rng.standard_normal(n) * vol * 0.5)
    open_ = np.r_[close[0], close[:-1]]
    wick = np.abs(rng.standard_normal((2, n))) * vol * 0.4
    high = np.maximum(open_, close) + wick[0]
    low = np.minimum(open_, close) - wick[1]
    time = pd.date_range("2024-01-01", periods=n, freq="15min")
    df = pd.DataFrame({"time": time, "open": open_, "high": high, "low": low, "close": close})
    return df[df["time"].dt.dayofweek < 5].reset_index(drop=True)
