"""Runs the firm in a background thread and keeps a live picture of it for the 3D dashboard.

Two ways to run:
  * MT5        - a real MetaTrader 5 account (JustMarkets demo or real), Windows only
  * simulation - a fake market replayed quickly, so you can watch the building work anywhere
"""
from __future__ import annotations

import json
import math
import shutil
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import pandas as pd

from .broker_backtest import BacktestBroker
from .company import Company, graduation, track_summary
from .data import synthetic
from .indicators import WARMUP_BARS, add_indicators
from .models import Context, SymbolSpec

SIM_SYMBOLS = {"EURUSD": (1.10, 11), "GBPUSD": (1.27, 23)}


def clean(x):
    """Make data JSON-safe (no inf/nan, timestamps as text)."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else round(x, 6)
    if isinstance(x, (pd.Timestamp,)):
        return str(x)
    return x


class Engine:
    def __init__(self, root=".", config="config.json"):
        self.root = Path(root)
        self.config_path = self.root / config
        self.lock = threading.RLock()
        self.events = deque(maxlen=500)
        self.seq = 0
        self.thread = None
        self.stop_evt = threading.Event()
        self.status = "stopped"      # stopped / connecting / running / error
        self.mode = None             # mt5 / simulation
        self.message = "متوقف"
        self.account = None
        self.account_name = ""
        self.positions = []
        self.sleep = self.stop_evt.wait   # tests replace this
        self.company = self._company("mt5", None)

    # ------------------------------------------------------------------ setup
    def cfg(self) -> dict:
        with open(self.config_path, encoding="utf-8") as f:
            return json.load(f)

    def brain_dir(self, mode: str, cfg: dict) -> Path:
        return self.root / (cfg["brain_dir"] if mode == "mt5" else "brain_sim")

    def _company(self, mode, broker, fresh=False) -> Company:
        cfg = self.cfg()
        brain = self.brain_dir(mode, cfg)
        if fresh:
            shutil.rmtree(brain, ignore_errors=True)
        co = Company(cfg, broker, brain, verbose=False)
        co.listeners.append(self._on_event)
        return co

    def _on_event(self, kind: str, data: dict) -> None:
        with self.lock:
            self.seq += 1
            self.events.append({"seq": self.seq, "kind": kind, "at": time.time(), "data": clean(data)})

    def log(self, msg: str, level: str = "info") -> None:
        self._on_event("system", {"level": level, "msg": msg})

    def _set(self, status, message, level="info"):
        self.status, self.message = status, message
        self.log(message, level)

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    # ------------------------------------------------------------------ control
    def start_mt5(self, account: dict) -> None:
        if self.busy:
            raise RuntimeError("الشركة شغالة. وقّفها أول.")
        self.stop_evt.clear()
        self.mode, self.account_name = "mt5", account.get("name", "")
        self._set("connecting", f"جاري الاتصال بـ MT5 ({account.get('server', '')})...")
        self.thread = threading.Thread(target=self._guard, args=(self._run_mt5, account), daemon=True)
        self.thread.start()

    def start_sim(self, speed: float = 3.0, fresh: bool = False) -> None:
        if self.busy:
            raise RuntimeError("الشركة شغالة. وقّفها أول.")
        self.stop_evt.clear()
        self.mode, self.account_name = "simulation", "محاكاة"
        self._set("connecting", "تجهيز سوق المحاكاة...")
        self.thread = threading.Thread(target=self._guard, args=(self._run_sim, max(0.2, float(speed)), fresh),
                                       daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=15)
        with self.lock:
            if self.status != "error":
                self._set("stopped", "متوقف. الصفقات المفتوحة بـ MT5 تبقى محمية بالستوب والهدف.")

    def _guard(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:  # show the problem in the dashboard instead of dying silently
            traceback.print_exc()
            with self.lock:
                self._set("error", f"خطأ: {e}", "error")

    # ------------------------------------------------------------------ MT5
    def _run_mt5(self, account: dict) -> None:
        from .broker_mt5 import MT5Broker  # imported here so the dashboard works without MT5

        cfg = self.cfg()
        broker = MT5Broker(cfg)
        broker.connect(account)
        try:
            acct = broker.account()
            mode = "demo" if acct["mode"] in ("demo", "contest") else "real"
            with self.lock:
                self.company = self._company("mt5", broker)
                self.account = {**acct, "mode": mode, "name": self.account_name}
            co = self.company
            if account.get("kind") == "demo" and mode == "real":
                raise RuntimeError("انتبه: سجلت هذا الحساب كـ ديمو بس هو حساب حقيقي! وقفت حتى أحمي فلوسك.")
            if mode == "real":
                ok, checks = graduation(cfg, co.track.get("demo", []))
                if not cfg.get("allow_real_money"):
                    raise RuntimeError("هذا حساب حقيقي و allow_real_money = false بملف config.json. "
                                       "غيّره بنفسك لـ true إذا متأكد.")
                if not ok:
                    raise RuntimeError("الشركة بعدها ما نجحت بامتحان الديمو، فما راح تتداول بفلوس حقيقية. "
                                       + " | ".join(t for p, t in checks if not p))
                self.log("!!! وضع الأموال الحقيقية - الشركة نجحت بامتحان الديمو !!!", "warn")
            symbols = cfg["symbols"]
            specs = {s: broker.spec(s) for s in symbols}
            with self.lock:
                self._set("running", f"شغالة على {acct['server']} - {', '.join(symbols)} ({cfg['timeframe']})")
            started = set()
            while not self.stop_evt.is_set():
                try:
                    self._mt5_step(cfg, broker, co, specs, started, mode)
                except Exception as e:
                    traceback.print_exc()
                    self.log(f"مشكلة مؤقتة: {e}", "warn")
                self.sleep(cfg["poll_seconds"])
        finally:
            broker.shutdown()

    def _mt5_step(self, cfg, broker, co, specs, started, mode):
        with self.lock:
            for ticket, profit, when in broker.closed_trades(co.open_tickets()):
                co.on_real_close(ticket, profit, when)
        for sym, spec in specs.items():
            df = broker.bars(sym, cfg["timeframe"], cfg["bars_history"])
            if len(df) < WARMUP_BARS + 5:
                continue
            last_t = df["time"].iloc[-1]
            seen = co.last_bar.get(sym)
            if seen is not None and pd.Timestamp(seen) >= last_t:
                continue
            rows = add_indicators(df).to_dict("records")
            with self.lock:
                for r in rows:
                    if seen is None or r["time"] > pd.Timestamp(seen):
                        co.update_shadows(sym, r)
                co.last_bar[sym] = str(last_t)
                if sym not in started:
                    started.add(sym)
                    co.save()
                    continue
                acct = broker.account()
                pos = broker.my_positions()
                bid, ask = broker.quote(sym)
                ctx = Context(sym, last_t, rows[-1], rows[-2], bid, ask, spec, acct["balance"], acct["equity"],
                              len(pos), sum(p.symbol == sym for p in pos), mode)
                co.decide(ctx)
        acct = broker.account()
        pos = broker.my_positions()
        with self.lock:
            self.account = {**acct, "mode": mode, "name": self.account_name}
            self.positions = [{"ticket": p.identifier, "symbol": p.symbol, "side": "BUY" if p.type == 0 else "SELL",
                               "volume": p.volume, "entry": p.price_open, "sl": p.sl, "tp": p.tp,
                               "profit": p.profit} for p in pos]

    # ------------------------------------------------------------------ simulation
    def _run_sim(self, speed: float, fresh: bool) -> None:
        cfg = self.cfg()
        b = cfg["backtest"]
        spec = SymbolSpec(point=b["point"], tick_size=b["tick_size"], tick_value=b["tick_value"],
                          volume_min=b["volume_min"], volume_max=b["volume_max"], volume_step=b["volume_step"])
        broker = BacktestBroker(spec, b["initial_balance"])
        with self.lock:
            self.company = self._company("simulation", broker, fresh=fresh)
        co = self.company
        data = {}
        for sym, (price, seed) in SIM_SYMBOLS.items():
            seed += int(time.time()) % 1000
            data[sym] = add_indicators(synthetic(n=12000, seed=seed, start_price=price)).to_dict("records")
        n = min(len(r) for r in data.values())
        with self.lock:
            self._set("running", f"محاكاة: {', '.join(SIM_SYMBOLS)} - {speed:g} شمعة بالثانية")
        for i in range(WARMUP_BARS, n):
            if self.stop_evt.is_set():
                break
            with self.lock:
                for sym, rows in data.items():
                    row = rows[i]
                    shifted = row
                    spread = b["spread_points"] * spec.point
                    for ticket, profit, when in broker.set_bar(shifted, spread, sym):
                        co.on_real_close(ticket, profit, when)
                    co.update_shadows(sym, shifted)
                    bid, ask = broker.quote(sym)
                    ctx = Context(sym, shifted["time"], shifted, rows[i - 1], bid, ask, spec, broker.balance,
                                  broker.equity, broker.count(), broker.count(sym), "simulation")
                    co.decide(ctx)
                self.account = {"login": "SIM", "server": "Simulation", "currency": "USD", "mode": "simulation",
                                "balance": broker.balance, "equity": broker.equity, "leverage": 500,
                                "name": "محاكاة", "bar_time": str(shifted["time"])}
                self.positions = broker.position_list()
            self.sleep(1.0 / speed)
        else:
            with self.lock:
                self._set("stopped", "خلصت بيانات المحاكاة.")

    def test_account(self, account: dict) -> dict:
        """Connect to MT5 with these details, read the account, disconnect."""
        if self.busy and self.mode == "mt5":
            raise RuntimeError("وقّف الشركة أول، بعدين اختبر حساب ثاني.")
        from .broker_mt5 import MT5Broker
        broker = MT5Broker(self.cfg())
        broker.connect(account)
        try:
            acct = broker.account()
            missing = []
            for s in self.cfg()["symbols"]:
                try:
                    broker.spec(s)
                except ValueError:
                    missing.append(s)
        finally:
            broker.shutdown()
        real_mode = "demo" if acct["mode"] in ("demo", "contest") else "real"
        return clean({**acct, "mode": real_mode, "kind_matches": real_mode == account.get("kind", real_mode),
                      "missing_symbols": missing})

    # ------------------------------------------------------------------ view
    def snapshot(self, since: int = 0) -> dict:
        with self.lock:
            co = self.company
            cfg = co.cfg
            symbols = sorted({s for m in co.makers for s in m.state.get("perf", {})}) or cfg["symbols"]
            floors = {"makers": [], "reviewers": [], "leadership": []}
            for m in co.makers:
                floors["makers"].append({**self._agent(m), "trust": {s: m.weight(s) for s in symbols}})
            for r in co.reviewers:
                floors["reviewers"].append({**self._agent(r), "start": r.init, "min": r.lo, "max": r.hi,
                                            "limits": {s: r.limit(s) for s in symbols}})
            for ld in co.leaders:
                d = self._agent(ld)
                if ld.name == "RiskOfficer":
                    d.update(size=ld.state["mult"], pause_until=ld.state.get("pause_until", ""),
                             losing_streak=ld.state.get("consec_losses", 0))
                elif ld.name == "SessionManager":
                    need = cfg["leadership"]["session_min_samples"]
                    d["blocked_hours"] = {s: sorted(int(h) for h, (n_, t) in hrs.items() if n_ >= need and t / n_ < 0)
                                          for s, hrs in ld.state.get("hours", {}).items()}
                elif ld.name == "ExperienceDirector":
                    d["memory"] = {s: len(v) for s, v in ld.state.get("mem", {}).items()}
                    d["memory_needed"] = cfg["leadership"]["experience_min_memory"]
                floors["leadership"].append(d)
            ok, checks = graduation(cfg, co.track.get("demo", []))
            return clean({
                "engine": {"status": self.status, "mode": self.mode, "message": self.message,
                           "timeframe": cfg["timeframe"], "symbols": cfg["symbols"],
                           "allow_real_money": cfg.get("allow_real_money", False)},
                "account": self.account,
                "positions": self.positions,
                "ceo": co.ceo_stats,
                "floors": floors,
                "track": {m: track_summary(r) for m, r in co.track.items()},
                "graduation": {"ok": ok, "checks": [{"ok": p, "text": t} for p, t in checks],
                               "need": cfg["graduation"]},
                "events": [e for e in self.events if e["seq"] > since],
                "seq": self.seq,
            })

    @staticmethod
    def _agent(a) -> dict:  # noqa: D401
        return {"name": a.name, "right": a.stats["right"], "wrong": a.stats["wrong"], "accuracy": a.accuracy}
