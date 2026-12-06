"""Download real hourly prices (EURUSD, XAUUSD) from Dukascopy's public datafeed for training.

    python tools/fetch_dukascopy.py                 # 2018 .. last full month
    python tools/fetch_dukascopy.py --from 2022 --symbols EURUSD

Writes data/dukascopy/SYMBOL_H1_YEAR.csv (time,open,high,low,close,volume; UTC, bid prices).
The training engines pick these files up by themselves. Market hours only: the flat zero-volume
bars Dukascopy stores for weekends and holidays are dropped.

The data belongs to Dukascopy Bank SA and is for your own use: these files are not committed to git.
"""
from __future__ import annotations

import argparse
import datetime as dt
import lzma
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://datafeed.dukascopy.com/datafeed/{sym}/{y}/{m:02d}/BID_candles_hour_1.bi5"
SCALE = {"EURUSD": 1e5, "GBPUSD": 1e5, "USDJPY": 1e3, "XAUUSD": 1e3}
DIGITS = {"EURUSD": 5, "GBPUSD": 5, "USDJPY": 3, "XAUUSD": 3}


def get(url: str) -> bytes:
    for attempt in range(15):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "trading-firm"}), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return b""
            wait = 10 * (attempt + 1) if e.code == 429 else 5 * (attempt + 1)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            wait = 5 * (attempt + 1)
        time.sleep(wait)
    raise RuntimeError(f"could not download {url}")


def month(sym: str, y: int, m: int) -> list[tuple]:
    raw = get(URL.format(sym=sym, y=y, m=m - 1))  # Dukascopy months start at 0
    if not raw:
        return []
    data = lzma.decompress(raw)
    start = dt.datetime(y, m, 1, tzinfo=dt.timezone.utc)
    k, out = SCALE[sym], []
    for i in range(0, len(data) - 23, 24):
        t, o, c, lo, hi, v = struct.unpack(">5if", data[i:i + 24])
        if v <= 0 and o == c == lo == hi:
            continue  # market closed
        out.append((start + dt.timedelta(seconds=t), o / k, hi / k, lo / k, c / k, v))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="first", type=int, default=2018)
    ap.add_argument("--symbols", default="EURUSD,XAUUSD")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data" / "dukascopy"))
    ap.add_argument("--pause", type=float, default=2.5, help="seconds between requests (the feed rate-limits)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    today = dt.datetime.now(dt.timezone.utc)
    last_full = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    for sym in [s.strip().upper() for s in a.symbols.split(",") if s.strip()]:
        if sym not in SCALE:
            print(f"skip {sym}: unknown price scale", file=sys.stderr)
            continue
        for y in range(a.first, last_full[0] + 1):
            path = out / f"{sym}_H1_{y}.csv"
            full_year = y < last_full[0] or last_full[1] == 12
            if path.exists() and full_year:
                print(f"{path.name}: already here")
                continue
            rows = []
            for m in range(1, 13):
                if (y, m) > last_full:
                    break
                got = month(sym, y, m)
                rows += got
                print(f"  {sym} {y}-{m:02d}: {len(got)} bars", flush=True)
                time.sleep(a.pause)
            if not rows:
                continue
            d = DIGITS[sym]
            with path.open("w", newline="") as f:
                f.write("time,open,high,low,close,volume\n")
                for t, o, h, lo, c, v in rows:
                    f.write(f"{t:%Y-%m-%d %H:%M:%S},{o:.{d}f},{h:.{d}f},{lo:.{d}f},{c:.{d}f},{v:.2f}\n")
            print(f"{path.name}: {len(rows)} bars {rows[0][0]:%Y-%m-%d} -> {rows[-1][0]:%Y-%m-%d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
