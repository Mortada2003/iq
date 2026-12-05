"""The knowledge book: every real thing the firm learns becomes one written entry = 1 XP.

An entry is only written when the firm's brain really changed in a way that alters
future decisions (a new rule, a limit that moved enough to matter, a maker whose
trust tier changed, an hour opened/closed, a mistake avoided, a closed trade's record).
100 XP = one level. The entries are kept, so the level can always be explained.
"""
from __future__ import annotations

AR = {
    "TrendMaker": "صانع الترند", "MomentumMaker": "صانع الزخم", "ReversalMaker": "صانع الارتداد",
    "BreakoutMaker": "صانع الكسر", "BandMaker": "صانع البولنجر",
    "TrendGuard": "حارس الترند", "VolatilityGuard": "حارس التذبذب", "ChaseGuard": "حارس المطاردة",
    "CostGuard": "حارس التكلفة", "ExhaustionGuard": "حارس التشبع",
    "RiskOfficer": "مدير المخاطر", "SessionManager": "مدير الأوقات", "ExperienceDirector": "مدير الخبرة",
    "MistakeKeeper": "حافظ الأخطاء", "CEO": "المدير التنفيذي",
}
LIMIT_MEANING = {
    "TrendGuard": "أقصى تداول عكس الترند الكبير (ATR)",
    "VolatilityGuard": "أعلى تذبذب مسموح (ترتيب 0-1)",
    "ChaseGuard": "أكبر شمعة مسموح نلحكها (ATR)",
    "CostGuard": "أعلى نسبة سبريد إلى الستوب",
    "ExhaustionGuard": "أعلى RSI مسموح باتجاه الصفقة",
}
SOURCE = {"real": "حساب حقيقي", "demo": "حساب ديمو", "paper": "تداول ورقي على السوق الحقيقي",
          "history": "تدريب على تاريخ السوق الحقيقي", "backtest": "اختبار تاريخي", "simulation": "محاكاة",
          "shadow": "فكرة مرفوضة تابعناها"}
XP_PER_LEVEL = 100
MAX_ITEMS = 6000


TIERS = ["ضعيف", "عادي", "موثوق", "نجم"]


def trust_tier(w: float) -> str:
    if w < 0.8:
        return "ضعيف"
    if w < 1.25:
        return "عادي"
    if w < 2.0:
        return "موثوق"
    return "نجم"


class KnowledgeBook:
    def __init__(self, state: dict = None):
        s = state or {}
        self.xp = s.get("xp", 0)
        self.items = s.get("items", [])
        self.anchors = s.get("anchors", {})  # what was last written down, so only real changes count
        self.counts = s.get("counts", {})

    def dump(self) -> dict:
        return {"xp": self.xp, "items": self.items, "anchors": self.anchors, "counts": self.counts}

    @property
    def level(self) -> int:
        return self.xp // XP_PER_LEVEL + 1

    def add(self, agent: str, kind: str, text: str, symbol: str, source: str, when, trade: str = "") -> dict:
        self.xp += 1
        self.counts[kind] = self.counts.get(kind, 0) + 1
        item = {"n": self.xp, "level": self.level, "time": str(when), "agent": agent, "kind": kind,
                "symbol": symbol, "text": text, "source": SOURCE.get(source, source), "trade": trade}
        self.items.append(item)
        if len(self.items) > MAX_ITEMS:
            del self.items[: len(self.items) - MAX_ITEMS]
        return item

    # ---------------------------------------------------------- what counts as learning
    def review_maker(self, m, symbol, n_graded):
        key = f"tier:{m.name}:{symbol}"
        w = m.weight(symbol)
        tier = trust_tier(w)
        old = self.anchors.get(key, "عادي")
        if tier == old or n_graded < 5:
            return None
        self.anchors[key] = tier
        n, total = m._perf(symbol)
        avg = total / n if n else 0.0
        up = TIERS.index(tier) > TIERS.index(old)
        return (f"{AR[m.name]} {'ارتفع' if up else 'نزل'} من «{old}» إلى «{tier}» على {symbol}: ثقة ×{w:.2f} بعد {n} فكرة "
                f"(متوسط {avg:+.2f}R بالفكرة). صوته صار {'أقوى' if up else 'أضعف'} بالقرار.")

    def review_reviewer(self, r, symbol):
        key = f"limit:{r.name}:{symbol}"
        lim = r.limit(symbol)
        old = self.anchors.get(key, r.init)
        span = r.hi - r.lo
        if abs(lim - old) < 0.1 * span:
            return None
        self.anchors[key] = lim
        tighter = lim < old
        return (f"{AR[r.name]} صار {'أشد' if tighter else 'أرخى'} على {symbol}: "
                f"{LIMIT_MEANING.get(r.name, 'الحد')} تغيّر من {old:.2f} إلى {lim:.2f}. "
                + ("الصفقات اللي وافق عليها بهالمنطقة جانت تخسر." if tighter
                   else "الأفكار اللي رفضها بهالمنطقة جانت راح تربح."))
