"""Download real hourly prices from Binance's public market data for training (no account or key needed).

    python tools/fetch_binance.py

EURUSD comes from Binance's EUR/USDT market and gold (XAUUSD) from PAXG/USDT (one PAXG token is backed by one
troy ounce of gold): they follow the euro and gold prices closely, but they are crypto-exchange markets, not forex.
Bars from the forex weekend (Friday 21:00 to Sunday 21:00 UTC) are dropped, so the hours match a forex broker.

Writes data/binance/SYMBOL_H1_YEAR.csv (time,open,high,low,close,volume; UTC). Not committed to git.
Use tools/fetch_dukascopy.py for interbank forex prices when that feed is reachable.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://data-api.binance.vision/api/v3/klines?symbol={market}&interval=1h&limit=1000&startTime={start}"
MARKETS = {"EURUSD": ("EURUSDT", 5), "XAUUSD": ("PAXGUSDT", 2)}


def get(url: str):
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "trading-firm"}), timeout=60) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"could not download {url}")


def forex_open(t: dt.datetime) -> bool:
    wd, h = t.weekday(), t.hour  # Monday = 0
    return not (wd == 5 or (wd == 4 and h >= 21) or (wd == 6 and h < 21))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="EURUSD,XAUUSD")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data" / "binance"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    end_ms = int(dt.datetime(now.year, now.month, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)  # full months only
    for sym in [s.strip().upper() for s in a.symbols.split(",") if s.strip()]:
        market, digits = MARKETS[sym]
        years: dict[int, list] = {}
        start = 0
        while True:
            rows = get(API.format(market=market, start=start))
            if not rows:
                break
            for k in rows:
                if k[0] >= end_ms:
                    break
                t = dt.datetime.fromtimestamp(k[0] / 1000, dt.timezone.utc)
                o, h, lo, c, v = (float(x) for x in k[1:6])
                if forex_open(t) and v > 0:
                    years.setdefault(t.year, []).append((t, o, h, lo, c, v))
            start = rows[-1][0] + 3_600_000
            if len(rows) < 1000 or start >= end_ms:
                break
            time.sleep(0.3)
        for y, rows in sorted(years.items()):
            path = out / f"{sym}_H1_{y}.csv"
            with path.open("w", newline="") as f:
                f.write("time,open,high,low,close,volume\n")
                for t, o, h, lo, c, v in rows:
                    f.write(f"{t:%Y-%m-%d %H:%M:%S},{o:.{digits}f},{h:.{digits}f},{lo:.{digits}f},{c:.{digits}f},{v:.2f}\n")
            print(f"{path.name}: {len(rows)} bars {rows[0][0]:%Y-%m-%d} -> {rows[-1][0]:%Y-%m-%d} ({market})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
