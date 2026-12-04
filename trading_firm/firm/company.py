"""The building: Makers -> Reviewers -> Leadership -> CEO.

The CEO (floor 4) opens a trade ONLY when the makers proposed it AND every reviewer
AND every leader approved. Vetoed ideas are still followed as "shadow" paper trades,
so every floor learns whether its decision was right - from real and vetoed ideas alike.
"""
from __future__ import annotations

import math
import uuid

import pandas as pd

from .agent import fnum
from .brain import Brain
from .exits import check_exit, mark_price
from .leadership import ALL_LEADERS, RiskOfficer
from .makers import ALL_MAKERS, floor_decision
from .models import Context, Proposal, SymbolSpec
from .reviewers import ALL_REVIEWERS

TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}


def lot_size(spec: SymbolSpec, sl_dist: float, risk_money: float):
    """Volume that loses about `risk_money` if the stop is hit (None if too small)."""
    if sl_dist <= 0 or spec.tick_size <= 0 or spec.tick_value <= 0:
        return None, 0.0
    loss_per_lot = sl_dist / spec.tick_size * spec.tick_value
    step = spec.volume_step or 0.01
    vol = math.floor(risk_money / loss_per_lot / step + 1e-9) * step
    if vol < spec.volume_min:
        if spec.volume_min * loss_per_lot <= risk_money * 1.5:
            vol = spec.volume_min
        else:
            return None, 0.0
    vol = min(vol, spec.volume_max)
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    vol = round(vol, decimals)
    return vol, vol * loss_per_lot


def track_summary(records: list) -> dict:
    rs = [r["r"] for r in records]
    if not rs:
        return {"trades": 0, "win_rate": 0.0, "profit_factor": 0.0, "expectancy_r": 0.0, "max_dd_r": 0.0, "net_r": 0.0}
    gains = sum(r for r in rs if r > 0)
    losses = -sum(r for r in rs if r < 0)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"trades": len(rs), "win_rate": sum(r > 0 for r in rs) / len(rs),
            "profit_factor": gains / losses if losses else float("inf"),
            "expectancy_r": sum(rs) / len(rs), "max_dd_r": dd, "net_r": sum(rs)}


def graduation(cfg: dict, records: list):
    g = cfg["graduation"]
    s = track_summary(records)
    checks = [
        (s["trades"] >= g["min_trades"], f"demo trades {s['trades']}/{g['min_trades']}"),
        (s["profit_factor"] >= g["min_profit_factor"], f"profit factor {s['profit_factor']:.2f} (need {g['min_profit_factor']})"),
        (s["max_dd_r"] <= g["max_drawdown_r"], f"max drawdown {s['max_dd_r']:.1f}R (max {g['max_drawdown_r']})"),
    ]
    return all(ok for ok, _ in checks), checks


class Company:
    def __init__(self, cfg: dict, broker, brain_dir, verbose: bool = True):
        cfg["_tf_minutes"] = TF_MINUTES[cfg["timeframe"]]
        self.cfg, self.broker, self.verbose = cfg, broker, verbose
        self.makers = [M(cfg) for M in ALL_MAKERS]
        self.reviewers = [R(cfg) for R in ALL_REVIEWERS]
        self.leaders = [L(cfg) for L in ALL_LEADERS]
        self.by_name = {a.name: a for a in self.agents}
        self.brain = Brain(brain_dir)
        st = self.brain.load()
        for a in self.agents:
            a.load(st.get("agents", {}).get(a.name, {}))
        self.pending = {k: Proposal.from_dict(v) for k, v in st.get("pending", {}).items()}
        self.shadows = st.get("shadows", [])
        self.track = st.get("track_record", {})
        self.last_idea = st.get("last_idea", {})
        self.ceo_stats = st.get("ceo", {"proposals": 0, "approved": 0, "rejected": 0})
        self.last_bar = st.get("last_bar", {})
        self.listeners = []  # callables(kind, data) - used by the 3D dashboard

    # ------------------------------------------------------------------ helpers
    @property
    def agents(self):
        return self.makers + self.reviewers + self.leaders

    @property
    def risk_officer(self) -> RiskOfficer:
        return self.by_name["RiskOfficer"]

    def emit(self, kind: str, data: dict) -> None:
        for fn in self.listeners:
            try:
                fn(kind, data)
            except Exception:  # a broken listener must never stop trading
                pass

    def say(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    def save(self) -> None:
        self.brain.save({
            "agents": {a.name: a.dump() for a in self.agents},
            "pending": {k: p.to_dict() for k, p in self.pending.items()},
            "shadows": self.shadows,
            "track_record": self.track,
            "last_idea": self.last_idea,
            "ceo": self.ceo_stats,
            "last_bar": self.last_bar,
        })

    def open_tickets(self) -> list:
        return [p.ticket for p in self.pending.values() if p.ticket is not None]

    # ------------------------------------------------------------------ decide
    def decide(self, ctx: Context):
        votes = [m.vote(ctx) for m in self.makers]
        direction, score, why = floor_decision(votes, self.cfg)
        self.emit("scan", {"symbol": ctx.symbol, "time": str(ctx.time), "score": round(score, 3),
                           "votes": [{"agent": v.agent, "direction": v.direction} for v in votes]})
        if direction == 0:
            return None
        atr = fnum(ctx.row.get("atr"))
        if atr <= 0:
            return None
        t = self.cfg["trade"]
        sl_dist = t["sl_atr"] * atr
        entry = ctx.ask if direction > 0 else ctx.bid
        r = ctx.row
        prop = Proposal(
            id=uuid.uuid4().hex[:10], symbol=ctx.symbol, time=str(ctx.time), direction=direction,
            score=score, entry=entry, sl=entry - direction * sl_dist, tp=entry + direction * t["rr"] * sl_dist,
            sl_dist=sl_dist, spread=ctx.spread, hour=int(ctx.time.hour), account_mode=ctx.account_mode,
            votes=votes,
            features={
                "trend": direction * fnum(r.get("dist200")),
                "rsi": fnum(r.get("rsi"), 50) if direction > 0 else 100 - fnum(r.get("rsi"), 50),
                "adx": fnum(r.get("adx")), "vol": fnum(r.get("atr_rank"), 0.5),
                "mom": direction * fnum(r.get("macd_atr")), "score": abs(score),
                "body": direction * fnum(r.get("body")),
            },
        )
        prop.reviews = [rv.review(ctx, prop) for rv in self.reviewers]
        prop.leaders = [ld.review(ctx, prop) for ld in self.leaders]
        self.ceo_sign(ctx, prop)

        if prop.approved:
            ticket = self.broker.open_position(ctx.symbol, direction, prop.volume, prop.sl, prop.tp,
                                               comment=f"FIRM#{prop.id}")
            if ticket is None:
                prop.approved = False
                prop.verdict = "REJECTED: broker refused the order"
            else:
                prop.ticket = ticket
                self.pending[prop.id] = prop

        key = f"{ctx.symbol}:{direction}"
        cooldown = pd.Timedelta(minutes=self.cfg["_tf_minutes"] * t["shadow_cooldown_bars"])
        last = self.last_idea.get(key)
        fresh = last is None or ctx.time - pd.Timestamp(last) >= cooldown
        if not prop.approved and fresh:
            self.shadows.append({"proposal": prop.to_dict(), "bars_left": t["shadow_max_bars"]})
        if prop.approved or fresh:  # repeats of the same idea within the cooldown are not re-counted
            self.ceo_stats["proposals"] += 1
            self.ceo_stats["approved" if prop.approved else "rejected"] += 1
            self.last_idea[key] = str(ctx.time)
            self.brain.log_decision(prop)
            self.say(f"[{prop.time}] {prop.symbol} {prop.side} idea ({why}) -> {prop.verdict}")
            d = prop.to_dict()
            d["why"] = why
            self.emit("decision", d)
        self.save()
        return prop

    def ceo_sign(self, ctx: Context, prop: Proposal) -> None:
        """Floor 4: the CEO signs only if EVERY agent below agreed."""
        blockers = [o for o in prop.reviews + prop.leaders if not o.approve]
        if blockers:
            prop.verdict = "REJECTED by " + ", ".join(f"{o.agent} ({o.reason})" for o in blockers)
            return
        risk_money = ctx.balance * self.cfg["leadership"]["risk_per_trade_pct"] / 100 * self.risk_officer.multiplier
        vol, real_risk = lot_size(ctx.spec, prop.sl_dist, risk_money)
        if vol is None:
            prop.verdict = f"REJECTED by CEO (minimum lot risks more than {risk_money:.2f})"
            return
        prop.approved, prop.volume, prop.risk_money = True, vol, real_risk
        n = len(prop.reviews) + len(prop.leaders)
        prop.verdict = f"APPROVED by CEO - all {n} agents agree, {vol} lots, risk {real_risk:.2f}"

    # ------------------------------------------------------------------ learning
    def update_shadows(self, symbol: str, bar: dict) -> None:
        t = pd.Timestamp(bar["time"])
        keep = []
        for s in self.shadows:
            p = Proposal.from_dict(s["proposal"])
            if p.symbol != symbol or t <= pd.Timestamp(p.time):
                keep.append(s)
                continue
            px = check_exit(p.direction, p.sl, p.tp, bar, p.spread)
            if px is None:
                s["bars_left"] -= 1
                if s["bars_left"] > 0:
                    keep.append(s)
                    continue
                px = mark_price(p.direction, bar, p.spread)
            r_mult = p.direction * (px - p.entry) / p.sl_dist
            self.learn(p, r_mult, real=False, when=t, profit="")
        self.shadows = keep

    def on_real_close(self, ticket, profit: float, when) -> None:
        for pid, p in list(self.pending.items()):
            if p.ticket == ticket:
                r_mult = profit / p.risk_money if p.risk_money > 0 else 0.0
                del self.pending[pid]
                self.track.setdefault(p.account_mode or "unknown", []).append(
                    {"r": round(r_mult, 3), "profit": round(profit, 2), "time": str(when), "symbol": p.symbol})
                self.learn(p, r_mult, real=True, when=pd.Timestamp(when), profit=round(profit, 2))
                return

    def learn(self, prop: Proposal, r_mult: float, real: bool, when, profit) -> None:
        changes = []  # (agent, what it learned)
        for v in prop.votes:
            changes.append((v.agent, self.by_name[v.agent].learn(prop.symbol, v, prop.direction, r_mult)))
        for op in prop.reviews:
            changes.append((op.agent, self.by_name[op.agent].learn(prop.symbol, op, r_mult)))
        for op in prop.leaders:
            changes.append((op.agent, self.by_name[op.agent].learn(prop, op, r_mult, real, when)))
        changes = [(a, msg) for a, msg in changes if msg]
        kind = "REAL" if real else "SHADOW"
        lesson = "; ".join(msg for _, msg in changes) or "no change"
        head = f"{'WIN ' if r_mult > 0 else 'LOSS'} {r_mult:+.2f}R {kind} {prop.side} {prop.symbol}"
        self.brain.log_outcome(str(when), prop, kind, r_mult, profit, lesson)
        if real or self.cfg.get("_print_shadow_lessons", False):
            self.say(f"  lesson: {head} | {lesson}")
        self.emit("lesson", {"id": prop.id, "symbol": prop.symbol, "side": prop.side, "kind": kind,
                             "r": round(r_mult, 3), "profit": profit, "time": str(when),
                             "changes": [{"agent": a, "text": msg} for a, msg in changes]})
        self.save()
