import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import fake_mt5  # noqa: E402

sys.modules["MetaTrader5"] = fake_mt5

from firm.company import Company, lot_size  # noqa: E402
from firm.exits import check_exit  # noqa: E402
from firm.models import SymbolSpec  # noqa: E402


def cfg_for(tmp_path, **over):
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    cfg["symbols"] = ["EURUSD"]
    cfg["brain_dir"] = str(tmp_path / "brain")
    cfg["poll_seconds"] = 0
    cfg.update(over)
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return cfg, p


def test_check_exit_sl_first_and_spread():
    bar = {"open": 1.0, "high": 1.02, "low": 0.98, "close": 1.0}
    assert check_exit(1, 0.99, 1.01, bar, 0.0) == 0.99          # both touched -> SL first
    assert check_exit(-1, 1.011, 0.97, bar, 0.0) == 1.011
    calm = {"open": 1.0, "high": 1.0005, "low": 0.9995, "close": 1.0}
    assert check_exit(-1, 1.0008, 0.99, calm, 0.0004) == 1.0008  # sell stop hit by the ask


def test_lot_size_respects_risk():
    spec = SymbolSpec(point=1e-5, tick_size=1e-5, tick_value=1.0)
    vol, risk = lot_size(spec, sl_dist=0.0020, risk_money=10.0)   # 200 points * $1 = $2 per 0.01 lot
    assert vol == 0.05 and abs(risk - 10.0) < 1e-6
    assert lot_size(spec, sl_dist=0.0500, risk_money=1.0)[0] is None


def test_backtest_learns_and_persists(tmp_path):
    import run_backtest
    _, cfgp = cfg_for(tmp_path)
    brain = tmp_path / "bt"
    co, broker = run_backtest.main(["--synthetic", "--config", str(cfgp), "--brain", str(brain), "--fresh"])
    assert co.track["backtest"], "the firm never traded"
    assert (brain / "state.json").exists() and (brain / "lessons.csv").exists()
    trust = [m.weight("EURUSD") for m in co.makers]
    assert any(abs(w - 1.0) > 0.01 for w in trust), "makers did not learn"
    # every executed trade had unanimous approval
    import csv
    rows = list(csv.DictReader(open(brain / "decisions.csv", encoding="utf-8")))
    for r in rows:
        if r["approved"] == "True":
            assert ":NO(" not in r["reviewers"] and ":NO(" not in r["leadership"]
    # reload keeps what was learned
    co2 = Company(json.loads(cfgp.read_text()), None, brain, verbose=False)
    assert [m.weight("EURUSD") for m in co2.makers] == trust


def run_live_steps(monkeypatch, cfgp, steps):
    import run_live
    count = {"n": 0}

    def fake_sleep(_):
        count["n"] += 1
        if count["n"] >= steps:
            raise KeyboardInterrupt
        fake_mt5.advance()

    monkeypatch.setattr(run_live.time, "sleep", fake_sleep)
    monkeypatch.setattr(sys, "argv", ["run_live.py", "--config", str(cfgp)])
    run_live.main()


def test_live_demo_trades_and_learns(tmp_path, monkeypatch):
    fake_mt5.reset(trade_mode=0)
    cfg, cfgp = cfg_for(tmp_path)
    run_live_steps(monkeypatch, cfgp, 2500)
    co = Company(cfg, None, cfg["brain_dir"], verbose=False)
    assert co.track.get("demo"), "no demo trades were closed and learned from"
    assert all(abs(r["r"]) < 5 for r in co.track["demo"])


def test_live_refuses_real_account_without_exam(tmp_path, monkeypatch):
    fake_mt5.reset(trade_mode=2)
    _, cfgp = cfg_for(tmp_path, allow_real_money=True)
    with pytest.raises(SystemExit, match="not passed"):
        run_live_steps(monkeypatch, cfgp, 5)
    _, cfgp = cfg_for(tmp_path, allow_real_money=False)
    with pytest.raises(SystemExit, match="allow_real_money"):
        run_live_steps(monkeypatch, cfgp, 5)
