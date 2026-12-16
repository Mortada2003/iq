"""Runs the firm in a background thread and keeps a live picture of it for the 3D dashboard.

Ways to run (the firm uses the same algorithm and the same brain in all of them):
  * training - replays REAL market history (from your MT5 account, or the files in data/)
               with a virtual balance you choose. Every bar is learned from only once.
  * paper    - the LIVE market from MT5, virtual money. Orders never reach the broker.
  * mt5      - a real MetaTrader 5 account: demo, or real money once you gave permission
               and an amount for the firm to trade with.
"""
from __future__ import annotations

import json
import math
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import pandas as pd

from .broker_backtest import BacktestBroker
from .company import Company, exam_records, graduation, track_summary
from .data import bundled_history, guess_spec, load_csv
from .indicators import WARMUP_BARS, add_indicators
from .knowledge import XP_PER_LEVEL
from .models import Context

MODE_NAMES = {"history": "تدريب على تاريخ السوق الحقيقي", "paper": "تداول ورقي على السوق الحقيقي",
              "mt5": "حساب MT5"}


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


def money(v, low=10, high=10_000_000) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError("اكتب المبلغ بالأرقام") from None
    if not (low <= v <= high):
        raise ValueError(f"المبلغ لازم يكون بين {low:g} و {high:,.0f}")
    return round(v, 2)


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
        self.mode = None             # history / paper / mt5
        self.real = False            # True only while trading a real-money account
        self.budget = None           # {"capital", "profit", "available"} while trading real money
        self.train_balance = None    # the virtual balance the current training/paper run started with
        self.message = "متوقف"
        self.account = None
        self.account_name = ""
        self.positions = []
        self.sleep = self.stop_evt.wait   # tests replace this
        self.company = self._company(None)

    # ------------------------------------------------------------------ setup
    def cfg(self) -> dict:
        with open(self.config_path, encoding="utf-8") as f:
            return json.load(f)

    def _company(self, broker, timeframe=None) -> Company:
        cfg = self.cfg()
        if timeframe:
            cfg["timeframe"] = timeframe
        co = Company(cfg, broker, self.root / cfg["brain_dir"], verbose=False)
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

    def exam(self):
        return graduation(self.company.cfg, exam_records(self.company.track))

    # ------------------------------------------------------------------ control
    def _launch(self, mode, name, msg, fn, *args):
        if self.busy:
            raise RuntimeError("الشركة شغالة. وقّفها أول.")
        self.stop_evt.clear()
        self.mode, self.account_name, self.real, self.budget = mode, name, False, None
        self._set("connecting", msg)
        self.thread = threading.Thread(target=self._guard, args=(fn, *args), daemon=True)
        self.thread.start()

    def start_training(self, balance=1000, speed=20.0, account: dict = None) -> None:
        """Train on real market history with a virtual balance. speed = bars per second (0 = as fast as possible)."""
        balance = money(balance)
        speed = max(0.0, float(speed or 0))
        src = f"تاريخ حسابك {account.get('name', '')}" if account else "بيانات السوق الحقيقية المحفوظة"
        self._launch("history", "تدريب", f"تجهيز التدريب على {src}...", self._run_history, balance, speed, account)
        self.train_balance = balance

    def start_paper(self, account: dict, balance=1000) -> None:
        balance = money(balance)
        self._launch("paper", account.get("name", ""), f"جاري الاتصال بـ MT5 للسوق المباشر ({account.get('server', '')})...",
                     self._run_live, account, balance)
        self.train_balance = balance

    def start_mt5(self, account: dict) -> None:
        self._launch("mt5", account.get("name", ""), f"جاري الاتصال بـ MT5 ({account.get('server', '')})...",
                     self._run_live, account, None)

    def stop(self) -> None:
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=15)
        with self.lock:
            if self.status != "error":
                self._set("stopped", "متوقف. الصفقات الحقيقية المفتوحة بـ MT5 تبقى محمية بالستوب والهدف."
                          if self.mode == "mt5" else "متوقف.")
            self.real = False

    def _guard(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:  # show the problem in the dashboard instead of dying silently
            traceback.print_exc()
            with self.lock:
                self._set("error", f"خطأ: {e}", "error")
                self.real = False

    # ------------------------------------------------------------------ live (MT5 / paper)
    def _check_real(self, account: dict, co: Company) -> dict:
        """Real money only with the owner's permission, within the amount they gave."""
        if not account.get("real_allowed"):
            raise RuntimeError("هذا حساب حقيقي وما عطيت الشركة إذن تتداول بيه. من تبويب الحسابات اضغط "
                               "«💰 إذن التداول بأموال حقيقية» وحدد المبلغ.")
        capital = float(account.get("capital") or 0)
        if capital <= 0:
            raise RuntimeError("حدد المبلغ اللي تتداول بيه الشركة على هذا الحساب.")
        ok, checks = self.exam()
        if not ok and not account.get("accept_unready"):
            raise RuntimeError("الشركة بعدها ما نجحت بامتحان الديمو/الورقي: "
                               + " | ".join(t for p, t in checks if not p))
        co.grant = account.get("grant_id", "")
        return self._budget(co, capital)

    def _budget(self, co, capital):
        profit = co.grant_profit(co.grant)
        return {"capital": capital, "profit": round(profit, 2), "available": round(capital + profit, 2)}

    def _run_live(self, account: dict, paper_balance) -> None:
        from .broker_paper import PaperBroker
        from .brokers import make_broker

        cfg = self.cfg()
        live = make_broker(cfg, account)
        paper = paper_balance is not None
        broker = PaperBroker(live, paper_balance) if paper else live
        live.connect(account)
        try:
            acct = live.account()
            actual = "demo" if acct["mode"] in ("demo", "contest") else "real"
            with self.lock:
                self.company = co = self._company(broker)
                co.drop_virtual_pending()
            if paper:
                mode = "paper"
                co.risk_officer.use_account(f"paper:{time.time()}")
            else:
                mode = actual
                if account.get("kind") == "demo" and actual == "real":
                    raise RuntimeError("انتبه: سجلت هذا الحساب كـ ديمو بس هو حساب حقيقي! وقفت حتى أحمي فلوسك.")
                if actual == "real":
                    with self.lock:
                        self.budget = self._check_real(account, co)
                        self.real = True
                    self.log(f"💰 تداول بأموال حقيقية - المبلغ المسموح {self.budget['available']:.2f} "
                             f"{acct['currency']}", "warn")
            if not paper:
                key = f"{mode}:{acct['login']}" + (f":{co.grant}" if mode == "real" else "")
                co.risk_officer.use_account(key)
            symbols = cfg["symbols"]
            specs = {s: live.spec(s) for s in symbols}
            if paper:
                broker.specs = dict(specs)
            with self.lock:
                self.account = {**broker.account(), "name": self.account_name}
                what = "أموال وهمية على السوق المباشر" if paper else ("أموال حقيقية" if self.real else "حساب ديمو")
                self._set("running", f"{what} - {acct['server']} - {', '.join(symbols)} ({cfg['timeframe']})")
            started = set()
            while not self.stop_evt.is_set():
                try:
                    self._live_step(cfg, broker, co, specs, started, mode)
                except Exception as e:
                    traceback.print_exc()
                    self.log(f"مشكلة مؤقتة: {e}", "warn")
                if self.real and self.budget["available"] <= 0:
                    raise RuntimeError("المبلغ اللي خصصته للشركة خلص، فوقفت. تكدر تعطيها مبلغ جديد من الحسابات.")
                self.sleep(cfg["poll_seconds"])
        finally:
            if paper:
                with self.lock:
                    co.drop_virtual_pending()
                    co.save()
            broker.shutdown()

    def _live_step(self, cfg, broker, co, specs, started, mode):
        with self.lock:
            for ticket, profit, when in broker.closed_trades(co.open_tickets()):
                co.on_real_close(ticket, profit, when)
            if self.real:
                self.budget = self._budget(co, self.budget["capital"])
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
                balance, equity = acct["balance"], acct["equity"]
                if self.real:  # the firm only risks the amount it was given (plus what it made with it)
                    balance = max(0.0, min(balance, self.budget["available"]))
                    equity = balance + (acct["equity"] - acct["balance"])
                ctx = Context(sym, last_t, rows[-1], rows[-2], bid, ask, spec, balance, equity,
                              len(pos), sum(p.symbol == sym for p in pos), mode)
                if balance > 0:
                    co.decide(ctx)
        acct = broker.account()
        pos = broker.my_positions()
        with self.lock:
            self.account = {**acct, "name": self.account_name}
            self.positions = [{"ticket": p.identifier, "symbol": p.symbol, "side": "BUY" if p.type == 0 else "SELL",
                               "volume": p.volume, "entry": p.price_open, "sl": p.sl, "tp": p.tp,
                               "profit": p.profit} for p in pos]

    # ------------------------------------------------------------------ training on real history
    def _history(self, cfg, account):
        """[(symbol, timeframe, bars dataframe, spec)] of real market history."""
        if account:
            from .brokers import make_broker
            live = make_broker(cfg, account)
            live.connect(account)
            try:
                out = []
                for s in cfg["symbols"]:
                    spec = live.spec(s)
                    df = live.bars(s, cfg["timeframe"], int(cfg.get("training_bars", 30000)))
                    if len(df) > WARMUP_BARS + 10:
                        if "spread" in df.columns:
                            df["spread"] = df["spread"] * spec.point
                        out.append((s, cfg["timeframe"], df, spec))
                return out
            finally:
                live.shutdown()
        out = []
        b = cfg["backtest"]
        files = {}
        for sym, tf, path in bundled_history(self.root / "data"):
            files.setdefault((sym, tf), []).append(load_csv(path))
        for (sym, tf), dfs in files.items():
            # several files of one symbol (e.g. one per year) become one continuous history
            df = pd.concat(dfs, ignore_index=True).drop_duplicates("time").sort_values("time").reset_index(drop=True)
            spec = guess_spec(sym, float(df["close"].iloc[-1]), b)
            if "spread" in df.columns:
                df["spread"] = df["spread"] * spec.point
            out.append((sym, tf, df, spec))
        return out

    def _run_history(self, balance: float, speed: float, account) -> None:
        cfg = self.cfg()
        sets = self._history(cfg, account)
        if not sets:
            raise RuntimeError("ما لكيت بيانات سوق حقيقية للتدريب (مجلد data فارغ وما اخترت حساب MT5).")
        minutes = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
        tf = min((s[1] for s in sets), key=minutes.get)
        broker = BacktestBroker(sets[0][3], balance)
        broker.next_ticket = 800_000_001
        b = cfg["backtest"]
        rows, specs = {}, {}
        for sym, _, df, spec in sets:
            rows[sym] = add_indicators(df).to_dict("records")
            specs[sym] = spec
        broker.specs = specs
        with self.lock:
            self.company = co = self._company(broker, tf)
            co.drop_virtual_pending()
            co.risk_officer.use_account(f"history:{time.time()}")
        timeline = sorted((r["time"], sym, i) for sym, rs in rows.items() for i, r in enumerate(rs) if i >= WARMUP_BARS)
        first, last = timeline[0][0], timeline[-1][0]
        fresh_total = sum(1 for t, sym, _ in timeline if not co.is_seen(sym, t))
        span = f"{first:%Y-%m-%d} → {last:%Y-%m-%d}"
        syms = ", ".join(rows)
        if fresh_total == 0:
            with self.lock:
                self._set("stopped", f"الشركة تعلمت من كل هالبيانات قبل ({syms} {span}). حتى تكسب خبرة جديدة "
                                     "شغّل التداول الورقي على السوق المباشر، أو اختار حساب MT5 للتدريب على تاريخه، "
                                     "أو حط ملفات بيانات جديدة بمجلد data.", "warn")
            return
        with self.lock:
            self._set("running", f"تدريب على السوق الحقيقي: {syms} ({tf}) {span} - {fresh_total} شمعة جديدة "
                                 f"- رصيد وهمي {balance:,.0f}")
        done = 0
        for t, sym, i in timeline:
            if self.stop_evt.is_set():
                break
            row = rows[sym][i]
            spread = row.get("spread") or b["spread_points"] * specs[sym].point
            new = not co.is_seen(sym, t)
            with self.lock:
                for ticket, profit, when in broker.set_bar(row, spread, sym):
                    co.on_real_close(ticket, profit, when)
                co.update_shadows(sym, row)
                if new:
                    bid, ask = broker.quote(sym)
                    ctx = Context(sym, t, row, rows[sym][i - 1], bid, ask, specs[sym], broker.balance,
                                  broker.equity, broker.count(), broker.count(sym), "history")
                    co.decide(ctx)
                self.account = {"login": "TRAIN", "server": "تاريخ السوق الحقيقي", "currency": "USD",
                                "mode": "history", "balance": broker.balance, "equity": broker.equity,
                                "leverage": 0, "name": "تدريب", "bar_time": str(t),
                                "progress": round(done / fresh_total, 4)}
                self.positions = broker.position_list()
            if new:
                done += 1
                if speed > 0:
                    self.sleep(1.0 / speed)
                elif done % 50 == 0:
                    self.sleep(0)
        else:
            with self.lock:
                co.drop_virtual_pending()
                co.save()
                self._set("stopped", f"خلص التدريب: تعلموا من كل البيانات الحقيقية المتوفرة ({syms} {span}). "
                                     "الخبرة الجديدة تجي من التداول الورقي على السوق المباشر أو من بيانات أكثر.")
            return
        with self.lock:
            co.drop_virtual_pending()
            co.save()

    def test_account(self, account: dict) -> dict:
        """Connect to MT5 with these details, read the account, disconnect."""
        if self.busy and self.mode in ("mt5", "paper"):
            raise RuntimeError("وقّف الشركة أول، بعدين اختبر حساب ثاني.")
        from .brokers import make_broker
        broker = make_broker(self.cfg(), account)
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
                      "missing_symbols": missing, "names": dict(getattr(broker, "names", {}))})

    # ------------------------------------------------------------------ view
    def knowledge(self, agent="", kind="", before=0, limit=200) -> dict:
        with self.lock:
            book = self.company.book
            items = [it for it in reversed(book.items)
                     if (not agent or it["agent"] == agent) and (not kind or it["kind"] == kind)
                     and (not before or it["n"] < before)]
            return clean({"level": book.level, "xp": book.xp, "counts": book.counts,
                          "items": items[:max(1, min(int(limit), 1000))], "more": len(items) > limit})

    def snapshot(self, since: int = 0) -> dict:
        from .report import blocked_hours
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
                    d["blocked_hours"] = blocked_hours(ld)
                elif ld.name == "ExperienceDirector":
                    d["memory"] = {s: len(v) for s, v in ld.state.get("mem", {}).items()}
                    d["memory_needed"] = cfg["leadership"]["experience_min_memory"]
                elif ld.name == "MistakeKeeper":
                    d["rules"] = sorted(ld.rules, key=lambda r: r["sum_r"])[:30]
                    d["rules_total"] = len(ld.rules)
                    d["setups_known"] = len(ld.state.get("sig", {}))
                floors["leadership"].append(d)
            ok, checks = self.exam()
            book = co.book
            return clean({
                "engine": {"status": self.status, "mode": self.mode, "message": self.message,
                           "mode_name": MODE_NAMES.get(self.mode, ""), "real": self.real, "budget": self.budget,
                           "train_balance": self.train_balance,
                           "timeframe": cfg["timeframe"], "symbols": cfg["symbols"],
                           "history_files": [f"{s} {tf}" for s, tf, _ in bundled_history(self.root / "data")]},
                "account": self.account,
                "positions": self.positions,
                "ceo": co.ceo_stats,
                "floors": floors,
                "knowledge": {"level": book.level, "xp": book.xp, "in_level": book.xp % XP_PER_LEVEL,
                              "per_level": XP_PER_LEVEL, "counts": book.counts, "recent": book.items[-30:][::-1]},
                "track": {m: track_summary(r) for m, r in co.track.items()},
                "graduation": {"ok": ok, "checks": [{"ok": p, "text": t} for p, t in checks],
                               "need": cfg["graduation"]},
                "events": [e for e in self.events if e["seq"] > since],
                "seq": self.seq,
            })

    @staticmethod
    def _agent(a) -> dict:  # noqa: D401
        return {"name": a.name, "right": a.stats["right"], "wrong": a.stats["wrong"], "accuracy": a.accuracy}
