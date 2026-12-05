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

    def __init__(self, cfg):
        super().__init__(cfg)
        self.notes = []  # (kind, Arabic text) of real things learned, drained by the company into the knowledge book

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

    def use_account(self, key: str) -> bool:
        """Money rules (peak, daily start, losing streak, pause) belong to one pot of money.
        A new account / new virtual balance starts them fresh; restarting the same account keeps them."""
        if self.state.get("account") == key:
            return False
        self.state.update({"account": key, "mult": 1.0, "consec_losses": 0, "pause_until": "", "peak": 0.0,
                           "day": "", "day_start": 0.0})
        return True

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
        blocked = self.state.setdefault("blocked", {}).get(f"{ctx.symbol}:{prop.hour}", False)
        return Opinion(self.name, not blocked, f"hour {prop.hour:02d}: avg {avg:+.2f}R over {n} ideas"
                       + (" (blocked)" if blocked else ""), round(avg, 3))

    def learn(self, prop, op, r_mult, real, closed_time):
        self._grade(op, r_mult)
        cell = self._cell(prop.symbol, prop.hour)
        cell[0] += 1
        cell[1] += r_mult
        after = cell[1] / cell[0]
        key = f"{prop.symbol}:{prop.hour}"
        flags = self.state.setdefault("blocked", {})
        was = flags.get(key, False)
        # hysteresis: close an hour only on a clear loss, reopen only on a clear profit
        now = was
        if cell[0] >= self.cfg["leadership"]["session_min_samples"]:
            now = True if after < -0.1 else False if after > 0.1 else was
        flags[key] = now
        if now != was:
            self.notes.append(("hour", f"الساعة {prop.hour:02d}:00 على {prop.symbol} صارت "
                               + (f"مفتوحة: آخر {cell[0]} فكرة بهالساعة متوسطها {after:+.2f}R ربح."
                                  if not now else
                                  f"ممنوعة: آخر {cell[0]} فكرة بهالساعة متوسطها {after:+.2f}R خسارة.")))
            return f"SessionManager hour {prop.hour:02d} now {'BLOCKED' if now else 'OPEN'} ({after:+.2f}R)"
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
        n = self.state.setdefault("total", {}).get(prop.symbol, 0) + 1
        self.state["total"][prop.symbol] = n
        if n == self.cfg["leadership"]["experience_min_memory"]:
            self.notes.append(("memory", f"صار عنده {n} صفقة بالذاكرة على {prop.symbol}، ومن هسه يقارن كل فكرة "
                                         f"جديدة بأشباهها القديمة ويرفض اللي تشبه الخاسرة."))
            return f"ExperienceDirector now has enough memory for {prop.symbol} and starts judging"
        if n % 100 == 0:
            wins = sum(1 for m in mem[-100:] if m[-1] > 0)
            self.notes.append(("memory", f"ذاكرته على {prop.symbol} وصلت {n} صفقة. بآخر 100: {wins} ربحت و{100 - wins} خسرت، "
                                         f"وصار يميّز أشباهها بدقة أكبر."))
        return None


TREND = {"with": "ويا الترند الكبير", "against": "عكس الترند الكبير", "flat": "والسوق بدون ترند واضح"}
RSI = {"low": "والزخم بعده بأوله", "mid": "والزخم متوسط", "high": "والزخم عالي", "stretched": "والزخم مستنفد (RSI متشبع)"}
VOL = {"calm": "والسوق هادي", "normal": "والتذبذب طبيعي", "wild": "والسوق متقلب"}
SESSION = {"asia": "وقت جلسة آسيا (00-07)", "london": "وقت جلسة لندن (07-12)",
           "newyork": "وقت جلسة نيويورك (12-17)", "late": "آخر النهار (17-24)"}


def signature(prop: Proposal) -> str:
    """The 'shape' of a setup. Two trades with the same signature are the same kind of decision."""
    f = prop.features
    trend = "with" if f["trend"] > 0.3 else "against" if f["trend"] < -0.3 else "flat"
    rsi = "low" if f["rsi"] < 40 else "mid" if f["rsi"] < 60 else "high" if f["rsi"] < 70 else "stretched"
    vol = "calm" if f["vol"] < 0.33 else "normal" if f["vol"] < 0.66 else "wild"
    h = prop.hour
    session = "asia" if h < 7 else "london" if h < 12 else "newyork" if h < 17 else "late"
    return f"{prop.symbol}|{prop.direction}|{trend}|{rsi}|{vol}|{session}"


def describe(sig: str) -> str:
    sym, d, trend, rsi, vol, session = sig.split("|")
    return f"{'شراء' if d == '1' else 'بيع'} {sym} {TREND[trend]} {RSI[rsi]} {VOL[vol]} {SESSION[session]}"


class MistakeKeeper(Leader):
    """Turns a repeated losing setup into a written rule, and refuses to repeat it."""
    name = "MistakeKeeper"
    MIN_SAMPLES = 3

    def _book(self):
        return self.state.setdefault("sig", {})  # signature -> [n, sum_r, losses, avoided]

    MILESTONES = (1, 3, 10, 25, 50, 100, 250, 500)

    def _bad(self, rec) -> bool:
        return len(rec) > 4 and rec[4] == 1

    def _judge(self, rec) -> None:
        """A rule is written after repeated losses, and lifted only on clear evidence it was wrong."""
        while len(rec) < 5:
            rec.append(0)
        avg = rec[1] / rec[0]
        if not rec[4] and rec[0] >= self.MIN_SAMPLES and rec[2] >= self.MIN_SAMPLES and avg < 0:
            rec[4] = 1
        elif rec[4] and avg > 0.15:
            rec[4] = 0

    def review(self, ctx, prop):
        sig = signature(prop)
        rec = self._book().get(sig)
        if rec and self._bad(rec):
            return Opinion(self.name, False, f"known mistake: {rec[2]} losses in {rec[0]} ({rec[1] / rec[0]:+.2f}R avg)",
                           round(rec[1] / rec[0], 3))
        seen = f"seen {rec[0]}x, avg {rec[1] / rec[0]:+.2f}R" if rec else "new setup"
        return Opinion(self.name, True, seen, None, learnable=False)

    def learn(self, prop, op, r_mult, real, closed_time):
        book = self._book()
        sig = signature(prop)
        rec = book.setdefault(sig, [0, 0.0, 0, 0, 0])
        was_bad = self._bad(rec)
        rec[0] += 1
        rec[1] = round(rec[1] + r_mult, 4)
        rec[2] += 1 if r_mult < 0 else 0
        self._judge(rec)
        now_bad = self._bad(rec)
        if op.learnable:
            self.score(op.approve == (r_mult > 0))
        desc = describe(sig)
        if now_bad and not was_bad:
            self.notes.append(("rule", f"قاعدة جديدة - ممنوع: {desc}. جربناها {rec[0]} مرات وخسرنا {rec[2]} "
                                       f"(المجموع {rec[1]:+.1f} R). ما راح نكررها."))
            return f"MistakeKeeper new rule: never {sig}"
        if was_bad and not now_bad:
            self.notes.append(("rule", f"شلنا قاعدة: {desc}. الأدلة الجديدة بيّنت إنها مو غلطة دائماً "
                                       f"({rec[0]} مرات، المجموع {rec[1]:+.1f} R)."))
            return f"MistakeKeeper lifted rule {sig}"
        if was_bad and not op.approve and r_mult < 0:
            rec[3] += 1
            if rec[3] not in self.MILESTONES:  # a repeat is not new knowledge; milestones prove the rule
                return f"MistakeKeeper avoided a repeat of {sig}"
            self.notes.append(("avoided", f"منعنا تكرار غلطة: {desc}. الصفقة جانت راح تخسر {r_mult:+.2f}R "
                                          f"(هاي المرة رقم {rec[3]} اللي القاعدة تحمينا بيها)."))
            return f"MistakeKeeper avoided a repeat of {sig}"
        return None

    @property
    def rules(self) -> list:
        return [{"text": describe(k), "n": v[0], "sum_r": v[1], "losses": v[2], "avoided": v[3]}
                for k, v in self._book().items() if self._bad(v)]


ALL_LEADERS = [RiskOfficer, SessionManager, ExperienceDirector, MistakeKeeper]
