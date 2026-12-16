"""MetaTrader 5 in the cloud through MetaApi (metaapi.cloud) - no Windows and no MT5 terminal needed.

MetaApi runs the MT5 terminal on its servers, logged in to your JustMarkets account. This adapter talks to it over
plain HTTPS (Python's standard library only), so the firm can run on any computer, including an Android phone
with Termux. Same interface as broker_mt5.MT5Broker: the firm cannot tell the difference.

Account fields used: metaapi_id (the account id from app.metaapi.cloud), token (your MetaApi API token, kept only
in accounts.json), region (e.g. new-york, london, singapore; shown next to the account at app.metaapi.cloud).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pandas as pd

from .models import SymbolSpec

TF = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m", "H1": "1h", "H4": "4h", "D1": "1d"}
MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
MODES = {"ACCOUNT_TRADE_MODE_DEMO": "demo", "ACCOUNT_TRADE_MODE_CONTEST": "contest", "ACCOUNT_TRADE_MODE_REAL": "real"}
DONE = {"TRADE_RETCODE_DONE", "TRADE_RETCODE_DONE_PARTIAL", "TRADE_RETCODE_PLACED", "TRADE_RETCODE_NO_CHANGES"}
OUT = {"DEAL_ENTRY_OUT", "DEAL_ENTRY_OUT_BY"}


def _when(s: str) -> pd.Timestamp:
    """MetaApi times: ISO UTC ('2024-01-02T03:00:00.000Z') or broker time ('2024-01-02 05:00:00.000')."""
    return pd.Timestamp(str(s).replace("Z", "")).tz_localize(None)


class MetaApiBroker:
    def __init__(self, cfg: dict, base: str = None, market: str = None):
        self.cfg = cfg
        self.magic = cfg["magic"]
        self.base, self.market = base, market   # tests point these at a fake server
        self.candles = {}                        # (symbol, timeframe) -> DataFrame of closed bars
        self._acct = (0.0, None)
        self.names = {}                          # firm's symbol -> this account's name for it (EURUSD -> EURUSD.m)

    # ------------------------------------------------------------------ http
    def _call(self, method: str, url: str, body: dict = None, tries: int = 4):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"auth-token": self.token, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(tries):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                try:
                    err = json.loads(e.read() or b"{}")
                except ValueError:
                    err = {}
                msg = err.get("message") or err.get("error") or e.reason
                if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1 and method == "GET":
                    time.sleep(2 * (attempt + 1))
                    continue
                if e.code == 401:
                    raise ConnectionError("MetaApi رفض التوكن (401). انسخ الـ API token من app.metaapi.cloud من جديد.")
                if e.code == 404:
                    raise LookupError(f"MetaApi: {msg} ({url.split('/accounts/')[-1]})")
                raise RuntimeError(f"MetaApi {e.code}: {msg}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if attempt < tries - 1 and method == "GET":
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ConnectionError(f"ما كدرت أوصل لـ MetaApi: {e}")

    def _get(self, path: str, **qs):
        q = ("?" + urllib.parse.urlencode(qs)) if qs else ""
        return self._call("GET", f"{self.base}/users/current/accounts/{self.account_id}{path}{q}")

    # ------------------------------------------------------------------ broker interface
    def connect(self, account: dict = None) -> None:
        a = account or {}
        self.token = str(a.get("token", "")).strip()
        self.account_id = str(a.get("metaapi_id", "")).strip()
        if not self.token or not self.account_id:
            raise ConnectionError("حساب MetaApi يحتاج رقم الحساب بـ MetaApi (Account ID) والتوكن (API token).")
        region = str(a.get("region") or "new-york").strip()
        domain = self.cfg.get("metaapi_domain", "agiliumtrade.ai")
        # metaapi_base / metaapi_market in config.json point somewhere else (a proxy, or the tests' fake server)
        self.base = self.base or self.cfg.get("metaapi_base") or f"https://mt-client-api-v1.{region}.{domain}"
        self.market = self.market or self.cfg.get("metaapi_market") or f"https://mt-market-data-client-api-v1.{region}.{domain}"
        try:
            self.account(fresh=True)
        except LookupError:
            raise ConnectionError("MetaApi ما لكى هذا الحساب. تأكد من الـ Account ID والمنطقة (region)، "
                                  "وإن الحساب Deployed (شغّال) بموقع app.metaapi.cloud.")

    def shutdown(self) -> None:
        self.candles.clear()

    def account(self, fresh: bool = False) -> dict:
        at, cached = self._acct
        if cached and not fresh and time.time() - at < 10:
            return dict(cached)
        a = self._get("/account-information")
        out = {"login": a.get("login"), "server": a.get("server", ""), "currency": a.get("currency", "USD"),
               "balance": float(a.get("balance", 0)), "equity": float(a.get("equity", 0)),
               "mode": MODES.get(a.get("type"), "real"), "leverage": a.get("leverage", 0)}
        self._acct = (time.time(), out)
        return dict(out)

    def _spec_of(self, name: str):
        try:
            return self._get(f"/symbols/{urllib.parse.quote(name)}/specification")
        except LookupError:
            return None

    def _sym(self, symbol: str) -> str:
        """This account's name for a symbol. Real accounts often add a suffix (EURUSD.m), found from the symbol list."""
        if symbol in self.names:
            return self.names[symbol]
        name = symbol if self._spec_of(symbol) else None
        if name is None:
            from .brokers import pick_symbol
            try:
                listed = self._get("/symbols") or []
            except LookupError:
                listed = []
            name = pick_symbol(symbol, [x.get("symbol") if isinstance(x, dict) else x for x in listed])
        if name is None:
            raise ValueError(f"الرمز {symbol} مو موجود بهذا الحساب. شوف اسمه الدقيق بـ MT5 (مثلاً EURUSD.m) "
                             f"واكتبه بالإعدادات.")
        if name != symbol:
            print(f"  {symbol} = {name} on this account")
        self.names[symbol] = name
        return name

    def spec(self, symbol: str) -> SymbolSpec:
        name = self._sym(symbol)
        s = self._spec_of(name)
        if not s:
            raise ValueError(f"MetaApi ما عطى مواصفات الرمز {name}.")
        p = self._get(f"/symbols/{urllib.parse.quote(name)}/current-price") or {}
        point = float(s.get("point") or s.get("tickSize"))
        return SymbolSpec(point=point, tick_size=float(s.get("tickSize") or point),
                          tick_value=float(p.get("profitTickValue") or p.get("lossTickValue") or 1.0),
                          volume_min=float(s.get("minVolume", 0.01)), volume_max=float(s.get("maxVolume", 100)),
                          volume_step=float(s.get("volumeStep", 0.01)), stops_level=int(s.get("stopsLevel") or 0),
                          digits=int(s.get("digits", 5)))

    def _fetch(self, symbol, timeframe, limit, start=None):
        qs = {"limit": int(limit)}
        if start is not None:
            qs["startTime"] = start.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        url = (f"{self.market}/users/current/accounts/{self.account_id}/historical-market-data/symbols/"
               f"{urllib.parse.quote(self._sym(symbol))}/timeframes/{TF[timeframe]}/candles?{urllib.parse.urlencode(qs)}")
        return self._call("GET", url) or []

    def bars(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        """Closed bars only, times in broker time like MT5. Asks MetaApi only when a new bar should have closed."""
        key = (symbol, timeframe)
        step = timedelta(minutes=MINUTES[timeframe])
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        df = self.candles.get(key)
        if df is not None and len(df) >= count and now < df.attrs["utc_last"] + 2 * step:
            return df.tail(count).reset_index(drop=True)
        rows, start = [], None
        need = count + 1 if df is None or len(df) < count else 5
        while need > 0:   # MetaApi gives at most 1000 candles a call, going backwards in time from startTime
            ask = min(1000, need)
            got = self._fetch(symbol, timeframe, ask, start)
            rows += got
            need -= len(got)
            if len(got) < ask:
                break
            start = min(_when(c["time"]) for c in got) - timedelta(seconds=1)
        new = pd.DataFrame([{"utc": _when(c["time"]), "time": _when(c.get("brokerTime") or c["time"]),
                             "open": float(c["open"]), "high": float(c["high"]), "low": float(c["low"]),
                             "close": float(c["close"]), "tick_volume": float(c.get("tickVolume", 0)),
                             "spread": float(c.get("spread", 0))} for c in rows])
        if len(new):
            new = new[new["utc"] + step <= now]     # the bar that is still forming is not closed yet
        if df is not None and len(new):
            new = pd.concat([df, new], ignore_index=True)
        elif df is not None:
            new = df
        if not len(new):
            return pd.DataFrame()
        new = new.drop_duplicates("utc").sort_values("utc").tail(max(count, 1000)).reset_index(drop=True)
        new.attrs["utc_last"] = new["utc"].iloc[-1]
        self.candles[key] = new
        return new.drop(columns="utc").tail(count).reset_index(drop=True)

    def quote(self, symbol: str):
        p = self._get(f"/symbols/{urllib.parse.quote(self._sym(symbol))}/current-price")
        return float(p["bid"]), float(p["ask"])

    def my_positions(self):
        out, back = [], {v: k for k, v in self.names.items()}
        for p in self._get("/positions") or []:
            if p.get("magic") != self.magic:
                continue
            out.append(NS(identifier=int(p["id"]) if str(p["id"]).isdigit() else p["id"], symbol=back.get(p["symbol"], p["symbol"]),
                          type=0 if p.get("type") == "POSITION_TYPE_BUY" else 1, volume=float(p["volume"]),
                          price_open=float(p["openPrice"]), sl=p.get("stopLoss"), tp=p.get("takeProfit"),
                          profit=float(p.get("profit", 0)), magic=p.get("magic"), comment=p.get("comment", "")))
        return out

    def open_position(self, symbol, direction, volume, sl, tp, comment=""):
        s = self.spec(symbol)
        bid, ask = self.quote(symbol)
        price = ask if direction > 0 else bid
        min_gap = (s.stops_level + 1) * s.point
        if abs(price - sl) < min_gap or abs(tp - price) < min_gap:
            print(f"  ! stop too close for broker rules ({symbol})")
            return None
        body = {"actionType": "ORDER_TYPE_BUY" if direction > 0 else "ORDER_TYPE_SELL", "symbol": self._sym(symbol),
                "volume": float(volume), "stopLoss": round(sl, s.digits), "takeProfit": round(tp, s.digits),
                "comment": comment[:26], "magic": self.magic}
        try:
            r = self._call("POST", f"{self.base}/users/current/accounts/{self.account_id}/trade", body, tries=1)
        except Exception as e:
            print(f"  ! order failed: {e}")
            return None
        if (r or {}).get("stringCode") not in DONE:
            print(f"  ! order rejected: {(r or {}).get('stringCode')} {(r or {}).get('message', '')}")
            return None
        pid = r.get("positionId") or r.get("orderId")
        self._acct = (0.0, None)
        return int(pid) if str(pid).isdigit() else pid

    def closed_trades(self, tickets: list) -> list:
        """For tracked positions that are no longer open: [(ticket, net_profit, close_time)]."""
        open_ids = {str(p.identifier) for p in self.my_positions()}
        out = []
        for t in tickets:
            if str(t) in open_ids:
                continue
            deals = self._get(f"/history-deals/position/{t}") or []
            outs = [d for d in deals if d.get("entryType") in OUT]
            if not outs:
                continue
            profit = sum(float(d.get("profit") or 0) + float(d.get("commission") or 0) + float(d.get("swap") or 0)
                         for d in deals)
            out.append((t, profit, max(_when(d.get("brokerTime") or d["time"]) for d in outs)))
        return out
