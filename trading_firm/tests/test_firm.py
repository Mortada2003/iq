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


# ---------------------------------------------------------------- dashboard back-end
def make_root(tmp_path):
    cfg, _ = cfg_for(tmp_path)
    cfg["brain_dir"] = "brain"
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tmp_path


def wait_for(cond, seconds=60):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_engine_simulation_emits_events(tmp_path):
    from firm.engine import Engine
    e = Engine(make_root(tmp_path))
    e.sleep = lambda s: e.stop_evt.is_set()          # run as fast as possible
    e.start_sim(speed=100, fresh=True)
    assert wait_for(lambda: any(ev["kind"] == "decision" for ev in e.events))
    assert wait_for(lambda: any(ev["kind"] == "lesson" for ev in e.events))
    e.stop()
    snap = e.snapshot()
    json.dumps(snap, allow_nan=False)                 # must be valid JSON for the browser
    assert snap["engine"]["status"] == "stopped"
    assert {f["name"] for f in snap["floors"]["makers"]} == {"TrendMaker", "MomentumMaker", "ReversalMaker",
                                                              "BreakoutMaker", "BandMaker"}
    assert snap["ceo"]["proposals"] > 0
    assert (tmp_path / "brain_sim" / "state.json").exists()
    assert not (tmp_path / "brain" / "state.json").exists()  # simulation never touches the real brain


def test_engine_mt5_demo_and_real_guard(tmp_path):
    from firm.engine import Engine
    fake_mt5.reset(trade_mode=0)
    e = Engine(make_root(tmp_path))
    e.sleep = lambda s: (fake_mt5.advance(), e.stop_evt.is_set())[1]
    acc = {"name": "demo", "kind": "demo", "login": "1", "password": "x", "server": "JustMarkets-Demo"}
    assert e.test_account(acc)["mode"] == "demo"
    e.start_mt5(acc)
    assert wait_for(lambda: e.snapshot()["track"].get("demo", {}).get("trades", 0) >= 2, 120)
    e.stop()
    # a real account saved as "demo" must be refused
    fake_mt5.reset(trade_mode=2)
    e2 = Engine(make_root(tmp_path))
    e2.start_mt5(acc)
    assert wait_for(lambda: e2.status == "error")
    assert "حقيقي" in e2.message
    # a real account without passing the demo exam must be refused
    e3 = Engine(make_root(tmp_path))
    e3.start_mt5({**acc, "kind": "real"})
    assert wait_for(lambda: e3.status == "error")


def test_account_store_hides_password(tmp_path):
    from firm.accounts import AccountStore
    s = AccountStore(tmp_path / "accounts.json")
    a = s.add({"login": "2001234567", "password": "secret", "server": "JustMarkets-Demo", "kind": "demo"})
    assert "password" not in a and a["has_password"]
    assert "secret" not in json.dumps(s.list())
    s.update(a["id"], {"name": "new", "password": ""})
    assert s.get(a["id"])["password"] == "secret"     # empty password keeps the old one
    with pytest.raises(ValueError):
        s.add({"login": "abc", "server": "x"})
    s.delete(a["id"])
    assert s.list() == []


def test_server_api_and_origin_check(tmp_path):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    import server
    app = server.App(make_root(tmp_path))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        st = json.load(urllib.request.urlopen(base + "/api/state"))
        assert st["engine"]["status"] == "stopped"
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "شركة التداول" in html
        req = urllib.request.Request(base + "/api/accounts", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"login": "5", "password": "pw", "server": "S"}).encode())
        assert json.load(urllib.request.urlopen(req))["account"]["login"] == "5"
        bad = urllib.request.Request(base + "/api/stop", method="POST", headers={"Origin": "http://evil.example"}, data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as ex:
            urllib.request.urlopen(bad)
        assert ex.value.code == 403
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/../config.json")
    finally:
        srv.shutdown()
