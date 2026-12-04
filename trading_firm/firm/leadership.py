"""Floor 3 - LEADERSHIP: firm-wide judgement. Every leader must approve.

RiskOfficer        hard money rules + adapts position size to the recent streak
SessionManager     learns which hours of the day make or lose money per symbol
ExperienceDirector remembers every past setup and vetoes ones that resemble losers
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .agent import Agent
from .models import Context, Opinion, Proposal

FEATURES = ["trend", "rsi", "adx", "vol", "mom", "score", "body"]


class Leader(Agent):
    floor = "leadership"

    def review(self, ctx: Context, prop: Proposal) -> Opinion:
        raise NotImplementedError

    def learn(self, prop: Proposal, op: Opinion, r_mult: float, real: bool, closed_time: pd.Timestamp):
        return None

    def _grade(self, op: Opinion, r_mult: float):
        if op.learnable:
            self.score(op.approve == (r_mult > 0))


class RiskOfficer(Leader):
    name = "RiskOfficer"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.state.update({"mult": 1.0, "consec_losses": 0, "pause_until": "", "peak": 0.0,
                           "day": "", "day_start": 0.0})

    @property
    def multiplier(self) -> float:
        return self.state["mult"]

    def review(self, ctx, prop):
        L = self.cfg["leadership"]
        s = self.state
        day = str(ctx.time.date())
        if s["day"] != day:
            s["day"], s["day_start"] = day, ctx.balance
        s["peak"] = max(s["peak"], ctx.equity)

        if s["pause_until"] and ctx.time < pd.Timestamp(s["pause_until"]):
            return Opinion(self.name, False, f"cooling off after losses until {s['pause_until']}", learnable=False)
        if s["day_start"] > 0:
            dl = (s["day_start"] - ctx.equity) / s["day_start"] * 100
            if dl >= L["max_daily_loss_pct"]:
                return Opinion(self.name, False, f"daily loss {dl:.1f}% hit limit", learnable=False)
        if s["peak"] > 0:
            dd = (s["peak"] - ctx.equity) / s["peak"] * 100
            if dd >= L["max_drawdown_pct"]:
                return Opinion(self.name, False, f"drawdown {dd:.1f}% - firm halted, review needed", learnable=False)
        if ctx.open_symbol >= L["max_open_per_symbol"]:
            return Opinion(self.name, False, "already in a trade on this symbol", learnable=False)
        if ctx.open_total >= L["max_open_positions"]:
            return Opinion(self.name, False, "max open positions reached", learnable=False)
        return Opinion(self.name, True, f"risk OK, size x{s['mult']:.2f}", learnable=False)

    def learn(self, prop, op, r_mult, real, closed_time):
        if not real:
            return None
        s, L = self.state, self.cfg["leadership"]
        old = s["mult"]
        if r_mult > 0:
            s["consec_losses"] = 0
            s["mult"] = min(1.0, s["mult"] * 1.15)
        else:
            s["consec_losses"] += 1
            s["mult"] = max(0.25, s["mult"] * 0.8)
        msg = f"RiskOfficer size x{old:.2f}->x{s['mult']:.2f}"
        if s["consec_losses"] >= L["pause_after_losses"]:
            minutes = self.cfg.get("_tf_minutes", 15) * L["pause_bars"]
            s["pause_until"] = str(closed_time + pd.Timedelta(minutes=minutes))
            s["consec_losses"] = 0
            msg += f", pause until {s['pause_until']}"
        return msg


class SessionManager(Leader):
    name = "SessionManager"

    def _cell(self, symbol, hour):
        return self.state.setdefault("hours", {}).setdefault(symbol, {}).setdefault(str(hour), [0, 0.0])

    def review(self, ctx, prop):
        n, total = self._cell(ctx.symbol, prop.hour)
        need = self.cfg["leadership"]["session_min_samples"]
        if n < need:
            return Opinion(self.name, True, f"hour {prop.hour:02d}: still learning ({n}/{need})", None, learnable=False)
        avg = total / n
        return Opinion(self.name, avg >= 0, f"hour {prop.hour:02d}: avg {avg:+.2f}R over {n} ideas", round(avg, 3))

    def learn(self, prop, op, r_mult, real, closed_time):
        self._grade(op, r_mult)
        cell = self._cell(prop.symbol, prop.hour)
        before = cell[1] / cell[0] if cell[0] else 0.0
        cell[0] += 1
        cell[1] += r_mult
        after = cell[1] / cell[0]
        if cell[0] >= self.cfg["leadership"]["session_min_samples"] and (before >= 0) != (after >= 0):
            return f"SessionManager hour {prop.hour:02d} now {'OPEN' if after >= 0 else 'BLOCKED'} ({after:+.2f}R)"
        return None


class ExperienceDirector(Leader):
    name = "ExperienceDirector"

    def _mem(self, symbol):
        return self.state.setdefault("mem", {}).setdefault(symbol, [])

    def review(self, ctx, prop):
        L = self.cfg["leadership"]
        mem = self._mem(ctx.symbol)
        if len(mem) < L["experience_min_memory"]:
            return Opinion(self.name, True, f"memory {len(mem)}/{L['experience_min_memory']} - still learning",
                           None, learnable=False)
        data = np.array(mem, dtype=float)
        X, R = data[:, :-1], data[:, -1]
        mu, sd = X.mean(0), X.std(0)
        sd[sd == 0] = 1.0
        x = np.array([prop.features[f] for f in FEATURES], dtype=float)
        dist = np.sqrt((((X - x) / sd) ** 2).sum(1))
        k = min(L["experience_k"], len(R))
        near = R[np.argsort(dist)[:k]]
        avg, wins = float(near.mean()), float((near > 0).mean())
        ok = avg >= L["experience_min_r"]
        return Opinion(self.name, ok, f"{k} similar past setups: avg {avg:+.2f}R, win {wins:.0%}", round(avg, 3))

    def learn(self, prop, op, r_mult, real, closed_time):
        self._grade(op, r_mult)
        mem = self._mem(prop.symbol)
        mem.append([round(float(prop.features[f]), 4) for f in FEATURES] + [round(r_mult, 3)])
        if len(mem) > 3000:
            del mem[: len(mem) - 3000]
        if len(mem) == self.cfg["leadership"]["experience_min_memory"]:
            return f"ExperienceDirector now has enough memory for {prop.symbol} and starts judging"
        return None


ALL_LEADERS = [RiskOfficer, SessionManager, ExperienceDirector]
