"""Run the firm on a live MT5 account (JustMarkets demo first!).

1. Open MetaTrader 5, log in to your JustMarkets DEMO account, enable "Algo Trading".
2. python run_live.py
The firm keeps everything it learns in the brain/ folder. When you later log the same
MT5 terminal into a REAL account, the same brain is used - but only if it passed the
graduation exam on demo and "allow_real_money" is true in config.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback

import pandas as pd

from firm.broker_mt5 import MT5Broker
from firm.company import Company, exam_records, graduation
from firm.indicators import WARMUP_BARS, add_indicators
from firm.models import Context
from firm.report import print_report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with open(a.config, encoding="utf-8") as f:
        cfg = json.load(f)

    broker = MT5Broker(cfg)
    broker.connect()
    acct = broker.account()
    mode = "demo" if acct["mode"] in ("demo", "contest") else "real"
    print(f"Connected: account {acct['login']} on {acct['server']} ({mode.upper()}), "
          f"balance {acct['balance']:.2f} {acct['currency']}, leverage 1:{acct['leverage']}")

    co = Company(cfg, broker, cfg["brain_dir"])
    if mode == "real":
        ok, checks = graduation(cfg, exam_records(co.track))
        for passed, text in checks:
            print(f"  [{'x' if passed else ' '}] {text}")
        if not cfg.get("allow_real_money"):
            raise SystemExit("REAL account detected but allow_real_money is false in config.json. Stopping.")
        if not ok:
            raise SystemExit("REAL account detected but the firm has not passed its demo exam yet. Stopping.")
        print("!!! REAL MONEY MODE - the firm passed its demo exam. Trading for real. !!!")
    co.risk_officer.use_account(f"{mode}:{acct['login']}")

    symbols = cfg["symbols"]
    specs = {s: broker.spec(s) for s in symbols}
    started = set()
    print(f"Watching {', '.join(symbols)} on {cfg['timeframe']}. Press Ctrl+C to stop.\n")
    try:
        while True:
            try:
                for ticket, profit, when in broker.closed_trades(co.open_tickets()):
                    co.on_real_close(ticket, profit, when)
                for sym in symbols:
                    df = broker.bars(sym, cfg["timeframe"], cfg["bars_history"])
                    if len(df) < WARMUP_BARS + 5:
                        continue
                    last_t = df["time"].iloc[-1]
                    seen = co.last_bar.get(sym)
                    if seen is not None and pd.Timestamp(seen) >= last_t:
                        continue
                    rows = add_indicators(df).to_dict("records")
                    for r in rows:  # replay new bars for paper trades (also bars missed while offline)
                        if seen is None or r["time"] > pd.Timestamp(seen):
                            co.update_shadows(sym, r)
                    co.last_bar[sym] = str(last_t)
                    if sym not in started:  # first look after start: wait for a fresh bar
                        started.add(sym)
                        co.save()
                        continue
                    acct = broker.account()
                    pos = broker.my_positions()
                    bid, ask = broker.quote(sym)
                    ctx = Context(sym, last_t, rows[-1], rows[-2], bid, ask, specs[sym], acct["balance"],
                                  acct["equity"], len(pos), sum(p.symbol == sym for p in pos), mode)
                    co.decide(ctx)
            except Exception:
                traceback.print_exc()
            time.sleep(cfg["poll_seconds"])
    except KeyboardInterrupt:
        print("\nStopping... (open trades keep their SL/TP inside MT5)")
    finally:
        co.save()
        print_report(co, symbols)
        broker.shutdown()


if __name__ == "__main__":
    main()
