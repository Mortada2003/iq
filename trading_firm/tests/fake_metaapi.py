"""A small stand-in for MetaApi's REST API (same paths and fields as metaapi.cloud), for the tests.

Candles are the real EURUSD hours from data/, shifted so the last closed bar ends just now.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DATA = Path(__file__).resolve().parent.parent / "data" / "EURUSD_H1_2017-2018.csv"
TOKEN, ACCOUNT = "test-token", "acc-1"
ISO = "%Y-%m-%dT%H:%M:%S.000Z"


class FakeMetaApi:
    def __init__(self, trade_mode="ACCOUNT_TRADE_MODE_DEMO", suffix=""):
        self.suffix = suffix      # a real JustMarkets account names its symbols like EURUSD.m
        rows = [l.split(",") for l in DATA.read_text().strip().split("\n")[1:]]
        now = datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)
        first = now - timedelta(hours=len(rows))       # the last bar (first + n-1 hours) closed at `now`
        self.candles = [{"time": first + timedelta(hours=i), "open": float(r[1]), "high": float(r[2]),
                         "low": float(r[3]), "close": float(r[4])} for i, r in enumerate(rows)]
        # plus the bar that is still forming: a broker returns it, the firm must ignore it
        self.candles.append({**self.candles[-1], "time": now})
        self.trade_mode = trade_mode
        self.balance = 1000.0
        self.positions, self.deals, self.next_id = {}, {}, 5001
        self.calls = []
        self.lock = threading.Lock()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def stop(self):
        self.srv.shutdown()

    def price(self):
        c = self.candles[-1]["close"]
        return c, c + 0.00012

    def close(self, pid, profit):
        """The broker hit the position's stop or target."""
        with self.lock:
            p = self.positions.pop(str(pid))
            self.balance += profit
            t = datetime.now(timezone.utc).replace(tzinfo=None)
            self.deals[str(pid)] = [
                {"id": "1", "type": "DEAL_TYPE_BUY", "entryType": "DEAL_ENTRY_IN", "profit": 0, "commission": -0.5,
                 "swap": 0, "time": p["time"], "brokerTime": p["time"].replace("T", " ").replace("Z", ""),
                 "positionId": str(pid)},
                {"id": "2", "type": "DEAL_TYPE_SELL", "entryType": "DEAL_ENTRY_OUT", "profit": profit, "commission": -0.5,
                 "swap": -0.1, "time": t.strftime(ISO), "brokerTime": t.strftime("%Y-%m-%d %H:%M:%S.000"),
                 "positionId": str(pid)}]

    def _handler(self):
        api = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _route(self, method):
                u = urlparse(self.path)
                api.calls.append((method, u.path))
                if self.headers.get("auth-token") != TOKEN:
                    return self._send(401, {"id": 1, "error": "UnauthorizedError", "message": "bad token"})
                prefix = f"/users/current/accounts/{ACCOUNT}"
                if not u.path.startswith(prefix):
                    return self._send(404, {"id": 1, "error": "NotFoundError", "message": "Account not found"})
                p = u.path[len(prefix):]
                if api.suffix:          # only the suffixed name exists on this account
                    if "/symbols/EURUSD/" in p:
                        return self._send(404, {"id": 1, "error": "NotFoundError", "message": "Specification not found"})
                    p = p.replace("/symbols/EURUSD" + api.suffix + "/", "/symbols/EURUSD/")
                if p == "/symbols":
                    return self._send(200, ["EURUSDT", "EURUSD" + api.suffix, "XAUUSD" + api.suffix, "GBPUSD" + api.suffix])
                with api.lock:
                    bid, ask = api.price()
                    if p == "/account-information":
                        eq = api.balance + sum(x["profit"] for x in api.positions.values())
                        return self._send(200, {"platform": "mt5", "broker": "JustMarkets", "currency": "USD",
                                                "server": "JustMarkets-Demo", "balance": api.balance, "equity": eq,
                                                "leverage": 500, "login": 2001234567, "type": api.trade_mode})
                    if p == "/symbols/EURUSD/specification":
                        return self._send(200, {"symbol": "EURUSD", "tickSize": 0.00001, "point": 0.00001, "digits": 5,
                                                "minVolume": 0.01, "maxVolume": 100, "volumeStep": 0.01,
                                                "stopsLevel": 0, "contractSize": 100000})
                    if p.startswith("/symbols/") and p.endswith("/specification"):
                        return self._send(404, {"id": 1, "error": "NotFoundError", "message": "Specification not found"})
                    if p == "/symbols/EURUSD/current-price":
                        return self._send(200, {"symbol": "EURUSD", "bid": bid, "ask": ask, "profitTickValue": 1.0,
                                                "lossTickValue": 1.0, "time": datetime.now(timezone.utc).strftime(ISO)})
                    if p == "/positions":
                        return self._send(200, list(api.positions.values()))
                    if p.startswith("/history-deals/position/"):
                        return self._send(200, api.deals.get(p.rsplit("/", 1)[1], []))
                    if p == "/trade" and method == "POST":
                        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                        if b["symbol"] != "EURUSD" + api.suffix:
                            return self._send(200, {"numericCode": 10013, "stringCode": "TRADE_RETCODE_INVALID",
                                                    "message": "Invalid symbol"})
                        pid = api.next_id
                        api.next_id += 1
                        buy = b["actionType"] == "ORDER_TYPE_BUY"
                        api.positions[str(pid)] = {
                            "id": pid, "type": "POSITION_TYPE_BUY" if buy else "POSITION_TYPE_SELL", "symbol": b["symbol"],
                            "magic": b.get("magic", 0), "openPrice": ask if buy else bid, "stopLoss": b.get("stopLoss"),
                            "takeProfit": b.get("takeProfit"), "volume": b["volume"], "profit": 0.0,
                            "comment": b.get("comment", ""), "time": datetime.now(timezone.utc).strftime(ISO)}
                        return self._send(200, {"numericCode": 10009, "stringCode": "TRADE_RETCODE_DONE",
                                                "message": "Request completed", "orderId": str(pid),
                                                "positionId": str(pid)})
                    if "/historical-market-data/symbols/EURUSD/timeframes/1h/candles" in p:
                        q = parse_qs(u.query)
                        limit = int(q.get("limit", ["1000"])[0])
                        assert limit <= 1000, "MetaApi allows at most 1000 candles per call"
                        cs = api.candles
                        if "startTime" in q:
                            start = datetime.strptime(q["startTime"][0], ISO)
                            cs = [c for c in cs if c["time"] <= start]
                        cs = cs[-limit:]
                        return self._send(200, [{"symbol": "EURUSD", "timeframe": "1h", "time": c["time"].strftime(ISO),
                                                 "brokerTime": (c["time"] + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S.000"),
                                                 "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"],
                                                 "tickVolume": 100, "spread": 12, "volume": 0} for c in cs])
                return self._send(404, {"id": 1, "error": "NotFoundError", "message": f"no route {p}"})

            def do_GET(self):
                self._route("GET")

            def do_POST(self):
                self._route("POST")

        return H
