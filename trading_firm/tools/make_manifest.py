"""Builds data/manifest.json: the list of real-price files the phone app trains on, one chunk per year.

    python tools/make_manifest.py                      # every file in data/
    python tools/make_manifest.py --only binance       # data/*.csv plus one subfolder

learn_from is the first bar the firm can learn from: a symbol's first file needs WARMUP bars for its
indicators, later files get the previous year's last bars instead.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from firm.data import bundled_history, load_csv  # noqa: E402

WARMUP = 210
SOURCES = {"binance": "Binance", "dukascopy": "Dukascopy"}

ap = argparse.ArgumentParser()
ap.add_argument("--only", help="use only this subfolder of data/ (plus the files directly in data/)")
a = ap.parse_args()

files = []
for sym, tf, path in bundled_history(ROOT / "data"):
    folder = path.parent.name if path.parent != ROOT / "data" else ""
    if a.only and folder not in ("", a.only):
        continue
    df = load_csv(path)
    files.append({"symbol": sym, "tf": tf, "url": path.relative_to(ROOT).as_posix(), "bars": len(df),
                  "source": SOURCES.get(folder, "backtesting.py"),
                  "from": f"{df['time'].iloc[0]:%Y-%m-%d %H:%M:%S}", "to": f"{df['time'].iloc[-1]:%Y-%m-%d %H:%M:%S}"})
files.sort(key=lambda f: (f["from"], f["symbol"]))
first = set()
for f in files:
    f["chunk"] = f["from"][:4]
    if f["symbol"] in first:
        f["learn_from"] = f["from"]
    else:
        first.add(f["symbol"])
        f["learn_from"] = f"{load_csv(ROOT / f['url'])['time'].iloc[WARMUP]:%Y-%m-%d %H:%M:%S}"
(ROOT / "data" / "manifest.json").write_text(json.dumps(files, indent=1) + "\n")
print(f"{len(files)} files, {sum(f['bars'] for f in files)} bars")
