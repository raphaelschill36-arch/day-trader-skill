import datetime
import json
import math
import os
import random
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from _load import load, FIX, ROOT

sectors = load("trader-app", "sectors")
server = load("trader-app", "server")
build_artifact = load("trader-app", "build_artifact")
HOLD = os.path.join(FIX, "trader-app")


def days(n, start=datetime.date(2024, 1, 2)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += datetime.timedelta(days=1)
    return out


def chart(path, closes, spread=0.01, volume=1000, adj=None, start=datetime.date(2024, 1, 2), meta=None):
    """A Yahoo v8 daily chart file with open, high, low, close, volume (and optionally adjclose)."""
    stamps = [int(datetime.datetime(d.year, d.month, d.day, 14, 30).timestamp()) for d in days(len(closes), start)]
    q = {"open": [x * (1 - spread / 4) for x in closes], "high": [x * (1 + spread) for x in closes],
         "low": [x * (1 - spread) for x in closes], "close": list(closes),
         "volume": [volume(i) if callable(volume) else volume for i in range(len(closes))]}
    res = {"meta": meta or {"symbol": "X"}, "timestamp": stamps, "indicators": {"quote": [q]}}
    if adj is not None:
        res["indicators"]["adjclose"] = [{"adjclose": adj}]
    with open(path, "w") as fh:
        json.dump({"chart": {"result": [res]}}, fh)


def walk(rnd, n, drift=0.0003, vol=0.008, x0=100.0):
    x, out = x0, []
    for _ in range(n):
        x *= 1 + drift + rnd.gauss(0, vol)
        out.append(x)
    return out


def bars(closes, high=None, low=None, vol=None):
    n = len(closes)
    return {"dates": ["d%d" % i for i in range(n)], "c": list(closes), "o": list(closes),
            "h": high or [x + 1 for x in closes], "l": low or [x - 1 for x in closes], "v": vol or [1000] * n}


class Indicators(unittest.TestCase):
    def test_ema_and_rsi(self):
        e = sectors.ema_series([1, 2, 3, 4, 5, 6], 3)
        self.assertEqual(e[:2], [None, None])
        self.assertAlmostEqual(e[2], 2.0)
        self.assertAlmostEqual(e[3], 2.0 + 0.5 * (4 - 2.0))          # alpha = 2 / (3 + 1)
        self.assertEqual(sectors.rsi([float(i) for i in range(30)]), 100.0)
        self.assertAlmostEqual(sectors.rsi([1.0, 2.0] * 20, 14), 50.0, delta=5)
        self.assertIsNone(sectors.rsi([1.0] * 10))

    def test_pct_change_and_pace(self):
        self.assertAlmostEqual(sectors.pct_change([100, 101, 110], 2), 0.10)
        self.assertIsNone(sectors.pct_change([1, 2], 5))
        self.assertAlmostEqual(sectors.pace(0.10, 5), 2.0)             # 10 % in 5 days = 2 points a day

    def test_atr_cmf_and_volume_ratio_by_hand(self):
        b = bars([10.0] * 20, high=[11.0] * 20, low=[9.0] * 20)
        self.assertAlmostEqual(sectors.atr(b), 2.0)                     # a range of 2 every day
        # close at the top of the range -> +1, at the bottom -> -1, in the middle -> 0
        up = {"h": [12.0] * 3, "l": [10.0] * 3, "c": [12.0] * 3, "v": [100] * 3}
        self.assertAlmostEqual(sectors.cmf(up, 2, 3), 1.0)
        down = dict(up, c=[10.0] * 3)
        self.assertAlmostEqual(sectors.cmf(down, 2, 3), -1.0)
        mid = dict(up, c=[11.0] * 3)
        self.assertAlmostEqual(sectors.cmf(mid, 2, 3), 0.0)
        self.assertIsNone(sectors.cmf({"h": [1.0], "l": [1.0], "c": [1.0], "v": [None]}, 0))
        self.assertAlmostEqual(sectors.volume_ratio({"v": [1] * 45 + [2] * 5}, 5, 50), 2 / ((45 + 10) / 50.0))
        self.assertIsNone(sectors.volume_ratio({"v": [1] * 10}))


class Data(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = sectors.Source(offline=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_ohlcv_and_adjusted_close_are_read(self):
        chart(os.path.join(self.tmp, "AAA-2y1d.json"), [100 + i * 0.1 for i in range(80)], adj=[50 + i * 0.1 for i in range(80)])
        b = sectors.Daily(self.src).bars("AAA")
        self.assertEqual(len(b["c"]), 80)
        self.assertAlmostEqual(b["adj"][0], 50.0)
        self.assertAlmostEqual(b["c"][0], 100.0)
        self.assertGreater(b["h"][5], b["c"][5])
        self.assertLess(b["l"][5], b["c"][5])
        self.assertEqual(b["v"][0], 1000)

    def test_the_vix_file_name_has_no_caret(self):
        chart(os.path.join(self.tmp, "_VIX-10y1d.json"), [15 + (i % 5) for i in range(300)], volume=0)
        b = sectors.Daily(self.src, rng="10y").bars(sectors.VIX)
        self.assertEqual(len(b["c"]), 300)
        with self.assertRaises(sectors.AppError):
            sectors.Daily(self.src).bars("NOPE")

    def test_todays_bar_without_a_close_uses_the_live_price(self):
        path = os.path.join(self.tmp, "SPY-2y1d.json")
        chart(path, [100 + i * 0.1 for i in range(80)])
        with open(path) as fh:
            doc = json.load(fh)
        res = doc["chart"]["result"][0]
        res["indicators"]["quote"][0]["close"][-1] = None             # Yahoo after the close: today's bar is empty
        res["meta"]["regularMarketPrice"] = 123.45
        res["meta"]["regularMarketTime"] = res["timestamp"][-1] + 3600
        with open(path, "w") as fh:
            json.dump(doc, fh)
        b = sectors.Daily(self.src).bars("SPY")
        self.assertEqual(b["c"][-1], 123.45)
        self.assertEqual(len(b["c"]), 80)                             # the day is not dropped
        res["meta"]["regularMarketTime"] = res["timestamp"][-1] + 3 * 86400     # a quote from another day: do not use it
        with open(path, "w") as fh:
            json.dump(doc, fh)
        self.assertEqual(len(sectors.Daily(self.src).bars("SPY")["c"]), 79)

    def test_holdings_file_parses(self):
        with open(os.path.join(HOLD, "XLK-holdings.xlsx"), "rb") as fh:
            h = sectors.parse_holdings(fh.read())
        self.assertEqual(h["holdings"][0]["ticker"], "AAPL")
        self.assertTrue(all(a["weight"] >= b["weight"] for a, b in zip(h["holdings"], h["holdings"][1:])))
        self.assertTrue(h["asof"].endswith("2026"))
        self.assertTrue(all(sectors.TICKER.match(x["ticker"]) for x in h["holdings"]))


class Momentum(unittest.TestCase):
    def test_relative_strength_line(self):
        n = 100
        rs = sectors.rs_state({"dates": ["d%d" % i for i in range(n)], "c": [100.0 + i for i in range(n)]},
                              {"dates": ["d%d" % i for i in range(n)], "c": [100.0] * n})
        self.assertGreater(rs["chg5"], 0)
        self.assertGreater(rs["dist21"], 0)
        self.assertIsNone(sectors.rs_state({"dates": ["a"], "c": [1.0]}, {"dates": ["a"], "c": [1.0]}))

    def test_rotation_by_hand(self):
        n = 40
        d = ["d%02d" % i for i in range(n)]
        spy = {"dates": d, "c": [100.0] * n, "h": [101.0] * n, "l": [99.0] * n, "v": [1000] * n}
        # the sector gains 1 % a day, flat against a flat index: ahead by 1.01^k - 1 over k days
        up = {"dates": d, "c": [100 * 1.01 ** i for i in range(n)], "h": [100 * 1.01 ** i + 1 for i in range(n)], "l": [100 * 1.01 ** i - 1 for i in range(n)], "v": [1000] * n}
        r = sectors.rotation_state(up, spy)
        w5 = r["windows"]["5"]
        self.assertAlmostEqual(w5["now"], 1.01 ** 5 - 1, places=9)
        self.assertAlmostEqual(w5["prev"], 1.01 ** 5 - 1, places=9)            # the 5 days BEFORE the last 5, not overlapping
        self.assertAlmostEqual(w5["delta"], 0.0, places=9)
        self.assertEqual(len(r["daily"]), 12)
        self.assertEqual(len(r["candles"]), 30)                                   # candles for the click-through chart
        self.assertEqual(len(r["rel"]), 30)
        self.assertAlmostEqual(r["rel"][0]["etf"], 100.0)
        self.assertAlmostEqual(r["rel"][0]["spy"], 100.0)
        self.assertAlmostEqual(r["rel"][-1]["etf"], 100 * 1.01 ** 29, places=6)
        self.assertAlmostEqual(r["daily"][-1]["rel"], 0.01, places=9)
        self.assertEqual(r["daily"][-1]["date"], "d39")
        # gaps: bar 20 opens above bar 19's high (up gap 1.0 ATR-ish), bar 30 trades back down into it -> closed
        g = 40
        gc = [100.0] * 20 + [110.0] * 20
        gb = {"dates": ["d%d" % i for i in range(g)], "o": gc, "c": gc, "h": [x + 1 for x in gc], "l": [x - 1 for x in gc], "v": [1000] * g}
        gb["l"][30] = 100.0                                                       # comes back to the old high (101)
        gp = sectors.gap_state(gb)
        self.assertEqual(len(gp), 1)
        self.assertEqual((gp[0]["type"], gp[0]["date"], gp[0]["status"], gp[0]["closed"]), ("up", "d20", "closed", "d30"))
        self.assertAlmostEqual(gp[0]["lo"], 101.0)
        self.assertAlmostEqual(gp[0]["hi"], 109.0)
        gb["l"][30] = 109.0 - 0.5                                                 # only dips into the gap
        self.assertEqual(sectors.gap_state(gb)[0]["status"], "partial")
        gb["l"][30] = 109.0
        self.assertEqual(sectors.gap_state(gb)[0]["status"], "open")
        # turning point: falls 40 days, then rises; low at bar 29 of 40, volume higher on the way up
        n2 = 40
        cc = [120 - i * 1.0 for i in range(30)] + [91 + (i + 1) * 1.2 for i in range(10)]
        dd = ["d%d" % i for i in range(n2)]
        vol = [1000] * 30 + [2000] * 10
        tb = {"dates": dd, "o": cc, "c": cc, "h": [x + 1 for x in cc], "l": [x - 1 for x in cc], "v": vol}
        flat = {"dates": dd, "c": [100.0] * n2, "h": [101.0] * n2, "l": [99.0] * n2, "v": [1000] * n2}
        t = sectors.turn_state(tb, flat)
        self.assertEqual(t["date"], "d29")
        self.assertEqual(t["status"], "turn")
        self.assertAlmostEqual(t["level"], 90.0)
        self.assertTrue(t["rel_since"] > 0)
        self.assertEqual(sectors.turn_state(dict(tb, c=[100.0] * n2, h=[101.0] * n2, l=[99.0] * n2), flat)["status"], None)  # no fall, no turn
        # a sector that turns: flat for the week before, +2 % a day in the last three days
        c = [100.0] * 37 + [102.0, 104.04, 106.1208]
        turn = dict(up, c=c)
        w3 = sectors.rotation_state(turn, spy)["windows"]["3"]
        self.assertAlmostEqual(w3["now"], 1.02 ** 3 - 1, places=6)
        self.assertAlmostEqual(w3["prev"], 0.0, places=9)
        self.assertGreater(w3["delta"], 0.06)
        # a sector against a rising index: the index's return is subtracted
        rising = dict(spy, c=[100 * 1.005 ** i for i in range(n)])
        self.assertAlmostEqual(sectors.rotation_state(up, rising)["windows"]["10"]["now"], 1.01 ** 10 - 1.005 ** 10, places=9)
        # not enough history for the window before: None, never a wrong number
        short = {"dates": d[:8], "c": [100.0] * 8, "h": [101.0] * 8, "l": [99.0] * 8, "v": [1000] * 8}
        self.assertIsNone(sectors.rotation_state(short, dict(spy, dates=d[:8], c=[100.0] * 8, h=[101.0] * 8, l=[99.0] * 8, v=[1000] * 8))["windows"]["10"])

    def test_momentum_points_table(self):
        w = lambda now, prev, cmf: {"now": now, "prev": prev, "delta": now - prev, "cmf_rel": cmf}
        full = {"rot": {"windows": {"3": w(0.01, 0.0, 0.1), "5": w(0.02, 0.0, 0.1), "10": w(0.03, 0.0, 0.1)}}}
        m = sectors.momentum_points(full)
        self.assertEqual((m["score"], m["label"]), (5, "stark"))
        no_flow = {"rot": {"windows": {"3": w(0.01, 0.0, 0.1), "5": w(0.02, 0.0, -0.1), "10": w(0.03, 0.0, 0.1)}}}
        self.assertEqual((sectors.momentum_points(no_flow)["score"], sectors.momentum_points(no_flow)["label"]), (4, "stark"))
        three = {"rot": {"windows": {"3": w(-0.01, 0.0, 0.1), "5": w(0.02, 0.03, -0.1), "10": w(0.03, 0.0, 0.1)}}}
        self.assertEqual((sectors.momentum_points(three)["score"], sectors.momentum_points(three)["label"]), (2, "schwach"))
        weak = {"rot": {"windows": {"3": w(-0.01, 0.0, -0.1), "5": w(-0.02, 0.0, -0.1), "10": w(-0.03, 0.0, -0.1)}}}
        self.assertEqual((sectors.momentum_points(weak)["score"], sectors.momentum_points(weak)["label"]), (0, "schwach"))
        self.assertEqual(sectors.momentum_points({"rot": {"windows": {}}})["score"], 0)
        self.assertEqual(sectors.momentum_points({})["score"], 0)

    def test_market_state_by_hand(self):
        rnd = random.Random(2)
        spy = bars(walk(rnd, 300))
        vix = bars([18.0] * 299 + [16.0])
        rows = [{"etf": e, "rel20": 0.02, "rel5": 0.01} for e in sectors.OFFENSIVE] + [{"etf": e, "rel20": -0.01, "rel5": 0.0} for e in sectors.DEFENSIVE]
        m = sectors.market_state(spy, rows, vix)
        v = m["vix"]
        self.assertAlmostEqual(v["daily"], 1.0)                                # 16 / 16
        self.assertAlmostEqual(v["weekly"], 16 / math.sqrt(52))
        self.assertAlmostEqual(v["monthly"], 16 / math.sqrt(12))
        self.assertAlmostEqual(v["chg1d"], -2.0)
        self.assertEqual(v["level"], "normal")
        self.assertAlmostEqual(v["percentile"], 1 / 300.0)                     # the lowest value of the whole history
        self.assertAlmostEqual(v["premium"], 16.0 - v["realized20"])
        self.assertEqual(m["risk"]["label"], "offensiv vorn")
        self.assertAlmostEqual(m["risk"]["spread20"], 0.03)
        for value, label in ((12, "ruhig"), (17, "normal"), (25, "nervös"), (35, "Angst")):
            self.assertEqual(sectors.vix_level(value), label)
        # a market with no moves has no realised volatility
        self.assertAlmostEqual(sectors.realized_vol([100.0] * 30), 0.0)
        flat = dict(rows[0], rel20=-0.01)
        defn = [dict(r, rel20=0.02) for r in rows[len(sectors.OFFENSIVE):]]
        self.assertEqual(sectors.market_state(spy, [dict(r, rel20=-0.01) for r in rows[:len(sectors.OFFENSIVE)]] + defn, None)["risk"]["label"], "defensiv vorn")
        self.assertIsNone(sectors.market_state(spy, rows, None)["vix"])


class Pages(unittest.TestCase):
    """A whole offline world: SPY, the eleven ETFs, the VIX and six stocks of XLK."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        rnd = random.Random(9)
        n = 320
        chart(os.path.join(cls.tmp, "SPY-2y1d.json"), walk(rnd, n, 0.0004), volume=lambda i: 1000 + (i % 7) * 50)
        for k, (etf, _) in enumerate(sectors.SECTORS):
            chart(os.path.join(cls.tmp, "%s-2y1d.json" % etf), walk(rnd, n, 0.0001 * k), volume=lambda i: 800 + (i % 5) * 40)
        chart(os.path.join(cls.tmp, "_VIX-10y1d.json"), [14 + 6 * math.sin(i / 20.0) + 6 for i in range(600)], volume=0)
        shutil.copy(os.path.join(HOLD, "XLK-holdings.xlsx"), cls.tmp)
        src = sectors.Source(offline=cls.tmp)
        cls.tickers = [x["ticker"] for x in sectors.load_holdings(src, "XLK")["holdings"][:6]]
        for t in cls.tickers[:5]:
            chart(os.path.join(cls.tmp, "%s-2y1d.json" % t), walk(rnd, n, 0.0005, 0.015, 50.0))
        chart(os.path.join(cls.tmp, "%s-2y1d.json" % cls.tickers[5]), walk(rnd, 120, 0.0005))     # too young for a 200 EMA
        cls.src = src

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_overview(self):
        o = sectors.overview(sectors.Daily(self.src), sectors.Daily(self.src, rng="10y"))
        self.assertEqual(len(o["sectors"]), 11)
        self.assertEqual(o["errors"], [])
        for s in o["sectors"]:
            self.assertIn(s["mom"]["label"], ("stark", "mittel", "schwach"))
            self.assertTrue(0 <= s["mom"]["score"] <= 5)
            self.assertIsNotNone(s["flow"]["cmf_rel"])
            self.assertAlmostEqual(s["rel20"], s["ret20"] - o["benchmark"]["ret20"])
            for n in ("3", "5", "10"):
                self.assertIsNotNone(s["rot"]["windows"][n])
            self.assertEqual(len(s["rot"]["daily"]), 12)
        v = o["market"]["vix"]
        self.assertAlmostEqual(v["daily"], v["close"] / 16.0, delta=0.001)         # close is shown rounded to cents
        self.assertIn(o["market"]["risk"]["label"], ("offensiv vorn", "defensiv vorn", "ausgeglichen"))
        # no VIX file: the page still gets its sectors and one error entry
        o2 = sectors.overview(sectors.Daily(self.src), sectors.Daily(sectors.Source(offline=tempfile.mkdtemp()), rng="10y"))
        self.assertIsNone(o2["market"]["vix"])
        self.assertEqual([e["symbol"] for e in o2["errors"]], ["^VIX"])

    def test_stocks_of_an_etf(self):
        r = sectors.sector_stocks(self.src, sectors.Daily(self.src), "XLK", universe=6)
        self.assertEqual(r["scored"], 5)
        self.assertEqual([e["symbol"] for e in r["errors"]], [self.tickers[5]])      # the young one is reported, not scored
        rel = [s["rel20"] for s in r["stocks"]]
        self.assertEqual(rel, sorted(rel, reverse=True))                              # best against the ETF first
        s = r["stocks"][0]
        self.assertAlmostEqual(s["rel20"], s["ret20"] - r["etf_ret"]["ret20"])
        self.assertLessEqual(s["low10"], s["close"])
        self.assertGreaterEqual(s["high20"], s["close"])
        self.assertGreater(s["atr_pct"], 0)
        self.assertEqual(len(s["spark"]), 60)
        b = r["breadth"]
        self.assertTrue(0 <= b["pct50"] <= 1 and 0 <= b["pct200"] <= 1 and b["n"] == 5)
        with self.assertRaises(sectors.AppError):
            sectors.load_holdings(self.src, "XXX")


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Pages.setUpClass.__func__(Pages)
        cls.app = server.App(offline=Pages.tmp)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.app, 0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = server.make_handler(cls.app, cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        Pages.tearDownClass.__func__(Pages)

    def get(self, path, headers=None):
        rq = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), headers=headers or {})
        try:
            with urllib.request.urlopen(rq) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page_and_api(self):
        code, body = self.get("/")
        self.assertEqual(code, 200)
        self.assertIn("Gezeiten".encode(), body)
        for path in ("/rot.js", "/rot.css"):
            self.assertEqual(self.get(path)[0], 200)
        code, body = self.get("/api/sectors")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(len(d["sectors"]), 11)
        self.assertIsNotNone(d["market"]["vix"])
        code, body = self.get("/api/sector?etf=xlk&universe=6")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["etf"], "XLK")
        code, body = self.get("/api/odds")
        self.assertEqual(code, 200)
        self.assertIn("stocks_zufall", json.loads(body))

    def test_errors_and_the_host_guard(self):
        self.assertEqual(self.get("/api/sector?etf=ZZZ")[0], 400)
        self.assertEqual(self.get("/api/nope")[0], 400)
        self.assertEqual(self.get("/api/sectors", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.get("/", headers={"Host": "evil.example"})[0], 403)

    def test_nothing_in_the_app_can_trade(self):
        for f in ("sectors.py", "server.py", "static/rot.js"):
            with open(os.path.join(ROOT, "trader-app", f), encoding="utf-8") as fh:
                src = fh.read().lower()
            for bad in ("alpaca", "place_order", "api_secret", "apca-api"):
                self.assertNotIn(bad, src, f)


class Odds(unittest.TestCase):
    def test_the_measured_odds_file(self):
        with open(os.path.join(ROOT, "trader-app", "static", "odds.json"), encoding="utf-8") as fh:
            odds = json.load(fh)
        for src in ("stocks_zufall", "etf_zufall"):
            self.assertEqual(len(odds[src]), 9, src)                        # 3 targets x 3 stops
            for key, o in odds[src].items():
                self.assertAlmostEqual(o["p_target"] + o["p_stop"] + o["p_time"], 1.0, places=6, msg=key)
                tg, sp = [int(x) / 100.0 for x in key.split("|")]
                avg = o["p_target"] * (tg - 0.001) + o["p_stop"] * (-sp - 0.001) + o["p_time"] * o["time_ret"]
                self.assertLess(abs(avg), 0.06, key)                        # an average trade result of a few percent at most
        self.assertIn("Bullenmarkt", odds["meta"]["note"])


class Artifact(unittest.TestCase):
    def test_the_hosted_page_reads_files_not_the_api(self):
        tmp = tempfile.mkdtemp()
        try:
            build_artifact.build(tmp)
            with open(os.path.join(tmp, "index.html"), encoding="utf-8") as fh:
                page = fh.read()
        finally:
            shutil.rmtree(tmp)
        self.assertTrue(page.startswith("<title>Gezeiten</title>"))
        self.assertIn("data/sectors.json", page)
        self.assertIn("data/odds.json", page)
        self.assertNotIn('id="refresh"', page)
        self.assertIn(':root[data-theme="dark"]', page)
        self.assertIn("Momentaufnahme", page)
        self.assertNotIn("<!doctype", page.lower())


if __name__ == "__main__":
    unittest.main()
