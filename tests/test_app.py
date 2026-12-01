import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

from _load import load, FIX, ROOT

engine = load("trader-app", "engine")
server = load("trader-app", "server")

OFFLINE = os.path.join(FIX, "trader-timemachine")
NOW = "2026-10-19 10:50"


def data():
    return engine.Data(offline=OFFLINE, now=NOW)


class Backtest(unittest.TestCase):
    def test_orb_long_tsla(self):
        r = engine.backtest(data(), {"symbols": "TSLA"})
        s = r["summary"]
        self.assertEqual(s["sessions"], 59)
        self.assertEqual(s["trades"], len(r["trades"]))
        self.assertEqual(s["target"] + s["stop"] + s["flat"], s["trades"])
        self.assertEqual(len(s["equity"]), s["trades"] + 1)
        self.assertAlmostEqual(s["equity"][-1] - s["equity"][0], s["net"], places=1)

    def test_costs_only_hurt(self):
        free = engine.backtest(data(), {"symbols": "TSLA", "slippage_bps": 0})["summary"]
        paid = engine.backtest(data(), {"symbols": "TSLA", "slippage_bps": 10,
                                        "commission_per_share": 0.01, "commission_min": 1})["summary"]
        self.assertLess(paid["net"], free["net"])
        self.assertEqual(free["costs"], 0)

    def test_no_look_ahead_trade_fields(self):
        for t in engine.backtest(data(), {"symbols": "TSLA"})["trades"]:
            self.assertLess(t["stop"], t["entry"])
            self.assertGreater(t["target"], t["entry"])
            self.assertLessEqual(t["qty"] * t["risk_per_share"], 50.0 + 1e-6)

    def test_short_and_both(self):
        both = engine.backtest(data(), {"symbols": "TSLA", "side": "both"})["summary"]["trades"]
        long_ = engine.backtest(data(), {"symbols": "TSLA", "side": "long"})["summary"]["trades"]
        self.assertGreaterEqual(both, long_)

    def test_bad_input(self):
        for bad in ({"symbols": ""}, {"or_minutes": 7}, {"stop_rule": "x"}, {"flat_by": "09:40"},
                    {"symbols": "BAD SYM!"}, {"target_r": "abc"}):
            with self.assertRaises(engine.AppError, msg=str(bad)):
                engine.backtest(data(), bad)

    def test_sweep(self):
        r = engine.sweep(data(), {"symbols": "TSLA"}, [1, 2], ["or_mid"])
        self.assertEqual(len(r["cells"]), 2)

    def test_time_machine_matches_the_skill(self):
        plan = {"symbol": "TSLA", "date": "2026-10-19", "entry": 364.18, "stop": 358.32, "target": 370.04,
                "entry_time": "10:15 AM"}
        r = engine.time_machine(data(), plan, replays=2000)
        self.assertEqual(r["mc"]["replays"], 2000)
        self.assertIn("verdict", r)


class Paper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = engine.Paper(os.path.join(self.dir, "paper.json"), data())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def good(self, qty=5):
        meta, bars, _ = self.p.data.bars("TSLA")
        px = float(meta.get("regularMarketPrice") or bars[-1]["c"])
        return {"symbol": "TSLA", "qty": qty, "stop": round(px - 5, 2), "target": round(px + 6, 2)}

    ORDER = {"symbol": "TSLA", "qty": 8, "stop": 358.32, "target": 370.04}

    def test_preview_does_not_place(self):
        r = self.p.place(dict(self.ORDER, qty=7, target=372.0))
        self.assertFalse(r["placed"])
        self.assertEqual(self.p.load()["orders"], [])

    def test_blocked_order_is_never_placed(self):
        r = self.p.place(self.ORDER, confirm=True)   # 1R is not met at the live price, max loss too
        if not r["pass"]:
            self.assertFalse(r["placed"])
            self.assertEqual(self.p.load()["orders"], [])

    def test_place_and_close(self):
        o = self.good()
        r = self.p.place(o, confirm=True)
        self.assertTrue(r["placed"], r["checks"])
        self.assertEqual(self.p.load()["orders"][0]["status"], "open")
        oid = r["order"]["id"]
        self.p.close(oid)
        st = self.p.state(refresh=False)
        self.assertEqual(st["closed"], 1)
        self.assertEqual(st["limits"]["budget"] + st["realized"], st["cash"])

    def test_shorts_blocked_by_default(self):
        r = self.p.place(dict(symbol="TSLA", side="sell", qty=5, stop=370, target=358))
        self.assertFalse(r["pass"])

    def test_daily_trade_limit(self):
        self.p.set_limits({"max_trades_per_day": 1})
        o = self.good()
        self.assertTrue(self.p.place(o, confirm=True)["placed"])
        self.assertFalse(self.p.place(o, confirm=True)["placed"])


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.app = server.App(cls.dir, OFFLINE, NOW)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.app, 0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = server.make_handler(cls.app, cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.dir)

    def req(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        rq = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path),
                                    None if body is None else json.dumps(body).encode(), h)
        try:
            with urllib.request.urlopen(rq) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page_and_api(self):
        code, body = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"PAPER", body)
        code, body = self.req("/api/backtest", {"symbols": "TSLA"})
        self.assertEqual(code, 200)
        self.assertGreater(json.loads(body)["summary"]["trades"], 0)

    def test_errors_are_400(self):
        self.assertEqual(self.req("/api/backtest", {"or_minutes": 7})[0], 400)
        self.assertEqual(self.req("/api/nope")[0], 400)

    def test_foreign_host_and_origin_refused(self):
        self.assertEqual(self.req("/api/info", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req("/api/paper/reset", {"reply": "reset"},
                                  {"Origin": "http://evil.example"})[0], 403)

    def test_placing_needs_yes(self):
        meta, bars, _ = self.app.data.bars("TSLA")
        px = float(meta.get("regularMarketPrice") or bars[-1]["c"])
        o = {"symbol": "TSLA", "qty": 5, "stop": round(px - 5, 2), "target": round(px + 6, 2)}
        self.assertEqual(self.req("/api/paper/place", o)[0], 400)
        self.assertEqual(self.req("/api/paper/place", dict(o, reply="yes"))[0], 200)

    def test_no_broker_code(self):
        for f in ("engine.py", "server.py"):
            with open(os.path.join(ROOT, "trader-app", f), encoding="utf-8") as fh:
                src = fh.read().lower()
            for bad in ("alpaca", "api_key", "secret", "place_stock_order"):
                self.assertNotIn(bad, src, f)


if __name__ == "__main__":
    unittest.main()
