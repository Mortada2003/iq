"""Test the firm on history.  Examples:
    python run_backtest.py --synthetic
    python run_backtest.py --csv EURUSD_M15.csv --symbol EURUSD
    python run_backtest.py --mt5 EURUSD --bars 30000          (Windows, MT5 open)
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
import sys

from firm.broker_backtest import BacktestBroker
from firm.company import Company, track_summary
from firm.data import load_csv, synthetic
from firm.indicators import WARMUP_BARS, add_indicators
from firm.models import Context, SymbolSpec
from firm.report import fmt_summary, print_report


def main(argv=None):
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv")
    src.add_argument("--synthetic", action="store_true")
    src.add_argument("--mt5", metavar="SYMBOL")
    ap.add_argument("--symbol", default="EURUSD")
    ap.add_argument("--bars", type=int, default=30000)
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--brain", default="brain_backtest")
    ap.add_argument("--fresh", action="store_true", help="forget everything learned before")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with open(a.config, encoding="utf-8") as f:
        cfg = json.load(f)
    b = cfg["backtest"]
    spec = SymbolSpec(point=b["point"], tick_size=b["tick_size"], tick_value=b["tick_value"],
                      volume_min=b["volume_min"], volume_max=b["volume_max"], volume_step=b["volume_step"])
    symbol = a.symbol
    if a.mt5:
        from firm.broker_mt5 import MT5Broker
        mt = MT5Broker(cfg)
        mt.connect()
        symbol = a.mt5
        spec = mt.spec(symbol)
        df = mt.bars(symbol, cfg["timeframe"], a.bars)
        mt.shutdown()
    elif a.csv:
        df = load_csv(a.csv)
    else:
        df = synthetic()

    if a.fresh:
        shutil.rmtree(a.brain, ignore_errors=True)
    broker = BacktestBroker(spec, b["initial_balance"])
    co = Company(cfg, broker, a.brain, verbose=a.verbose)
    co.risk_officer.use_account(f"backtest:{time.time()}")
    ind = add_indicators(df)
    rows = ind.to_dict("records")
    print(f"Backtesting {symbol}: {len(rows)} bars {rows[0]['time']} -> {rows[-1]['time']}")

    for i in range(WARMUP_BARS, len(rows)):
        row = rows[i]
        pts = row.get("spread") or b["spread_points"]
        spread = pts * spec.point
        for ticket, profit, when in broker.set_bar(row, spread, symbol):
            co.on_real_close(ticket, profit, when)
        co.update_shadows(symbol, row)
        bid, ask = broker.quote(symbol)
        open_n = len(broker.positions)
        ctx = Context(symbol, row["time"], row, rows[i - 1], bid, ask, spec, broker.balance, broker.equity,
                      open_n, open_n, "backtest")
        co.decide(ctx)
    for ticket, profit, when in broker.close_all():
        co.on_real_close(ticket, profit, when)

    recs = co.track.get("backtest", [])
    half = len(recs) // 2
    print(f"\nStart balance {b['initial_balance']:.2f} -> end balance {broker.balance:.2f}")
    print("All trades:       " + fmt_summary(track_summary(recs)))
    print("First half:       " + fmt_summary(track_summary(recs[:half])))
    print("Second half:      " + fmt_summary(track_summary(recs[half:])))
    print_report(co, [symbol])
    return co, broker


if __name__ == "__main__":
    main()
