"""Floor 1 - MAKERS: each one hunts for trade ideas with its own method.

Learning: every maker has a trust weight per symbol built from its average result
per vote (real and shadow trades). Makers whose votes win gain trust, makers whose
votes lose fall below 1.0. Weighted votes decide whether the floor
sends a proposal upstairs.
"""
from __future__ import annotations

import math

from .agent import Agent, fnum
from .models import Context, Vote

W_MIN, W_MAX = 0.2, 5.0


class Maker(Agent):
    floor = "makers"

    def _perf(self, symbol: str) -> list:
        return self.state.setdefault("perf", {}).setdefault(symbol, [0, 0.0])

    def weight(self, symbol: str) -> float:
        """Trust from this maker's average result per vote, shrunk toward neutral
        while it has few graded ideas. Break-even maker = 1.0, losing < 1, winning > 1."""
        n, total = self._perf(symbol)
        mc = self.cfg["makers"]
        edge = total / (n + mc["trust_prior"])
        return min(W_MAX, max(W_MIN, math.exp(mc["trust_strength"] * edge)))

    def vote(self, ctx: Context) -> Vote:
        d, c, why = self.idea(ctx.row, ctx.prev)
        return Vote(self.name, d, round(max(0.0, min(1.0, c)), 3), why, round(self.weight(ctx.symbol), 3))

    def idea(self, r: dict, p: dict):
        raise NotImplementedError

    def learn(self, symbol: str, vote: Vote, direction: int, r_mult: float):
        if vote.direction == 0:
            return None
        agree = 1 if vote.direction == direction else -1
        r = max(-1.0, min(self.cfg["trade"]["rr"], r_mult))
        old = self.weight(symbol)
        perf = self._perf(symbol)
        perf[0] += 1
        perf[1] += vote.confidence * agree * r
        self.score(agree * r_mult > 0)
        new = self.weight(symbol)
        return f"{self.name} trust {old:.2f}->{new:.2f}" if abs(new - old) >= 0.01 else None


class TrendMaker(Maker):
    name = "TrendMaker"

    def idea(self, r, p):
        atr = fnum(r["atr"], 1e-9) or 1e-9
        gap = (fnum(r["ema_fast"]) - fnum(r["ema_slow"])) / atr
        if gap > 0 and r["close"] > r["ema_fast"]:
            return 1, min(1.0, abs(gap)), f"EMA20>EMA50 by {gap:.2f} ATR"
        if gap < 0 and r["close"] < r["ema_fast"]:
            return -1, min(1.0, abs(gap)), f"EMA20<EMA50 by {gap:.2f} ATR"
        return 0, 0.0, "no clear trend"


class MomentumMaker(Maker):
    name = "MomentumMaker"

    def idea(self, r, p):
        h, ph = fnum(r["macd_hist"]), fnum(p["macd_hist"])
        conf = min(1.0, abs(fnum(r["macd_atr"])) * 5)
        if h > 0 and h > ph:
            return 1, conf, "MACD momentum rising"
        if h < 0 and h < ph:
            return -1, conf, "MACD momentum falling"
        return 0, 0.0, "momentum fading"


class ReversalMaker(Maker):
    name = "ReversalMaker"

    def idea(self, r, p):
        x, px = fnum(r["rsi"], 50), fnum(p["rsi"], 50)
        if min(x, px) < 30 and x > px:
            return 1, 0.3 + (30 - min(x, px)) / 30, f"RSI oversold turning up ({x:.0f})"
        if max(x, px) > 70 and x < px:
            return -1, 0.3 + (max(x, px) - 70) / 30, f"RSI overbought turning down ({x:.0f})"
        return 0, 0.0, "RSI neutral"


class BreakoutMaker(Maker):
    name = "BreakoutMaker"

    def idea(self, r, p):
        atr = fnum(r["atr"], 1e-9) or 1e-9
        hi, lo = fnum(r["don_hi"], math.inf), fnum(r["don_lo"], -math.inf)
        if r["close"] > hi:
            return 1, 0.4 + (r["close"] - hi) / atr, "broke 20-bar high"
        if r["close"] < lo:
            return -1, 0.4 + (lo - r["close"]) / atr, "broke 20-bar low"
        return 0, 0.0, "inside range"


class BandMaker(Maker):
    name = "BandMaker"

    def idea(self, r, p):
        if p["close"] < fnum(p["bb_lo"], -math.inf) and r["close"] > fnum(r["bb_lo"], math.inf):
            return 1, 0.7, "re-entered lower Bollinger band"
        if p["close"] > fnum(p["bb_up"], math.inf) and r["close"] < fnum(r["bb_up"], -math.inf):
            return -1, 0.7, "re-entered upper Bollinger band"
        return 0, 0.0, "inside bands"


ALL_MAKERS = [TrendMaker, MomentumMaker, ReversalMaker, BreakoutMaker, BandMaker]


def floor_decision(votes: list[Vote], cfg: dict):
    """Return (direction, score, summary). direction 0 means the floor has no proposal."""
    mc = cfg["makers"]
    total_w = sum(v.weight for v in votes) or 1.0
    score = sum(v.weight * v.confidence * v.direction for v in votes) / total_w
    direction = 1 if score > 0 else -1 if score < 0 else 0
    agree = [v for v in votes if v.direction == direction and direction != 0]
    against = [v for v in votes if v.direction == -direction and direction != 0]
    if direction == 0 or len(agree) < mc["min_agree"]:
        return 0, score, "not enough makers agree"
    if mc["consensus"] == "unanimous" and against:
        return 0, score, "makers split (unanimous mode)"
    if abs(score) < mc["threshold"]:
        return 0, score, f"weak consensus {score:+.2f}"
    return direction, score, f"{len(agree)} makers agree, score {score:+.2f}"
