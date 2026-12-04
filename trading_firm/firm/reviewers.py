"""Floor 2 - REVIEWERS: every reviewer must approve, or the idea dies here.

Each reviewer checks one thing and has a learnable limit per symbol. After the
outcome is known (real trade or shadow/paper trade of a vetoed idea):
  * approved and the trade lost   -> limit tightens toward that value
  * vetoed but the idea would win -> limit loosens toward that value
  * correct decision              -> limit stays
"""
from __future__ import annotations

from .agent import Agent, fnum
from .models import Context, Opinion, Proposal


class Reviewer(Agent):
    floor = "reviewers"
    init = 0.0
    lo, hi = 0.0, 1.0
    unit = ""

    def limit(self, symbol: str) -> float:
        return self.state.setdefault("limit", {}).get(symbol, self.init)

    def metric(self, ctx: Context, prop: Proposal) -> float:
        raise NotImplementedError

    def hard_veto(self, ctx: Context, prop: Proposal):
        return None

    def review(self, ctx: Context, prop: Proposal) -> Opinion:
        m = round(self.metric(ctx, prop), 4)
        hard = self.hard_veto(ctx, prop)
        if hard:
            return Opinion(self.name, False, hard, m, learnable=False)
        lim = self.limit(ctx.symbol)
        ok = m <= lim
        return Opinion(self.name, ok, f"{self.what} {m:.2f}{self.unit} {'<=' if ok else '>'} limit {lim:.2f}", m)

    def learn(self, symbol: str, op: Opinion, r_mult: float):
        if not op.learnable or op.metric is None:
            return None
        won = r_mult > 0
        right = op.approve == won
        self.score(right)
        if right:
            return None
        # Bigger mistakes teach more: a missed +2R win counts double a -1R loss,
        # so at break-even the limit does not drift in either direction.
        mag = min(abs(r_mult), self.cfg["trade"]["rr"])
        old = self.limit(symbol)
        span = self.hi - self.lo
        step = self.cfg["reviewers"]["learning_rate"] * mag * (op.metric - old)
        new = old + max(-0.05 * span * mag, min(0.05 * span * mag, step))  # one trade never moves it a lot
        nudge = 0.01 * span * mag
        if not op.approve:  # wrong veto: move to approve similar setups
            new = max(new, old + nudge)
        else:               # wrong approval: tighten
            new = min(new, old - nudge)
        new = min(self.hi, max(self.lo, new))
        self.state["limit"][symbol] = new
        verb = "loosened" if new > old else "tightened"
        return f"{self.name} {verb} {old:.2f}->{new:.2f}"


class TrendGuard(Reviewer):
    """How far against the 200 EMA trend the trade is (in ATR)."""
    name, what, unit = "TrendGuard", "counter-trend", "ATR"
    init, lo, hi = 0.5, -1.0, 3.0

    def metric(self, ctx, prop):
        return -prop.direction * fnum(ctx.row["dist200"])


class VolatilityGuard(Reviewer):
    """Rejects crazy markets (learned) and dead markets (fixed)."""
    name, what = "VolatilityGuard", "volatility rank"
    init, lo, hi = 0.90, 0.50, 1.00

    def metric(self, ctx, prop):
        return fnum(ctx.row["atr_rank"], 0.5)

    def hard_veto(self, ctx, prop):
        if fnum(ctx.row["atr_rank"], 0.5) < 0.08:
            return "market is dead (volatility rank < 0.08)"
        return None


class ChaseGuard(Reviewer):
    """Do not jump in after a huge candle in the trade's direction."""
    name, what, unit = "ChaseGuard", "chase candle", "ATR"
    init, lo, hi = 1.5, 0.6, 4.0

    def metric(self, ctx, prop):
        return max(0.0, prop.direction * fnum(ctx.row["body"]))


class CostGuard(Reviewer):
    """Spread must be small compared to the stop distance."""
    name, what = "CostGuard", "spread/stop"
    init, lo, hi = 0.10, 0.03, 0.25

    def metric(self, ctx, prop):
        return prop.spread / prop.sl_dist if prop.sl_dist > 0 else 1.0


class ExhaustionGuard(Reviewer):
    """Do not buy overbought / sell oversold (RSI from the trade's side)."""
    name, what = "ExhaustionGuard", "RSI stretch"
    init, lo, hi = 75.0, 60.0, 90.0

    def metric(self, ctx, prop):
        x = fnum(ctx.row["rsi"], 50)
        return x if prop.direction > 0 else 100 - x


ALL_REVIEWERS = [TrendGuard, VolatilityGuard, ChaseGuard, CostGuard, ExhaustionGuard]
