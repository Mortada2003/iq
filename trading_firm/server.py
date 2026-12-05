"""3D dashboard for the trading firm.

    python server.py            then open http://127.0.0.1:8765

Everything stays on your computer: the server only listens on 127.0.0.1,
and saved accounts live in accounts.json next to this file.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from firm.accounts import AccountStore
from firm.engine import Engine, money

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
mimetypes.add_type("text/javascript", ".js")


class App:
    def __init__(self, root=ROOT):
        self.engine = Engine(root)
        self.accounts = AccountStore(Path(root) / "accounts.json")

    def handle(self, method: str, path: str, query: dict, body: dict):
        parts = [p for p in path.split("/") if p][1:]  # drop "api"
        e, acc = self.engine, self.accounts
        if parts == ["state"] and method == "GET":
            return e.snapshot(int(query.get("since", ["0"])[0] or 0))
        if parts == ["accounts"]:
            if method == "GET":
                return {"accounts": acc.list()}
            if method == "POST":
                return {"account": acc.add(body)}
        if len(parts) >= 2 and parts[0] == "accounts":
            aid = parts[1]
            if len(parts) == 2 and method == "PUT":
                return {"account": acc.update(aid, body)}
            if len(parts) == 2 and method == "DELETE":
                acc.delete(aid)
                return {"ok": True}
            if parts[2:] == ["test"] and method == "POST":
                return {"result": e.test_account(acc.get(aid))}
            if parts[2:] == ["start"] and method == "POST":
                e.start_mt5(acc.get(aid))
                return {"ok": True}
            if parts[2:] == ["paper"] and method == "POST":
                e.start_paper(acc.get(aid), body.get("balance", 1000))
                return {"ok": True}
            if parts[2:] == ["real"] and method == "POST":
                capital = money(body.get("capital"))
                ok, checks = e.exam()
                if not ok and not body.get("accept_unready"):
                    raise ValueError("الشركة بعدها ما نجحت بالامتحان. إذا تريد تعطيها إذن هسه لازم توافق على المخاطرة.")
                return {"account": acc.grant_real(aid, capital, not ok)}
            if parts[2:] == ["real"] and method == "DELETE":
                if e.busy and e.real and e.account and str(e.account.get("login")) == acc.get(aid)["login"]:
                    e.stop()
                return {"account": acc.revoke_real(aid)}
        if parts == ["training", "start"] and method == "POST":
            account = acc.get(body["account"]) if body.get("account") else None
            e.start_training(body.get("balance", 1000), body.get("speed", 20), account)
            return {"ok": True}
        if parts == ["knowledge"] and method == "GET":
            q = {k: v[0] for k, v in query.items()}
            return e.knowledge(q.get("agent", ""), q.get("kind", ""), int(q.get("before") or 0),
                               int(q.get("limit") or 200))
        if parts == ["stop"] and method == "POST":
            threading.Thread(target=e.stop, daemon=True).start()
            return {"ok": True}
        raise LookupError("not found")


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, payload, ctype="application/json; charset=utf-8"):
            data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _api(self, method):
            u = urlparse(self.path)
            body = {}
            if method in ("POST", "PUT"):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            try:
                self._send(200, app.handle(method, u.path, parse_qs(u.query), body))
            except LookupError as ex:
                self._send(404, {"error": str(ex).strip("'")})
            except ImportError:
                self._send(400, {"error": "مكتبة MetaTrader5 غير موجودة. تشتغل بس على ويندوز: pip install MetaTrader5"})
            except Exception as ex:
                self._send(400, {"error": str(ex)})

        def _static(self):
            rel = urlparse(self.path).path.lstrip("/") or "index.html"
            f = (WEB / rel).resolve()
            if WEB not in f.parents and f != WEB or not f.is_file():
                return self._send(404, {"error": "not found"})
            self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")

        def _origin_ok(self):
            # block other websites from driving the bot through your browser
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            return origin is None or urlparse(origin).netloc == host

        def do_GET(self):
            if self.path.startswith("/api/"):
                return self._api("GET")
            self._static()

        def do_POST(self):
            if not self._origin_ok():
                return self._send(403, {"error": "forbidden"})
            self._api("POST")

        def do_PUT(self):
            if not self._origin_ok():
                return self._send(403, {"error": "forbidden"})
            self._api("PUT")

        def do_DELETE(self):
            if not self._origin_ok():
                return self._send(403, {"error": "forbidden"})
            self._api("DELETE")

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app = App()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(app))
    url = f"http://127.0.0.1:{a.port}"
    print(f"Trading firm dashboard: {url}   (Ctrl+C to quit)")
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.engine.stop()
        srv.server_close()


if __name__ == "__main__":
    main()
