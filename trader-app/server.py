#!/usr/bin/env python3
"""Gezeiten: which sector ETF has the better momentum, where the money goes, and which stocks inside the strong ETFs
beat their ETF. A small local web app, standard library only.

    python3 trader-app/server.py                 # http://127.0.0.1:8765
    python3 trader-app/server.py --port 9000 --open
    python3 trader-app/server.py --offline FOLDER    # saved <SYM>-2y1d.json files instead of Yahoo

It serves one page and a small JSON API on 127.0.0.1 only. It reads Yahoo and State Street and shows numbers:
nothing in here can trade.
"""

import argparse
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sectors  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = {"/": ("rotation.html", "text/html"), "/index.html": ("rotation.html", "text/html"),
         "/rot.js": ("rot.js", "text/javascript"), "/rot.css": ("rot.css", "text/css")}


class App(object):
    def __init__(self, cache_dir=None, offline=None):
        self.source = sectors.Source(offline=offline, cache_dir=cache_dir)
        self.daily = sectors.Daily(self.source)
        self.long = sectors.Daily(self.source, ttl=3600, rng="10y")        # the VIX history for its percentile

    def get(self, path, q):
        one = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
        if path == "/api/sectors":
            if one("fresh"):
                self.daily.drop()
                self.long.drop()
            return sectors.overview(self.daily, self.long)
        if path == "/api/sector":
            etf = one("etf", "").upper()
            if etf not in sectors.NAMES:
                raise sectors.AppError("unknown sector ETF %r" % etf)
            return sectors.sector_stocks(self.source, self.daily, etf, one("universe", 40))
        if path == "/api/odds":
            with open(os.path.join(HERE, "static", "odds.json"), encoding="utf-8") as fh:
                return json.load(fh)
        raise sectors.AppError("no such endpoint")


def make_handler(app, port):
    allowed = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class H(BaseHTTPRequestHandler):
        server_version = "gezeiten"

        def log_message(self, fmt, *args):
            if os.environ.get("GEZEITEN_LOG"):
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

        def do_GET(self):
            # a page on another site must not drive this app (DNS rebinding)
            if self.headers.get("Host", "") not in allowed:
                return self._send(403, {"error": "bad host"})
            u = urlparse(self.path)
            if u.path in FILES:
                name, ctype = FILES[u.path]
                with open(os.path.join(HERE, "static", name), "rb") as fh:
                    return self._send(200, fh.read(), ctype)
            try:
                self._send(200, app.get(u.path, parse_qs(u.query)))
            except sectors.AppError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:  # keep the server alive, say what broke
                self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description="Gezeiten: sector momentum, money flow and VIX in the browser")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--trader-dir", default="trader", help="where the downloaded charts are cached (in its cache folder)")
    ap.add_argument("--offline", help="folder with <SYM>-2y1d.json(.gz) files instead of Yahoo")
    ap.add_argument("--open", action="store_true", help="open the browser")
    a = ap.parse_args(argv)
    app = App(os.path.join(a.trader_dir, "cache"), a.offline)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(app, a.port))
    url = "http://127.0.0.1:%d" % a.port
    print("Gezeiten on %s  (Ctrl+C stops it)" % url)
    if a.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
