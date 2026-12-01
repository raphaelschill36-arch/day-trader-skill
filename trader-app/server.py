#!/usr/bin/env python3
"""trader-app: a local backtest and paper-trading app. Standard library only.

    python3 trader-app/server.py                     # http://127.0.0.1:8765
    python3 trader-app/server.py --port 9000 --open
    python3 trader-app/server.py --offline tests/fixtures/trader-timemachine --now "2026-10-19 10:50"

It serves one page and a small JSON API on 127.0.0.1 only. The page runs the
opening-range backtest, parameter sweeps and the time machine, and keeps a
paper account in trader/paper.json. Nothing here can place a real order:
there is no broker code in this app, on purpose.
"""

import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 1 << 20


class App(object):
    def __init__(self, trader_dir, offline=None, now=None):
        self.trader_dir = trader_dir
        self.data = engine.Data(offline=offline, cache_dir=os.path.join(trader_dir, "cache"), now=now)
        self.paper = engine.Paper(os.path.join(trader_dir, "paper.json"), self.data)
        self.lock = threading.Lock()

    def get(self, path, q):
        one = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
        if path == "/api/bars":
            return engine.day_bars(self.data, one("symbol", "SPY"), one("date"))
        if path == "/api/paper":
            with self.lock:
                return self.paper.state()
        if path == "/api/pipeline":
            return engine.import_pipeline(self.trader_dir)
        if path == "/api/info":
            return {"paper": True, "offline": bool(self.data.offline), "defaults": engine.DEFAULTS,
                    "limits": engine.PAPER_LIMITS}
        raise engine.AppError("no such endpoint")

    def post(self, path, b):
        if path == "/api/backtest":
            return engine.backtest(self.data, b)
        if path == "/api/sweep":
            return engine.sweep(self.data, b.get("params") or b, b.get("target_rs"), b.get("stop_rules"))
        if path == "/api/timemachine":
            return engine.time_machine(self.data, b.get("plan") or {}, b.get("replays", 10000),
                                       b.get("seed", 19), b.get("until"))
        with self.lock:
            if path == "/api/paper/preview":
                return self.paper.place(b, confirm=False)
            if path == "/api/paper/place":
                if str(b.get("reply", "")).strip().lower() not in ("yes", "ja", "y"):
                    raise engine.AppError("type yes to place this paper order")
                return self.paper.place(b, confirm=True)
            if path == "/api/paper/cancel":
                return self.paper.cancel(str(b.get("id")))
            if path == "/api/paper/close":
                return self.paper.close(str(b.get("id")))
            if path == "/api/paper/limits":
                return self.paper.set_limits(b)
            if path == "/api/paper/reset":
                if b.get("reply") != "reset":
                    raise engine.AppError("type reset to wipe the paper account")
                self.paper.reset()
                return {"ok": True}
        raise engine.AppError("no such endpoint")


def make_handler(app, port):
    allowed = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class H(BaseHTTPRequestHandler):
        server_version = "trader-app"

        def log_message(self, fmt, *args):
            if os.environ.get("TRADER_APP_LOG"):
                sys.stderr.write("%s\n" % (fmt % args))

        def _send(self, code, body, ctype="application/json"):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self'; img-src 'self' data:; connect-src 'self'")
            self.end_headers()
            self.wfile.write(raw)

        def _guard(self):
            # a page on another site must not drive this app (DNS rebinding, cross-site posts)
            if self.headers.get("Host", "") not in allowed:
                self._send(403, {"error": "bad host"})
                return False
            origin = self.headers.get("Origin")
            if origin and origin.replace("http://", "") not in allowed:
                self._send(403, {"error": "bad origin"})
                return False
            return True

        def do_GET(self):
            if not self._guard():
                return
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._file("index.html", "text/html")
            if u.path in ("/app.js", "/app.css"):
                return self._file(u.path[1:], "text/javascript" if u.path.endswith("js") else "text/css")
            try:
                self._send(200, app.get(u.path, parse_qs(u.query)))
            except engine.AppError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:  # keep the server alive, say what broke
                self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})

        def _file(self, name, ctype):
            with open(os.path.join(HERE, "static", name), "rb") as fh:
                self._send(200, fh.read(), ctype)

        def do_POST(self):
            if not self._guard():
                return
            if "application/json" not in self.headers.get("Content-Type", ""):
                return self._send(415, {"error": "send JSON"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    return self._send(413, {"error": "body too large"})
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._send(400, {"error": "the body is not a JSON object"})
            try:
                self._send(200, app.post(urlparse(self.path).path, body))
            except engine.AppError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description="trader-app: backtest and paper trading in the browser")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--trader-dir", default="trader", help="where paper.json and the chart cache live")
    ap.add_argument("--offline", help="folder with <SYM>-60d5m.json(.gz) files instead of Yahoo")
    ap.add_argument("--now", help='pin the clock, New York time, e.g. "2026-10-19 10:50"')
    ap.add_argument("--open", action="store_true", help="open the browser")
    a = ap.parse_args(argv)
    app = App(a.trader_dir, a.offline, a.now)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(app, a.port))
    url = "http://127.0.0.1:%d" % a.port
    print("trader-app on %s  (paper trading only, Ctrl+C stops it)" % url)
    if a.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
