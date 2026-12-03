import datetime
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


class Indicators(unittest.TestCase):
    def test_vwap_and_ema_by_hand(self):
        sess = data().sessions("TSLA")
        ind = engine.indicators(sess)
        d, D = sess[1]
        first = ind[d][0]
        tri = D[0:3]
        pv = sum((b["h"] + b["l"] + b["c"]) / 3 * b["v"] for b in tri)
        vol = sum(b["v"] for b in tri)
        self.assertAlmostEqual(first["vwap"], pv / vol, places=6)     # VWAP restarts every session
        self.assertEqual(first["c"], tri[-1]["c"])
        prev = ind[sess[0][0]][-1]["ema"]
        self.assertAlmostEqual(first["ema"], prev + 0.2 * (first["c"] - prev), places=6)
        self.assertFalse(ind[sess[0][0]][5]["warm"])                  # the first session only warms up
        self.assertTrue(first["warm"])

    def test_signal_is_a_fresh_cross_on_a_closed_bar(self):
        for d, D in data().sessions("TSLA"):
            bars = engine.indicators([(d, D)])[d]
        mk = lambda c, vw, em, end: {"h": c + 1, "l": c - 1, "c": c, "vwap": vw, "ema": em, "end": end, "warm": True}
        bars = [mk(9, 10, 10, 2), mk(11, 10, 10, 5), mk(12, 10, 10, 8)]
        sig = engine.find_signal(bars, "vwap_ema", "long", 77)
        self.assertEqual(sig[:2], (5, True))                          # bar 1 crosses, bar 2 is no new cross
        self.assertIsNone(engine.find_signal(bars, "vwap_ema", "long", 4))   # not before the bar has closed
        self.assertIsNone(engine.find_signal(bars, "vwap_ema", "short", 77))
        both = [mk(11, 10, 12, 2), mk(13, 10, 12, 5)]                 # above VWAP, EMA still above price, then both
        self.assertEqual(engine.find_signal(both, "vwap_ema", "long", 77)[0], 5)
        self.assertEqual(engine.find_signal(both, "vwap", "long", 77), None)  # already above VWAP on bar 0

    def test_setups_backtest_and_compare(self):
        for st in ("vwap", "ema9", "vwap_ema"):
            r = engine.backtest(data(), {"symbols": "TSLA", "setup": st, "side": "both", "stop_rule": "bar"})
            self.assertGreater(r["summary"]["trades"], 0, st)
            for t in r["trades"]:
                self.assertLess(t["stop"], t["entry"]) if t["side"] == "long" else self.assertGreater(t["stop"], t["entry"])
        c = engine.compare(data(), {"symbols": "TSLA", "side": "both", "entry_until": "14:00"})
        self.assertEqual([x["setup"] for x in c["rows"]], list(engine.SETUPS))
        with self.assertRaises(engine.AppError):
            engine.backtest(data(), {"setup": "macd"})


class VolVwap(unittest.TestCase):
    P = {"symbols": "TSLA", "setup": "vol_vwap", "stop_rule": "bar", "vol_mult": 1.5, "entry_until": "14:00"}

    def test_trades_follow_the_rule(self):
        sess = dict(data().sessions("TSLA"))
        ind = engine.indicators5(list(sess.items()))
        r = engine.backtest(data(), self.P)
        self.assertGreater(r["summary"]["trades"], 0)
        for t in r["trades"]:
            D, i5 = sess[t["date"]], ind[t["date"]]
            self.assertEqual(t["side"], "long")
            self.assertIsNone(t["target"])
            k = next(i for i, b in enumerate(D) if engine.bar_close_time(i) == t["entry_time"])
            prior = [x["v"] for x in D[max(0, k - 20):k]]
            self.assertGreaterEqual(D[k]["v"], 1.5 * sum(prior) / len(prior))   # a big volume candle
            self.assertGreater(D[k]["c"], i5[k]["vwap"])                          # closing above VWAP
            self.assertLessEqual(D[k - 1]["c"], i5[k - 1]["vwap"])                # a fresh break
            self.assertEqual(t["stop"], engine.tm.cents_away(D[k]["l"], True))     # the candle's low
            if t["outcome"] == "ema":
                j = next(i for i, b in enumerate(D) if engine.bar_close_time(i) == t["exit_time"])
                self.assertLess(D[j]["c"], i5[j]["ema"])                            # first candle under the EMA
                for m in range(k + 1, j):
                    self.assertGreaterEqual(D[m]["c"], i5[m]["ema"])
                    self.assertGreater(D[m]["l"], t["stop"])

    def test_long_only_and_a_higher_threshold_means_fewer_trades(self):
        a = engine.backtest(data(), dict(self.P, side="short"))
        self.assertEqual(a["params"]["side"], "long")
        lo = engine.backtest(data(), dict(self.P, vol_mult=1.5))["summary"]["trades"]
        hi = engine.backtest(data(), dict(self.P, vol_mult=4))["summary"]["trades"]
        self.assertGreaterEqual(lo, hi)

    def test_exit_counts_add_up(self):
        s = engine.backtest(data(), self.P)["summary"]
        self.assertEqual(s["ema"] + s["stop"] + s["flat"], s["trades"])


sectors = load("trader-app", "sectors")
HOLD = os.path.join(FIX, "trader-app")


def fake_chart(path, prices, start=datetime.date(2025, 1, 2)):
    stamps, closes, d = [], [], start
    for p in prices:
        while d.weekday() >= 5:
            d += datetime.timedelta(days=1)
        stamps.append(int(datetime.datetime(d.year, d.month, d.day, 15).timestamp()))
        closes.append(p)
        d += datetime.timedelta(days=1)
    doc = {"chart": {"result": [{"meta": {"symbol": "X"}, "timestamp": stamps,
                                 "indicators": {"quote": [{"close": closes}]}}]}}
    with open(path, "w") as fh:
        json.dump(doc, fh)


class Sectors(unittest.TestCase):
    def test_ema_and_rsi_by_hand(self):
        e = sectors.ema_series([1, 2, 3, 4, 5, 6], 3)
        self.assertEqual(e[:2], [None, None])
        self.assertAlmostEqual(e[2], 2.0)
        self.assertAlmostEqual(e[3], 2.0 + 0.5 * (4 - 2.0))          # alpha = 2 / (3 + 1)
        self.assertEqual(sectors.rsi([float(i) for i in range(30)]), 100.0)
        self.assertAlmostEqual(sectors.rsi([1.0, 2.0] * 20, 14), 50.0, delta=5)

    def test_holdings_file_parses(self):
        with open(os.path.join(HOLD, "XLK-holdings.xlsx"), "rb") as fh:
            h = sectors.parse_holdings(fh.read())
        self.assertEqual(h["holdings"][0]["ticker"], "AAPL")
        self.assertTrue(all(a["weight"] >= b["weight"] for a, b in zip(h["holdings"], h["holdings"][1:])))
        self.assertTrue(h["asof"].endswith("2026"))
        self.assertTrue(all(sectors.TICKER.match(x["ticker"]) for x in h["holdings"]))

    def test_score_picks_up_a_reclaim(self):
        # a stock that fell under its 200 EMA, bottomed, and has just come back over it
        down = [100 - 0.1 * i for i in range(300)]                    # slow slide, ends at 70
        up = [70 + 1.5 * i for i in range(1, 25)]                     # sharp recovery
        tmp = tempfile.mkdtemp()
        fake_chart(os.path.join(tmp, "AAA-2y1d.json"), down + up)
        d = engine.Data(offline=tmp)
        s = sectors.score_stock(sectors.Daily(d).bars("AAA"))
        self.assertIsNotNone(s)
        self.assertGreaterEqual(s["score"], 3)
        self.assertIn("dreht nach oben", s["flags"])
        # a stock in free fall scores low
        fall = [100 * (0.99 ** i) for i in range(320)]
        fake_chart(os.path.join(tmp, "BBB-2y1d.json"), fall)
        f = sectors.score_stock(sectors.Daily(d).bars("BBB"))
        self.assertIn("tief unter 200er", f["flags"])
        self.assertLess(f["score"], s["score"])
        shutil.rmtree(tmp)

    def test_too_young_is_flagged_not_scored(self):
        tmp = tempfile.mkdtemp()
        fake_chart(os.path.join(tmp, "NEW-2y1d.json"), [10 + i * 0.1 for i in range(120)])
        self.assertIsNone(sectors.score_stock(sectors.Daily(engine.Data(offline=tmp)).bars("NEW")))
        shutil.rmtree(tmp)

    def test_pace_and_acceleration(self):
        self.assertAlmostEqual(sectors.pace(0.10, 5), 2.0)          # 10 % in 5 days = 2 points a day
        self.assertEqual(sectors.momentum_trend(0.4, 0.2, 0.1), "beschleunigt")
        self.assertEqual(sectors.momentum_trend(0.1, 0.2, 0.3), "verliert Tempo")
        self.assertEqual(sectors.momentum_trend(-0.4, -0.2, -0.1), "fällt schneller")
        self.assertEqual(sectors.momentum_trend(-0.1, -0.2, -0.3), "Abgabe lässt nach")
        self.assertEqual(sectors.momentum_trend(None, 0.2, 0.3), "unklar")

    def test_etf_signal_rules(self):
        base = {"rel20": 0.03, "pace5": 0.4, "accel": 0.2, "dist200": 0.03, "rsi": 60, "close": 100.0, "vol14": 1.0,
                "rrg": {"quadrant": "Leading"}}
        g = sectors.etf_signal(base, risk_usd=50)
        self.assertEqual(g["signal"], "stark")
        self.assertEqual(g["plan"]["stop"], 98.0)                       # 2 x 1 % under the price
        self.assertEqual(g["plan"]["target"], 104.0)                    # 2R
        self.assertEqual(g["plan"]["qty"], 25)                          # 50 / 2.00
        self.assertEqual(sectors.etf_signal(dict(base, rsi=75))["signal"], "mittel")
        self.assertEqual(sectors.etf_signal(dict(base, rel20=0.005))["signal"], "keins")   # delta too small
        self.assertEqual(sectors.etf_signal(dict(base, pace5=0.0))["signal"], "keins")
        self.assertEqual(sectors.etf_signal(dict(base, dist200=-0.02, rsi=60))["signal"], "mittel")
        self.assertEqual(sectors.etf_signal(dict(base, rrg={"quadrant": "Lagging"}, dist200=-0.02))["signal"], "keins")
        thin = sectors.etf_signal(dict(base, vol14=0.1))
        self.assertEqual(thin["plan"]["risk_per_share"], 1.0)           # never a stop tighter than 1 %

    def test_trade_plan_scenarios(self):
        p = sectors.trade_plan(100.0, 1.0, 50.0, ema9=97.0)
        self.assertEqual((p["stop"], p["target"], p["qty"]), (98.0, 104.0, 25))
        self.assertEqual((p["tranche1"], p["tranche2"], p["tranche2_limit"]), (13, 12, 97.0))
        self.assertEqual((p["breakeven_at"], p["partial_at"]), (102.0, 104.0))
        self.assertEqual(p["tranche1"] + p["tranche2"], p["qty"])
        self.assertIsNone(sectors.trade_plan(100.0, 1.0, 50.0, ema9=100.5)["tranche2_limit"])   # no pullback to wait for
        self.assertLessEqual(p["qty"] * p["risk_per_share"], 50.0)

    def test_rotation_backtest_runs_and_uses_only_the_past(self):
        tmp = tempfile.mkdtemp()
        import random as _r
        rnd = _r.Random(3)
        def walk(drift, n=900):
            x, out = 100.0, []
            for _ in range(n):
                x *= 1 + drift + rnd.gauss(0, 0.008)
                out.append(x)
            return out
        fake_chart(os.path.join(tmp, "SPY-5y1d.json"), walk(0.0003), datetime.date(2022, 1, 3))
        for n, (etf, _) in enumerate(sectors.SECTORS):
            fake_chart(os.path.join(tmp, "%s-5y1d.json" % etf), walk(0.0001 * n), datetime.date(2022, 1, 3))
        dl = sectors.Daily(engine.Data(offline=tmp), rng="5y")
        r = sectors.rotation_backtest(dl, min_signal="mittel")
        self.assertGreater(r["summary"]["count"], 0)
        self.assertEqual(len(r["equity"]), len(r["dates"]))
        for t in r["trades"]:
            self.assertLess(t["in"], t["out"])
            self.assertGreaterEqual(t["R"], -3.0)                      # a close-based stop can overshoot on a big down day
        shutil.rmtree(tmp)

    def test_todays_bar_without_a_close_uses_the_live_price(self):
        tmp = tempfile.mkdtemp()
        fake_chart(os.path.join(tmp, "SPY-2y1d.json"), [100 + i * 0.1 for i in range(80)])
        p = os.path.join(tmp, "SPY-2y1d.json")
        doc = json.load(open(p))
        res = doc["chart"]["result"][0]
        res["indicators"]["quote"][0]["close"][-1] = None             # Yahoo after the close: today's bar is empty
        res["meta"]["regularMarketPrice"] = 123.45
        res["meta"]["regularMarketTime"] = res["timestamp"][-1] + 3600
        json.dump(doc, open(p, "w"))
        b = sectors.Daily(engine.Data(offline=tmp)).bars("SPY")
        self.assertEqual(b["c"][-1], 123.45)
        self.assertEqual(len(b["c"]), 80)                             # the day is not dropped
        res["meta"]["regularMarketTime"] = res["timestamp"][-1] + 3 * 86400     # a quote from another day: do not use it
        json.dump(doc, open(p, "w"))
        self.assertEqual(len(sectors.Daily(engine.Data(offline=tmp)).bars("SPY")["c"]), 79)
        shutil.rmtree(tmp)

    def test_relative_strength_and_money_flow_by_hand(self):
        b = {"dates": ["d%d" % i for i in range(5)], "c": [10.0, 11.0, 12.0, 11.0, 12.0],
             "h": [11.0, 12.0, 12.0, 12.0, 12.0], "l": [9.0, 10.0, 10.0, 10.0, 10.0], "v": [100, 100, 100, 100, 100]}
        # close at the top of the range -> +1, at the bottom -> -1, in the middle -> 0
        self.assertAlmostEqual(sectors.cmf(b, 2, 3), (0.0 + 0.0 + 1.0) / 3, places=6)    # bar 0: close 10 of 9..11 = 0; bar 1: 0; bar 2: 1
        self.assertIsNone(sectors.cmf({"h": [1.0], "l": [1.0], "c": [1.0], "v": [None]}, 0))
        self.assertAlmostEqual(sectors.volume_ratio({"v": [1] * 45 + [2] * 5}, 5, 50), 2 / ((45 + 10) / 50.0))
        rs = sectors.rs_state({"dates": ["d%d" % i for i in range(100)], "c": [100 + i for i in range(100)]},
                              {"dates": ["d%d" % i for i in range(100)], "c": [100.0] * 100})
        self.assertGreater(rs["chg5"], 0)
        self.assertTrue(rs["at_high60"] and not rs["at_low60"])
        self.assertGreater(rs["dist21"], 0)

    def test_comeback_is_all_relative_to_the_index(self):
        base = {"rel60": -0.05, "rs": {"rsi": 45.0, "rsi_low30": 28.0, "dist21": 0.01, "chg5": 0.02},
                "flow": {"cmf_rel": 0.10, "cmf_rel10": 0.02, "vol_rel": 1.3}}
        c = sectors.comeback(base)
        self.assertEqual((c["score"], c["label"]), (6, "Wende"))
        weak = dict(base, rel60=0.04)                                   # was not weak against the index
        self.assertEqual(sectors.comeback(weak)["checks"][0]["ok"], False)
        self.assertEqual(sectors.comeback(weak)["label"], "keine")      # a strong sector has nothing to come back from
        no_flow = dict(base, flow={"cmf_rel": 0.02, "cmf_rel10": 0.0, "vol_rel": 1.0})
        self.assertEqual(sectors.comeback(no_flow)["label"], "Kandidat")        # 4 of 6
        flat = dict(base, rs={"rsi": 52.0, "rsi_low30": 50.0, "dist21": -0.01, "chg5": -0.01},
                    flow={"cmf_rel": 0.0, "cmf_rel10": 0.0, "vol_rel": 1.0})
        self.assertEqual(sectors.comeback(flat)["label"], "keine")
        self.assertEqual(sectors.comeback({"rel60": -0.1, "rs": None, "flow": {}})["label"], "unklar")

    def bars_from(self, ohlc):
        return {"o": [x[0] for x in ohlc], "h": [x[1] for x in ohlc], "l": [x[2] for x in ohlc], "c": [x[3] for x in ohlc],
                "v": [1000] * len(ohlc), "dates": ["d%d" % i for i in range(len(ohlc))]}

    def test_candle_patterns_by_hand(self):
        # ten quiet bars with a range of 2 (ATR about 2), then the pattern under test
        base = [(100.0, 101.0, 99.0, 100.0)] * 10
        names = lambda bars: sorted((n, d) for n, d, _ in sectors.candle_patterns(self.bars_from(bars), len(bars) - 1, 2.0))
        # bullish marubozu: body is the whole range, range 3 >= 1.2 x ATR
        self.assertIn(("marubozu", "bull"), names(base + [(100.0, 103.0, 100.0, 103.0)]))
        self.assertIn(("marubozu", "bear"), names(base + [(103.0, 103.0, 100.0, 100.0)]))
        self.assertNotIn(("marubozu", "bull"), names(base + [(100.0, 103.0, 99.0, 102.0)]))      # wicks too long
        # inside bar: the mother bar is long (4 >= ATR), the last bar sits inside it
        self.assertIn(("inside_bar", "bull"), names(base + [(98.0, 102.0, 98.0, 101.0), (100.0, 101.0, 99.0, 100.5)]))
        self.assertNotIn(("inside_bar", "bull"), names(base + [(98.0, 102.0, 98.0, 101.0), (100.0, 103.0, 99.0, 100.5)]))
        # morning star: long red, small star below, green closing above the red candle's middle
        ms = base + [(104.0, 104.5, 99.5, 100.0), (99.0, 99.6, 98.4, 99.2), (99.5, 103.5, 99.3, 103.0)]
        self.assertIn(("morning_star", "bull"), names(ms))
        # evening star: the mirror image
        es = base + [(100.0, 104.5, 99.5, 104.0), (105.0, 105.6, 104.4, 104.8), (104.5, 104.7, 100.5, 101.0)]
        self.assertIn(("evening_star", "bear"), names(es))
        self.assertNotIn(("morning_star", "bull"), names(es))
        # same shape twice: after a fall it is a hammer, after a rise a hanging man
        shape = (100.0, 100.3, 97.0, 100.2)          # small body on top, long lower wick, almost no upper wick
        fall = [(110.0 - i, 111.0 - i, 109.0 - i, 110.0 - i) for i in range(8)] + [(102.0, 103.0, 101.0, 102.0)]
        rise = [(100.0 + i, 101.0 + i, 99.0 + i, 100.0 + i) for i in range(8)] + [(108.0, 109.0, 107.0, 108.0)]
        shape_fall = (101.0, 101.3, 98.0, 101.2)
        shape_rise = (109.0, 109.3, 106.0, 109.2)
        self.assertIn(("hammer", "bull"), names(fall + [shape_fall]))
        self.assertIn(("hanging_man", "bear"), names(rise + [shape_rise]))

    def test_long_setup_needs_the_200_zone_and_no_bearish_warning(self):
        # 30 flat bars at 100, then a strong green marubozu on the last bar
        flat = [(100.0, 101.0, 99.0, 100.0)] * 30
        maru = self.bars_from(flat + [(100.0, 103.5, 100.0, 103.5)])
        maru["v"][-1] = 3000
        setup, warn = sectors.long_setup(maru, e200=104.0)           # price 103.5 is just under the 200
        self.assertIsNotNone(setup)
        self.assertEqual(setup["patterns"][0]["name"], "marubozu")
        self.assertGreaterEqual(setup["score"], 4)                   # 3 for the pattern, 1 for the volume at least
        p = setup["plan"]
        self.assertGreater(p["entry"], 103.5)                        # buy stop over the signal bar's high
        self.assertLess(p["stop"], 100.0)                            # under the pattern's low
        self.assertEqual(p["target_ema200"], 104.0)
        self.assertEqual(p["target_2r"], round(p["entry"] + 2 * p["risk_per_share"], 2))
        self.assertLessEqual(p["qty"] * p["risk_per_share"], 50.0)
        self.assertEqual(len(setup["candles"]), 20)
        self.assertIsNone(sectors.long_setup(maru, e200=90.0)[0])    # 15 % above the 200: not at it
        self.assertIsNone(sectors.long_setup(maru, e200=130.0)[0])   # 20 % below the 200: too deep
        # a bearish marubozu the day before cancels the setup
        both = self.bars_from(flat + [(103.5, 103.5, 100.0, 100.0), (100.0, 103.5, 100.0, 103.5)])
        s2, w2 = sectors.long_setup(both, e200=104.0)
        self.assertIsNone(s2)
        self.assertEqual([x["name"] for x in w2], ["marubozu"])

    def test_research_trade_simulation_by_hand(self):
        research = load("trader-app", "research")
        mk = lambda rows: {k: [r[i] for r in rows] for i, k in enumerate(("o", "h", "l", "c"))}
        plan = {"entry": 10.0, "stop": 9.0}                                    # risk 1.0, 2R target 12.0
        # signal on bar 0; bar 1 triggers the buy stop and runs to the target on bar 2
        win = research.simulate(mk([(9.5, 9.9, 9.4, 9.8), (9.9, 10.2, 9.8, 10.1), (10.1, 12.5, 10.0, 12.2)]), 0, plan)
        self.assertEqual(win["why"], "target")
        self.assertAlmostEqual(win["R"], 2.0 - research.COST * 2 * 10.0 / 1.0, places=3)
        # the stop is checked first when one bar touches both
        both = research.simulate(mk([(9.5, 9.9, 9.4, 9.8), (9.9, 10.2, 9.8, 10.1), (10.1, 12.5, 8.9, 10.0)]), 0, plan)
        self.assertEqual(both["why"], "stop")
        self.assertLess(both["R"], -0.99)
        # a gap over the entry fills at the open, which costs R
        gap = research.simulate(mk([(9.5, 9.9, 9.4, 9.8), (10.5, 10.8, 10.4, 10.6), (10.6, 10.7, 8.0, 8.5)]), 0, plan)
        self.assertLess(gap["R"], -1.4)
        # never triggered: no trade
        self.assertIsNone(research.simulate(mk([(9.5, 9.9, 9.4, 9.8)] + [(9.6, 9.8, 9.5, 9.7)] * 5), 0, plan))
        st = research.stats([{"R": 1.0, "days": 2, "why": "target"}, {"R": -1.0, "days": 4, "why": "stop"}, {"R": -1.0, "days": 6, "why": "stop"}])
        self.assertEqual((st["n"], round(st["win"], 3), round(st["avg_R"], 3)), (3, 0.333, -0.333))

    def test_fast_quadrant_matches_the_original_rotation(self):
        research = load("trader-app", "research")
        import random as _r
        rnd = _r.Random(5)
        def walk(drift, n=700):
            x, out = 100.0, []
            for _ in range(n):
                x *= 1 + drift + rnd.gauss(0, 0.01)
                out.append(x)
            return out
        start = datetime.date(2022, 1, 3)
        days = []
        d0 = start
        while len(days) < 700:
            if d0.weekday() < 5:
                days.append(d0.isoformat())
            d0 += datetime.timedelta(days=1)
        sec = {"dates": days, "c": walk(0.0004)}
        spy = {"dates": days, "c": walk(0.0003)}
        sec_final = {research.week_key(d): c for d, c in zip(days, sec["c"])}
        spy_final = {research.week_key(d): c for d, c in zip(days, spy["c"])}
        for i in (150, 333, 460, 699):
            cut = lambda b: {"dates": b["dates"][:i + 1], "c": b["c"][:i + 1]}
            tail = sectors.rrg(cut(sec), cut(spy), tail=1)
            keys = sorted(k for k in sec_final if k <= research.week_key(days[i]))
            ratio, mom = research.fast_quadrant(sec_final, spy_final, keys, sec["c"][i] / spy["c"][i])
            self.assertAlmostEqual(ratio, tail[-1][0], delta=0.006)
            self.assertAlmostEqual(mom, tail[-1][1], delta=0.006)

    def test_momentum_picks_the_best_and_counts_costs(self):
        research = load("trader-app", "research")
        days = []
        d0 = datetime.date(2023, 1, 2)
        while len(days) < 400:
            if d0.weekday() < 5:
                days.append(d0.isoformat())
            d0 += datetime.timedelta(days=1)
        grow = lambda g: {d: 100.0 * (1 + g) ** i for i, d in enumerate(days)}
        series = {"A": grow(0.0010), "B": grow(0.0005), "C": grow(0.0001), "D": grow(-0.0002), "E": grow(0.0003)}
        months, picks = research.momentum_months(series, days, 3, 0, 1)
        self.assertTrue(months)
        self.assertTrue(all(p[1] == ["A"] for p in picks))                      # always the steepest riser
        # one month of A is about 21 trading days of +0.1 %; the first month also pays the entry cost
        self.assertAlmostEqual(months[1][1], (1.001 ** 21) - 1, delta=0.004)
        self.assertLess(months[0][1], months[1][1])                              # entry cost in month one only
        top2, p2 = research.momentum_months(series, days, 3, 0, 2)
        self.assertEqual(sorted(p2[0][1]), ["A", "B"])
        bench = research.benchmark_months({"SPY": grow(0.0004)}, days)
        self.assertAlmostEqual(bench[0][1], 1.0004 ** 21 - 1, delta=0.003)
        st = research.curve_stats(months)
        self.assertGreater(st["cagr"], 0.2)
        self.assertEqual(sorted(research.month_ends(["2023-01-30", "2023-01-31", "2023-02-01", "2023-02-28", "2023-03-01"])), [1, 3])

    def test_odds_table_matches_the_measurement(self):
        research = load("trader-app", "research")
        with open(os.path.join(ROOT, "trader-app", "static", "odds.json"), encoding="utf-8") as fh:
            odds = json.load(fh)
        for src in ("stocks_zufall", "stocks_muster", "etf_zufall"):
            self.assertEqual(len(odds[src]), 9, src)                        # 3 targets x 3 stops
            for key, o in odds[src].items():
                self.assertAlmostEqual(o["p_target"] + o["p_stop"] + o["p_time"], 1.0, places=6, msg=key)
                tg, sp = [int(x) / 100.0 for x in key.split("|")]
                avg = o["p_target"] * (tg - 2 * research.COST) + o["p_stop"] * (-sp - 2 * research.COST) + o["p_time"] * o["time_ret"]
                self.assertLess(abs(avg), 0.06, key)                        # an average trade result of a few percent at most
        # the solved time-exit return reproduces the measured average
        res = {"stocks": {"zufall|10|8": {"n": 100, "p_target": 0.5, "p_stop": 0.4, "p_time": 0.1, "days_target": 20.0, "avg_ret": 0.0123}}, "etf": {}}
        o = research.odds_table(res)["stocks_zufall"]["10|8"]
        back = 0.5 * (0.10 - 2 * research.COST) + 0.4 * (-0.08 - 2 * research.COST) + 0.1 * o["time_ret"]
        self.assertAlmostEqual(back, 0.0123, places=6)

    def test_double_bottom_rsi_rebound_and_turn_by_hand(self):
        # a double bottom: fall to 90, bounce to 100, fall to 91, then turn up
        o = h = l = c = None
        path = [100.0] * 60 + [100 - 2 * k for k in range(1, 6)] + [90.0, 92.0, 95.0, 98.0, 100.0, 99.0, 96.0, 94.0, 92.0, 91.0, 92.0, 94.5, 96.0]
        rows = []
        for k, x in enumerate(path):
            rows.append((x, x + 1.0, x - 1.0, x))
        b = self.bars_from(rows)
        i = len(path) - 1
        db = sectors.double_bottom(b, i)
        self.assertIsNotNone(db)
        self.assertLess(abs(db["low1"] - db["low2"]) / db["low1"], 0.03)
        self.assertGreater(db["neckline"], 1.05 * max(db["low1"], db["low2"]))
        self.assertFalse(db["breakout"])
        # no second low yet: the series just keeps falling
        falling = self.bars_from([(100.0 - k, 101.0 - k, 99.0 - k, 100.0 - k) for k in range(70)])
        self.assertIsNone(sectors.double_bottom(falling, 69))
        # lows too different: not a double bottom
        deep = self.bars_from([(x, x + 1.0, x - 1.0, x) for x in [100.0] * 60 + [100 - 3 * k for k in range(1, 6)] + [85.0, 90.0, 95.0, 98.0, 100.0, 99.0, 94.0, 88.0, 80.0, 79.0, 81.0, 84.0, 86.0]])
        self.assertIsNone(sectors.double_bottom(deep, len(deep["c"]) - 1))
        # the RSI crosses back above 20 after a dip under it
        rsi = [50.0] * 12 + [30.0, 18.0, 15.0, 17.0, 19.0, 22.0, 30.0, 35.0]
        self.assertEqual(sectors.rsi_rebound(rsi, 17), {"level": 20, "low": 15.0})         # 22 is the first value over 20
        self.assertIsNone(sectors.rsi_rebound(rsi, 18))                                    # not the first bar over the level
        self.assertIsNone(sectors.rsi_rebound([50.0] * 20, 15))                            # no dip at all
        self.assertEqual(sectors.rsi_rebound([50.0] * 12 + [35.0, 27.0, 26.0, 29.0, 31.0], 16)["level"], 30)
        # the sector's first momentum turn needs all four checks
        up = {"close": 105.0, "ema9": 103.0, "ema9_prev3": 101.0, "ret5": 0.02, "rs": {"chg5": 0.01}}
        self.assertTrue(sectors.momentum_turn(up)["up"])
        self.assertFalse(sectors.momentum_turn(dict(up, rs={"chg5": -0.01}))["up"])        # not stronger than the S&P 500
        self.assertFalse(sectors.momentum_turn(dict(up, ema9_prev3=104.0))["up"])           # the 9 EMA is not rising
        self.assertFalse(sectors.momentum_turn(dict(up, close=102.0))["up"])                # under the 9 EMA

    def test_user_setup_needs_the_200_zone_and_a_signal(self):
        path = [100.0] * 20 + [100 - 2 * k for k in range(1, 6)] + [90.0, 92.0, 95.0, 98.0, 100.0, 99.0, 96.0, 94.0, 92.0, 91.0, 92.0, 94.5, 96.0]
        path = [100.0] * 40 + path
        b = self.bars_from([(x, x + 1.0, x - 1.0, x) for x in path])
        last = path[-1]
        st, warn = sectors.user_setup(b, e200=last * 1.01)               # 1 % under the 200: at the 200
        self.assertIsNotNone(st)
        self.assertEqual(st["patterns"][0]["name"], "double_bottom")
        p = st["plan"]
        self.assertGreater(p["entry"], last)
        self.assertLess(p["stop"], 91.0)                                 # under the second low
        self.assertEqual(p["target_10"], round(p["entry"] * 1.10, 2))
        self.assertLessEqual(p["qty"] * p["risk_per_share"], 50.0)
        self.assertIsNone(sectors.user_setup(b, e200=last * 1.15)[0])    # 13 % under the 200: not at it
        self.assertIsNone(sectors.user_setup(b, e200=last * 0.90)[0])    # 10 % over the 200: not at it

    def test_percent_target_trade_by_hand(self):
        research = load("trader-app", "research")
        mk = lambda rows: {k: [r[i] for r in rows] for i, k in enumerate(("o", "h", "l", "c"))}
        flat = (100.0, 101.0, 99.0, 100.0)
        # signal on bar 0, bought at the open of bar 1 (100); +10 % target at 110, -8 % stop at 92
        up = research.pct_trade(mk([flat, flat, (101.0, 111.0, 100.0, 109.0)]), 0, 0.10, 0.08)
        self.assertEqual((up["why"], up["days"]), ("target", 1))
        self.assertAlmostEqual(up["ret"], 0.10 - 2 * research.COST, places=4)
        dn = research.pct_trade(mk([flat, flat, (99.0, 100.0, 91.0, 92.5)]), 0, 0.10, 0.08)
        self.assertEqual(dn["why"], "stop")
        self.assertAlmostEqual(dn["ret"], -0.08 - 2 * research.COST, places=4)
        gap = research.pct_trade(mk([flat, flat, (88.0, 89.0, 85.0, 86.0)]), 0, 0.10, 0.08)      # opens under the stop: filled at the open
        self.assertAlmostEqual(gap["ret"], -0.12 - 2 * research.COST, places=4)
        both = research.pct_trade(mk([flat, flat, (100.0, 112.0, 90.0, 100.0)]), 0, 0.10, 0.08)  # one bar touches both: the stop counts
        self.assertEqual(both["why"], "stop")
        slow = research.pct_trade(mk([flat] * 200), 0, 0.10, 0.08, hold=20)
        self.assertEqual((slow["why"], slow["days"]), ("zeit", 20))
        st = research.target_stats([{"why": "target", "days": 10, "ret": 0.1}, {"why": "stop", "days": 3, "ret": -0.08}], 0.10, 0.08)
        self.assertAlmostEqual(st["break_even"], 0.08 / 0.18)
        self.assertAlmostEqual(st["p_target"], 0.5)

    def test_adjusted_close_is_read(self):
        tmp = tempfile.mkdtemp()
        fake_chart(os.path.join(tmp, "AAA-2y1d.json"), [100 + i * 0.1 for i in range(80)])
        p = os.path.join(tmp, "AAA-2y1d.json")
        with open(p) as fh:
            doc = json.load(fh)
        n = len(doc["chart"]["result"][0]["timestamp"])
        doc["chart"]["result"][0]["indicators"]["adjclose"] = [{"adjclose": [50.0 + i * 0.1 for i in range(n)]}]
        with open(p, "w") as fh:
            json.dump(doc, fh)
        b = sectors.Daily(engine.Data(offline=tmp)).bars("AAA")
        self.assertAlmostEqual(b["adj"][0], 50.0)
        self.assertAlmostEqual(b["c"][0], 100.0)
        shutil.rmtree(tmp)

    def test_etf_trade_by_hand(self):
        research = load("trader-app", "research")
        n = 40
        base = {"o": [100.0] * n, "h": [100.5] * n, "l": [99.5] * n, "c": [100.0 if i % 2 else 100.2 for i in range(n)]}
        vol = sectors.vol14(base["c"][:30])
        dist = max(100.0 * 2 * vol / 100.0, 1.0)
        # the signal is on bar 29, the buy is at the open of bar 30; bar 31 rallies through the 2R target
        up = {k: list(v) for k, v in base.items()}
        up["h"][31] = 100.0 + 2.5 * dist
        tr = research.etf_trade(up, 29, research.ETF_EXITS["2R/20T"])
        self.assertEqual(tr["why"], "target")
        self.assertAlmostEqual(tr["R"], 2.0 - research.COST * 2 * 100.0 / dist, places=3)
        down = {k: list(v) for k, v in base.items()}
        down["l"][31] = 100.0 - 1.5 * dist
        self.assertEqual(research.etf_trade(down, 29, research.ETF_EXITS["2R/20T"])["why"], "stop")
        quiet = research.etf_trade(base, 29, research.ETF_EXITS["2R/20T"])
        self.assertEqual(quiet["why"], "zeit")                          # nothing happens: out after the time stop
        self.assertLess(abs(quiet["R"]), 0.5)
        self.assertIsNone(research.etf_trade(base, n - 2, research.ETF_EXITS["2R/20T"]))      # no bar left to buy on

    def test_long_setup_by_index_equals_the_cut_off_history(self):
        import random as _r
        rnd = _r.Random(11)
        o = []; h = []; l = []; c = []; x = 100.0
        for _ in range(320):
            op = x * (1 + rnd.gauss(0, 0.004)); cl = op * (1 + rnd.gauss(0, 0.012))
            o.append(op); c.append(cl); h.append(max(op, cl) * (1 + abs(rnd.gauss(0, 0.004)))); l.append(min(op, cl) * (1 - abs(rnd.gauss(0, 0.004)))); x = cl
        b = {"o": o, "h": h, "l": l, "c": c, "v": [1000 + rnd.randint(0, 500) for _ in c], "dates": ["d%d" % i for i in range(len(c))]}
        e200 = sectors.ema_series(c, 200)
        rsi_arr = sectors.rsi_series(c)
        checked = 0
        for s in range(250, 320):
            cut = {k: v[:s + 1] for k, v in b.items()}
            a, wa = sectors.long_setup(cut, e200[s])
            bb, wb = sectors.long_setup(b, e200[s], end=s, rsi_arr=rsi_arr)
            self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(bb, sort_keys=True), "bar %d" % s)
            self.assertEqual(wa, wb)
            checked += a is not None
        self.assertGreater(checked, 0)                                    # the test saw real setups, not only None

    def test_tendency_and_overview(self):
        self.assertEqual(sectors.tendency(0.01, 0.02, -0.05), "Rotation rein")
        self.assertEqual(sectors.tendency(-0.01, -0.02, 0.05), "Rotation raus")
        self.assertEqual(sectors.tendency(0.01, 0.02, 0.05), "Führend")
        self.assertEqual(sectors.tendency(-0.01, -0.02, -0.05), "Schwach")
        tmp = tempfile.mkdtemp()
        fake_chart(os.path.join(tmp, "SPY-2y1d.json"), [100 + 0.05 * i for i in range(400)])
        for n, (etf, _) in enumerate(sectors.SECTORS):
            fake_chart(os.path.join(tmp, "%s-2y1d.json" % etf), [100 + (0.02 + 0.01 * n) * i for i in range(400)])
        o = sectors.overview(sectors.Daily(engine.Data(offline=tmp)))
        self.assertEqual(len(o["sectors"]), 11)
        self.assertEqual(o["errors"], [])
        xlb, xly = o["sectors"][0], o["sectors"][-1]
        self.assertGreater(xly["rel60"], xlb["rel60"])
        self.assertEqual(xly["rrg"]["quadrant"], quadrant_of(xly))
        shutil.rmtree(tmp)

    def test_sector_endpoint_offline(self):
        tmp = tempfile.mkdtemp()
        shutil.copy(os.path.join(HOLD, "XLK-holdings.xlsx"), tmp)
        d = engine.Data(offline=tmp)
        h = sectors.load_holdings(d, "XLK")["holdings"][:6]
        for i, x in enumerate(h):
            fake_chart(os.path.join(tmp, "%s-2y1d.json" % x["ticker"]), [50 + 0.05 * i + 0.1 * (k % 7) + k * 0.02 for k in range(320)])
        fake_chart(os.path.join(tmp, "XLK-2y1d.json"), [100 + 0.01 * k for k in range(320)])
        r = sectors.sector_stocks(d, sectors.Daily(d), "XLK", universe=5, top=3)
        self.assertEqual(len(r["stocks"]), 3)
        for w in r["winners"]:
            self.assertTrue(w["rel5"] > 0 and w["rel20"] > 0 and w["accel"] > 0 and w["ret5"] > 0)
        self.assertEqual(r["scored"], 5)
        self.assertTrue(all(a["score"] >= b["score"] for a, b in zip(r["stocks"], r["stocks"][1:])))
        with self.assertRaises(sectors.AppError):
            sectors.load_holdings(d, "XXX")
        shutil.rmtree(tmp)


def quadrant_of(r):
    return sectors.quadrant(r["rrg"]["ratio"], r["rrg"]["mom"])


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
        self.assertIn("Gezeiten".encode(), body)
        code, body = self.req("/trader")
        self.assertEqual(code, 200)
        self.assertIn(b"PAPER", body)
        code, body = self.req("/api/backtest", {"symbols": "TSLA"})
        self.assertEqual(code, 200)
        self.assertGreater(json.loads(body)["summary"]["trades"], 0)

    def test_odds_endpoint(self):
        code, body = self.req("/api/odds")
        self.assertEqual(code, 200)
        self.assertIn("stocks_zufall", json.loads(body))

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

    def test_broker_code_lives_in_one_file_and_is_paper_only(self):
        for f in ("engine.py", "static/app.js"):
            with open(os.path.join(ROOT, "trader-app", f), encoding="utf-8") as fh:
                self.assertNotIn("api.alpaca", fh.read().lower(), f)
        with open(os.path.join(ROOT, "trader-app", "alpaca.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(src.count("alpaca.markets"), 1)       # the one constant
        self.assertIn('PAPER_BASE = "https://paper-api.alpaca.markets"', src)
        self.assertNotIn('"https://api.alpaca', src)


class FakeAlpaca(object):
    """A tiny stand-in for the paper API, on 127.0.0.1."""
    def __init__(self):
        from http.server import BaseHTTPRequestHandler
        me = self
        self.posted, self.deleted, self.cash, self.positions = [], [], "5000", []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _j(self, obj, code=200):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.headers.get("APCA-API-KEY-ID") != "k" or self.headers.get("APCA-API-SECRET-KEY") != "s":
                    return self._j({"message": "forbidden"}, 403)
                if self.path == "/v2/account":
                    return self._j({"status": "ACTIVE", "cash": me.cash, "equity": me.cash, "last_equity": me.cash,
                                    "buying_power": "20000"})
                if self.path == "/v2/positions":
                    return self._j(me.positions)
                return self._j([])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.posted.append(body)
                self._j({"id": "ord-1", "status": "accepted"})

            def do_DELETE(self):
                me.deleted.append(self.path)
                self._j({})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


class AlpacaPaper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.fake = FakeAlpaca()
        self.broker = server.alpaca.Alpaca("k", "s", self.fake.base)
        self.app = server.App(self.dir, OFFLINE, NOW, broker=self.broker)
        meta, bars, _ = self.app.data.bars("TSLA")
        px = float(meta.get("regularMarketPrice") or bars[-1]["c"])
        self.o = {"symbol": "TSLA", "qty": 5, "stop": round(px - 5, 2), "target": round(px + 6, 2)}

    def tearDown(self):
        self.fake.stop()
        shutil.rmtree(self.dir)

    def test_live_endpoint_is_refused(self):
        with self.assertRaises(server.alpaca.AlpacaError):
            server.alpaca.Alpaca("k", "s", "https://api.alpaca.markets")
        with self.assertRaises(server.alpaca.AlpacaError):
            server.alpaca.Alpaca("k", "s", "https://evil.example")

    def test_no_keys_means_no_orders(self):
        b = server.alpaca.Alpaca("", "", self.fake.base)
        app = server.App(self.dir, OFFLINE, NOW, broker=b)
        with self.assertRaises(server.engine.AppError):
            app.post("/api/alpaca/preview", self.o)

    def test_preview_sends_nothing(self):
        r = self.app.post("/api/alpaca/preview", self.o)
        self.assertTrue(r["pass"])
        self.assertEqual(self.fake.posted, [])

    def test_needs_yes_then_sends_a_bracket(self):
        with self.assertRaises(server.engine.AppError):
            self.app.post("/api/alpaca/place", self.o)
        self.assertEqual(self.fake.posted, [])
        r = self.app.post("/api/alpaca/place", dict(self.o, reply="yes"))
        self.assertTrue(r["placed"])
        b = self.fake.posted[0]
        self.assertEqual((b["order_class"], b["side"], b["qty"], b["time_in_force"]), ("bracket", "buy", "5", "day"))
        self.assertEqual(b["stop_loss"]["stop_price"], "%.2f" % self.o["stop"])
        self.assertEqual(self.app.paper.load()["orders"][0]["broker_id"], "ord-1")

    def test_blocked_order_never_reaches_alpaca(self):
        bad = dict(self.o, qty=500, reply="yes")             # far over the max loss
        r = self.app.post("/api/alpaca/place", bad)
        self.assertFalse(r["placed"])
        self.assertEqual(self.fake.posted, [])

    def test_cash_comes_from_alpaca_capped_by_budget(self):
        self.fake.cash = "1"
        r = self.app.post("/api/alpaca/preview", self.o)
        self.assertFalse(next(c for c in r["checks"] if c["check"] == "cash")["ok"])

    def test_flatten_after_flat_by_only(self):
        self.fake.positions = [{"symbol": "TSLA"}]
        self.assertFalse(self.app.flatten_due())             # 10:50 is before 15:55
        self.assertEqual(self.fake.deleted, [])
        self.app.data.fixed_now = engine.tm.parse_now("2026-10-19 15:56")
        self.assertTrue(self.app.flatten_due())
        self.assertEqual(self.fake.deleted, ["/v2/positions?cancel_orders=true"])


if __name__ == "__main__":
    unittest.main()
