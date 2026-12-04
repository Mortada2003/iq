from __future__ import annotations

from .company import Company, graduation, track_summary


def fmt_summary(s: dict) -> str:
    pf = "inf" if s["profit_factor"] == float("inf") else f"{s['profit_factor']:.2f}"
    return (f"trades {s['trades']}, win {s['win_rate']:.0%}, profit factor {pf}, "
            f"avg {s['expectancy_r']:+.2f}R, net {s['net_r']:+.1f}R, max drawdown {s['max_dd_r']:.1f}R")


def print_report(co: Company, symbols=None) -> None:
    symbols = symbols or sorted({s for m in co.makers for s in m.state.get("perf", {})})
    print("\n================ FIRM REPORT ================")
    c = co.ceo_stats
    print(f"Floor 4 CEO: {c['proposals']} ideas reached the desk, {c['approved']} signed, {c['rejected']} rejected")
    print("\nFloor 3 Leadership:")
    for a in co.leaders:
        n = a.stats["right"] + a.stats["wrong"]
        extra = f" size x{a.state['mult']:.2f}" if a.name == "RiskOfficer" else ""
        if a.name == "ExperienceDirector":
            extra = " memory " + ", ".join(f"{k}:{len(v)}" for k, v in a.state.get("mem", {}).items())
        if a.name == "SessionManager":
            for sym, hours in a.state.get("hours", {}).items():
                need = co.cfg["leadership"]["session_min_samples"]
                bad = sorted(int(h) for h, (n_, t) in hours.items() if n_ >= need and t / n_ < 0)
                extra += f" {sym} blocked hours {bad}"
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
    ok, checks = graduation(co.cfg, co.track.get("demo", []))
    print("\nGraduation to real money: " + ("PASSED" if ok else "NOT YET"))
    for passed, text in checks:
        print(f"  [{'x' if passed else ' '}] {text}")
    print("=============================================")
