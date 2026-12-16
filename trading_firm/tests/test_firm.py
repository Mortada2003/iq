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


def test_engine_trains_on_real_history_once(tmp_path):
    import shutil
    from firm.engine import Engine
    root = make_root(tmp_path)
    (root / "data").mkdir()
    shutil.copy(ROOT / "data" / "EURUSD_H1_2017-2018.csv", root / "data")   # only the file in git, not local downloads
    e = Engine(root)
    e.sleep = lambda s: e.stop_evt.is_set()          # run as fast as possible
    e.start_training(balance=5000, speed=0)
    assert wait_for(lambda: e.status == "stopped" and not e.busy, 300)
    snap = e.snapshot()
    json.dumps(snap, allow_nan=False)                 # must be valid JSON for the browser
    assert "خلص التدريب" in snap["engine"]["message"]
    assert snap["engine"]["train_balance"] == 5000      # the dashboard knows which amount is training
    assert {f["name"] for f in snap["floors"]["makers"]} == {"TrendMaker", "MomentumMaker", "ReversalMaker",
                                                              "BreakoutMaker", "BandMaker"}
    assert snap["ceo"]["proposals"] > 0 and snap["track"]["history"]["trades"] > 0
    assert any(ev["kind"] == "knowledge" for ev in e.events)
    k = snap["knowledge"]
    assert k["xp"] > 0 and k["level"] == k["xp"] // 100 + 1 and k["recent"][0]["text"]
    assert k["xp"] == sum(k["counts"].values())
    assert (root / "brain" / "state.json").exists()   # training builds the firm's one real memory
    # the same history again teaches nothing new: no fake experience
    e2 = Engine(root)
    e2.start_training(balance=5000, speed=0)
    assert wait_for(lambda: e2.status == "stopped" and not e2.busy, 60)
    assert "تعلمت من كل" in e2.message and e2.snapshot()["knowledge"]["xp"] == k["xp"]
    book = e2.knowledge(kind="trade", limit=5)
    assert len(book["items"]) == 5 and all(it["kind"] == "trade" for it in book["items"])


def test_history_files_of_one_symbol_become_one_history(tmp_path):
    """Yearly files (data/dukascopy/EURUSD_H1_2019.csv, ..._2020.csv) are one continuous history, gold gets its own spec."""
    from firm.engine import Engine
    root = make_root(tmp_path)
    src = (ROOT / "data" / "EURUSD_H1_2017-2018.csv").read_text().strip().split("\n")
    rows = [",".join(["time"] + r.split(",")[1:]) if i == 0 else r for i, r in enumerate(src)]
    sub = root / "data" / "dukascopy"
    sub.mkdir(parents=True)
    (sub / "EURUSD_H1_2017.csv").write_text("\n".join(rows[:2600]) + "\n")
    (sub / "EURUSD_H1_2018.csv").write_text("\n".join([rows[0]] + rows[2500:]) + "\n")  # overlaps by 100 bars
    gold = [rows[0]] + [",".join([r.split(",")[0]] + [f"{float(x) * 1500:.2f}" for x in r.split(",")[1:5]] + r.split(",")[5:])
                        for r in rows[1:400]]
    (sub / "XAUUSD_H1_2017.csv").write_text("\n".join(gold) + "\n")
    sets = {s: (df, spec) for s, _, df, spec in Engine(root)._history(json.loads((root / "config.json").read_text()), None)}
    assert set(sets) == {"EURUSD", "XAUUSD"}
    eur = sets["EURUSD"][0]
    assert len(eur) == len(rows) - 1 and eur["time"].is_monotonic_increasing and not eur["time"].duplicated().any()
    assert sets["XAUUSD"][1].tick_size == 0.01


def test_engine_paper_trades_live_market_with_virtual_money(tmp_path):
    from firm.engine import Engine
    fake_mt5.reset(trade_mode=2)                       # even on a real account, paper sends no orders
    e = Engine(make_root(tmp_path))
    e.sleep = lambda s: (fake_mt5.advance(), e.stop_evt.is_set())[1]
    acc = {"name": "real", "kind": "real", "login": "1", "password": "x", "server": "JustMarkets-Live"}
    e.start_paper(acc, balance=2500)
    assert wait_for(lambda: e.snapshot()["track"].get("paper", {}).get("trades", 0) >= 2, 120)
    snap = e.snapshot()
    e.stop()
    assert snap["account"]["mode"] == "paper" and not snap["engine"]["real"]
    assert not fake_mt5.S.deals, "paper trading must never send an order to the broker"
    assert e.exam()[1][0][1].startswith("demo/paper trades")


def test_engine_mt5_demo_and_real_permission(tmp_path):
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
    # a real account without the owner's permission must be refused
    e3 = Engine(make_root(tmp_path))
    e3.start_mt5({**acc, "kind": "real"})
    assert wait_for(lambda: e3.status == "error") and "إذن" in e3.message
    # permission given, but the exam is not passed and the risk was not accepted
    e4 = Engine(make_root(tmp_path))
    e4.start_mt5({**acc, "kind": "real", "real_allowed": True, "capital": 300, "grant_id": "g1"})
    assert wait_for(lambda: e4.status == "error") and "امتحان" in e4.message
    # permission + amount + accepted risk: trades real money within the amount it was given
    fresh = tmp_path / "fresh"                         # a new brain: the old one already learned these bars
    fresh.mkdir()
    fake_mt5.reset(trade_mode=2)
    e5 = Engine(make_root(fresh))
    e5.sleep = lambda s: (fake_mt5.advance(), e5.stop_evt.is_set())[1]
    e5.start_mt5({**acc, "kind": "real", "real_allowed": True, "capital": 300, "grant_id": "g1",
                  "accept_unready": True})
    assert wait_for(lambda: e5.snapshot()["track"].get("real", {}).get("trades", 0) >= 1, 120)
    snap = e5.snapshot()
    e5.stop()
    assert snap["engine"]["real"] and snap["engine"]["budget"]["capital"] == 300
    recs = e5.company.track["real"]
    assert all(r.get("grant") == "g1" for r in recs)
    assert all(abs(r["profit"]) < 300 * 0.05 for r in recs)   # risk sized on the 300 given, not the 1000 balance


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
    with pytest.raises(ValueError):
        s.grant_real(a["id"], 100, False)              # demo accounts cannot get real-money permission
    r = s.add({"login": "77", "password": "pw", "server": "JustMarkets-Live", "kind": "real"})
    g = s.grant_real(r["id"], 250, True)
    assert g["real_allowed"] and g["capital"] == 250 and "grant_id" not in g
    assert s.update(r["id"], {"name": "renamed"})["real_allowed"]           # renaming keeps it
    assert not s.update(r["id"], {"login": "78"})["real_allowed"]          # another account loses it
    s.grant_real(r["id"], 250, True)
    assert not s.revoke_real(r["id"])["real_allowed"]
    s.delete(a["id"])
    s.delete(r["id"])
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
        k = json.load(urllib.request.urlopen(base + "/api/knowledge?limit=5"))
        assert k["level"] == 1 and k["items"] == []
        st = json.load(urllib.request.urlopen(base + "/api/state"))
        assert st["knowledge"]["per_level"] == 100 and st["engine"]["real"] is False
        bad = urllib.request.Request(base + "/api/stop", method="POST", headers={"Origin": "http://evil.example"}, data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as ex:
            urllib.request.urlopen(bad)
        assert ex.value.code == 403
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/../config.json")
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- MetaApi (MT5 in the cloud, for phones)
def test_metaapi_broker_talks_like_mt5(tmp_path):
    import fake_metaapi
    from firm.broker_metaapi import MetaApiBroker
    api = fake_metaapi.FakeMetaApi()
    try:
        cfg, _ = cfg_for(tmp_path, metaapi_base=api.url, metaapi_market=api.url)
        acc = {"platform": "metaapi", "metaapi_id": fake_metaapi.ACCOUNT, "token": fake_metaapi.TOKEN, "region": "london"}
        with pytest.raises(ConnectionError, match="401"):
            MetaApiBroker(cfg).connect({**acc, "token": "wrong"})
        with pytest.raises(ConnectionError, match="Account ID"):
            MetaApiBroker(cfg).connect({**acc, "metaapi_id": "nope"})
        b = MetaApiBroker(cfg)
        b.connect(acc)
        a = b.account()
        assert a["mode"] == "demo" and a["login"] == 2001234567 and a["balance"] == 1000
        s = b.spec("EURUSD")
        assert s.tick_size == 0.00001 and s.tick_value == 1.0 and s.digits == 5
        with pytest.raises(ValueError):
            b.spec("XAUUSD")
        # 2500 bars need 3 calls of at most 1000; the bar still forming is left out; broker time like MT5
        df = b.bars("EURUSD", "H1", 2500)
        candle_calls = [c for c in api.calls if "candles" in c[1]]
        assert len(df) == 2500 and len(candle_calls) == 3
        assert df["time"].is_monotonic_increasing and not df["time"].duplicated().any()
        assert df["close"].iloc[-1] == api.candles[-2]["close"]          # last CLOSED bar
        assert (df["time"].iloc[-1] - pd_ts(api.candles[-2]["time"])).total_seconds() == 2 * 3600
        assert set(df.columns) >= {"time", "open", "high", "low", "close", "spread"}
        # within the same hour nothing new can have closed: no extra request
        b.bars("EURUSD", "H1", 600)
        assert len([c for c in api.calls if "candles" in c[1]]) == 3
        bid, ask = b.quote("EURUSD")
        assert ask > bid
        pid = b.open_position("EURUSD", 1, 0.05, bid - 0.002, bid + 0.004, "firm test")
        assert isinstance(pid, int)
        pos = b.my_positions()
        assert [p.identifier for p in pos] == [pid] and pos[0].type == 0 and pos[0].volume == 0.05
        assert b.closed_trades([pid]) == []                               # still open
        api.close(pid, 12.0)
        (t, profit, when), = b.closed_trades([pid])
        assert t == pid and abs(profit - (12.0 - 0.5 - 0.5 - 0.1)) < 1e-9 and when is not None
    finally:
        api.stop()


def pd_ts(x):
    import pandas as pd
    return pd.Timestamp(x)


def test_metaapi_finds_suffixed_symbols_on_a_real_account(tmp_path):
    """Real JustMarkets accounts call EURUSD 'EURUSD.m': the firm still says EURUSD, the broker sends EURUSD.m."""
    import fake_metaapi
    from firm.broker_metaapi import MetaApiBroker
    from firm.brokers import pick_symbol
    assert pick_symbol("EURUSD", ["EURUSDT", "EURUSD.m"]) == "EURUSD.m"
    assert pick_symbol("EURUSD", ["EURUSD", "EURUSD.m"]) == "EURUSD"
    assert pick_symbol("EURUSD", ["EURUSDCHF"]) is None
    assert pick_symbol("XAUUSD", ["XAUUSDm", "XAUUSD.ecn"]) == "XAUUSDm"
    assert pick_symbol("XAUUSD", ["GOLD.m"]) == "GOLD.m"
    api = fake_metaapi.FakeMetaApi("ACCOUNT_TRADE_MODE_REAL", suffix=".m")
    try:
        cfg, _ = cfg_for(tmp_path, metaapi_base=api.url, metaapi_market=api.url)
        b = MetaApiBroker(cfg)
        b.connect({"metaapi_id": fake_metaapi.ACCOUNT, "token": fake_metaapi.TOKEN, "region": "london"})
        assert b.account()["mode"] == "real"
        assert b.spec("EURUSD").digits == 5 and b.names == {"EURUSD": "EURUSD.m"}
        assert len(b.bars("EURUSD", "H1", 300)) == 300
        bid, ask = b.quote("EURUSD")
        pid = b.open_position("EURUSD", -1, 0.01, ask + 0.002, ask - 0.004, "first real")
        assert pid is not None and api.positions[str(pid)]["symbol"] == "EURUSD.m"
        pos, = b.my_positions()
        assert pos.symbol == "EURUSD" and pos.type == 1                  # the firm's own name again
    finally:
        api.stop()


def test_engine_starts_real_money_only_with_permission(tmp_path):
    import fake_metaapi
    from firm.engine import Engine
    api = fake_metaapi.FakeMetaApi("ACCOUNT_TRADE_MODE_REAL", suffix=".m")
    try:
        root = make_root(tmp_path)
        cfg = json.loads((root / "config.json").read_text())
        cfg.update(metaapi_base=api.url, metaapi_market=api.url)
        (root / "config.json").write_text(json.dumps(cfg))
        acc = {"name": "real", "kind": "real", "login": "2001234567", "server": "JustMarkets-Live",
               "platform": "metaapi", "metaapi_id": fake_metaapi.ACCOUNT, "token": fake_metaapi.TOKEN, "region": "london"}
        r = Engine(root).test_account(acc)
        assert r["mode"] == "real" and r["missing_symbols"] == [] and r["names"] == {"EURUSD": "EURUSD.m"}
        e = Engine(root)
        e.start_mt5(acc)                                                  # no permission yet
        assert wait_for(lambda: e.status == "error") and "إذن" in e.message and not e.real
        e2 = Engine(root)
        e2.start_mt5({**acc, "real_allowed": True, "capital": 50, "accept_unready": True, "grant_id": "g1"})
        assert wait_for(lambda: e2.status == "running", 60)
        assert e2.real and e2.budget["capital"] == 50
        e2.stop()
    finally:
        api.stop()


def test_engine_trades_through_metaapi(tmp_path):
    import fake_metaapi
    from firm.engine import Engine
    api = fake_metaapi.FakeMetaApi()
    try:
        root = make_root(tmp_path)
        cfg = json.loads((root / "config.json").read_text())
        cfg.update(metaapi_base=api.url, metaapi_market=api.url)
        (root / "config.json").write_text(json.dumps(cfg))
        e = Engine(root)
        acc = {"name": "phone", "kind": "demo", "login": "2001234567", "server": "JustMarkets-Demo",
               "platform": "metaapi", "metaapi_id": fake_metaapi.ACCOUNT, "token": fake_metaapi.TOKEN, "region": "london"}
        r = e.test_account(acc)
        assert r["mode"] == "demo" and r["kind_matches"] and r["missing_symbols"] == []
        e.start_mt5(acc)
        assert wait_for(lambda: e.status == "running" and (e.account or {}).get("login") == 2001234567, 60)
        e.stop()
        assert e.status == "stopped"
        # a real account saved as demo is refused, exactly like with the MT5 terminal
        api.trade_mode = "ACCOUNT_TRADE_MODE_REAL"
        e2 = Engine(root)
        e2.start_mt5(acc)
        assert wait_for(lambda: e2.status == "error") and "حقيقي" in e2.message
    finally:
        api.stop()


def test_account_store_keeps_metaapi_token_secret(tmp_path):
    from firm.accounts import AccountStore
    s = AccountStore(tmp_path / "accounts.json")
    a = s.add({"login": "2001234567", "server": "JustMarkets-Demo", "kind": "demo", "platform": "metaapi",
               "metaapi_id": "1eda642a-a9a3", "region": "london", "token": "tok-secret"})
    assert a["platform"] == "metaapi" and a["has_token"] and "token" not in a
    assert "tok-secret" not in json.dumps(s.list())
    s.update(a["id"], {"name": "phone", "token": ""})
    assert s.get(a["id"])["token"] == "tok-secret"                  # empty field keeps the old token
    with pytest.raises(ValueError):
        s.add({"login": "1", "server": "x", "kind": "demo", "platform": "metaapi", "metaapi_id": "a", "token": ""})
    with pytest.raises(ValueError):
        s.add({"login": "1", "server": "x", "kind": "demo", "platform": "metaapi", "metaapi_id": "a", "token": "t",
               "region": "mars"})
