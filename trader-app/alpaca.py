"""Alpaca PAPER broker adapter for the trader-app. Standard library only.

Paper only, by construction: the base URL is a constant, and the only other
host accepted is 127.0.0.1 (for the tests' fake broker). Keys come from the
environment (ALPACA_KEY_ID, ALPACA_SECRET_KEY), never from files or the chat.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

PAPER_BASE = "https://paper-api.alpaca.markets"


class AlpacaError(Exception):
    pass


class Alpaca(object):
    def __init__(self, key=None, secret=None, base=None, timeout=15):
        self.key = key or os.environ.get("ALPACA_KEY_ID", "")
        self.secret = secret or os.environ.get("ALPACA_SECRET_KEY", "")
        self.base = (base or PAPER_BASE).rstrip("/")
        host = urllib.parse.urlparse(self.base).hostname
        if self.base != PAPER_BASE and host != "127.0.0.1":
            raise AlpacaError("only the Alpaca paper endpoint is allowed")
        self.timeout = timeout

    @property
    def configured(self):
        return bool(self.key and self.secret)

    def _call(self, method, path, body=None):
        if not self.configured:
            raise AlpacaError("set ALPACA_KEY_ID and ALPACA_SECRET_KEY (paper keys) before starting the app")
        data = None if body is None else json.dumps(body).encode("utf-8")
        rq = urllib.request.Request(self.base + path, data, method=method, headers={
            "APCA-API-KEY-ID": self.key, "APCA-API-SECRET-KEY": self.secret,
            "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(rq, timeout=self.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8", "replace")).get("message")
            except Exception:
                msg = None
            raise AlpacaError("Alpaca said HTTP %d%s" % (e.code, ": %s" % msg if msg else ""))
        except (urllib.error.URLError, OSError) as e:
            raise AlpacaError("could not reach Alpaca: %s" % getattr(e, "reason", e))
        except ValueError:
            raise AlpacaError("Alpaca returned something that is not JSON")

    def account(self):
        return self._call("GET", "/v2/account")

    def positions(self):
        return self._call("GET", "/v2/positions")

    def orders(self, limit=50):
        return self._call("GET", "/v2/orders?status=all&limit=%d&direction=desc" % limit)

    def place_bracket(self, o):
        """o: the app's order dict (symbol, side, qty, type, entry, stop, target)."""
        body = {"symbol": o["symbol"], "qty": str(int(o["qty"])), "side": o["side"], "type": o["type"],
                "time_in_force": "day", "order_class": "bracket",
                "take_profit": {"limit_price": "%.2f" % o["target"]},
                "stop_loss": {"stop_price": "%.2f" % o["stop"]},
                "client_order_id": "app-" + o["id"]}
        if o["type"] == "limit":
            body["limit_price"] = "%.2f" % o["entry"]
        return self._call("POST", "/v2/orders", body)

    def cancel(self, order_id):
        return self._call("DELETE", "/v2/orders/" + urllib.parse.quote(str(order_id), safe=""))

    def close_position(self, symbol):
        return self._call("DELETE", "/v2/positions/" + urllib.parse.quote(symbol, safe="") + "?cancel_orders=true")

    def close_all(self):
        return self._call("DELETE", "/v2/positions?cancel_orders=true")
