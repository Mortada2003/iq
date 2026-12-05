from __future__ import annotations

from .company import Company, exam_records, graduation, track_summary


def blocked_hours(session_manager) -> dict:
    out = {}
    for key, on in session_manager.state.get("blocked", {}).items():
        sym, hour = key.rsplit(":", 1)
        if on:
            out.setdefault(sym, []).append(int(hour))
    return {s: sorted(h) for s, h in out.items()}


def fmt_summary(s: dict) -> str:
    pf = "inf" if s["profit_factor"] == float("inf") else f"{s['profit_factor']:.2f}"
    return (f"trades {s['trades']}, win {s['win_rate']:.0%}, profit factor {pf}, "
            f"avg {s['expectancy_r']:+.2f}R, net {s['net_r']:+.1f}R, max drawdown {s['max_dd_r']:.1f}R")


def print_report(co: Company, symbols=None) -> None:
    symbols = symbols or sorted({s for m in co.makers for s in m.state.get("perf", {})})
    print("\n================ FIRM REPORT ================")
    b = co.book
    print(f"Level {b.level}  ({b.xp} XP = {b.xp} things really learned; {b.xp % 100}/100 to the next level)")
    if b.counts:
        print("  learned: " + ", ".join(f"{k} {v}" for k, v in sorted(b.counts.items(), key=lambda kv: -kv[1])))
    c = co.ceo_stats
    print(f"Floor 4 CEO: {c['proposals']} ideas reached the desk, {c['approved']} signed, {c['rejected']} rejected")
    print("\nFloor 3 Leadership:")
    for a in co.leaders:
        n = a.stats["right"] + a.stats["wrong"]
        extra = f" size x{a.state['mult']:.2f}" if a.name == "RiskOfficer" else ""
        if a.name == "ExperienceDirector":
            extra = " memory " + ", ".join(f"{k}:{len(v)}" for k, v in a.state.get("mem", {}).items())
        if a.name == "SessionManager":
            for sym, hours in blocked_hours(a).items():
                extra += f" {sym} blocked hours {hours}"
        if a.name == "MistakeKeeper":
            extra = f" written rules {len(a.rules)}"
        print(f"  {a.name:20s} judged {n:4d}, accuracy {a.accuracy:.0%}{extra}")
    print("\nFloor 2 Reviewers (learned limits):")
    for a in co.reviewers:
        n = a.stats["right"] + a.stats["wrong"]
        lim = ", ".join(f"{s}={a.limit(s):.2f}" for s in symbols)
        print(f"  {a.name:20s} judged {n:4d}, accuracy {a.accuracy:.0%}  limits: {lim} (start {a.init})")
    print("\nFloor 1 Makers (trust weights, 1.00 = start):")
    for a in co.makers:
        n = a.stats["right"] + a.stats["wrong"]
        w = ", ".join(f"{s}={a.weight(s):.2f}" for s in symbols)
        print(f"  {a.name:20s} ideas graded {n:4d}, accuracy {a.accuracy:.0%}  trust: {w}")
    print("\nTrack record by account type:")
    for mode, recs in co.track.items():
        print(f"  {mode:8s} {fmt_summary(track_summary(recs))}")
    ok, checks = graduation(co.cfg, exam_records(co.track))
    print("\nGraduation to real money: " + ("PASSED" if ok else "NOT YET"))
    for passed, text in checks:
        print(f"  [{'x' if passed else ' '}] {text}")
    print("=============================================")
