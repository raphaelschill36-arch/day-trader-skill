#!/usr/bin/env python3
"""Does the idea work? A backtest of the Gezeiten rules on years of daily candles. Standard library only.

    python3 trader-app/research.py OUT_JSON [CACHE_DIR]

Two tests, both using only the data up to each day:
  1. Stocks: a long candidate at/under the 200 EMA with a bullish reversal candle (sectors.long_setup),
     traded with a buy stop, the pattern's stop, a 2R target and a 15-day time stop. Compared with the same
     trade on any green candle in the same zone (no pattern), and split by pattern and by whether the stock's
     sector was turning at the time (sectors.comeback).
  2. Sectors: what the sector ETFs did against SPY over the next 20 trading days after the comeback rule
     called them 'turning', compared with all other days.

Known flaws, printed with the result: the stocks are today's 40 biggest holdings of each sector ETF
(survivorship: companies that did well got big, companies that failed are missing), trades of different
stocks overlap in time (so the sample is smaller than the trade count suggests), stops and targets are
checked on daily highs and lows with the stop first when both are touched, costs are 5 bp each side.
"""

import bisect
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402
import sectors  # noqa: E402

START = 250          # bars needed before the first signal (200 EMA, ATR, RSI)
ENTRY_DAYS = 3       # a buy stop is good for this many days after the signal
HOLD_DAYS = 15       # time stop after the fill
COST = 0.0005        # 5 bp per side


def prefix(b, n):
    return {k: b[k][:n] for k in ("dates", "o", "h", "l", "c", "v")}


# ---------------------------------------------------------------- one trade

def simulate(b, s, plan, target_r=2.0):
    """The buy stop `plan` set after bar s. Returns the trade dict, or None when it never triggered."""
    entry, stop = plan["entry"], plan["stop"]
    risk = entry - stop
    n = len(b["c"])
    fill_i = fill = None
    for i in range(s + 1, min(n, s + 1 + ENTRY_DAYS)):
        if b["h"][i] >= entry:
            fill_i, fill = i, max(b["o"][i], entry)          # a gap over the entry fills at the open
            break
    if fill_i is None:
        return None
    target = entry + target_r * risk
    exit_px, why, last = None, None, min(n - 1, fill_i + HOLD_DAYS)
    for i in range(fill_i, last + 1):
        o, h, l, c = b["o"][i], b["h"][i], b["l"][i], b["c"][i]
        if i == fill_i and o > entry:
            pass                                              # filled at the open, the day goes on from the open
        if l <= stop:
            exit_px, why = (min(o, stop) if i > fill_i else stop), "stop"      # stop first when both are touched
            break
        if h >= target:
            exit_px, why = max(o, target) if i > fill_i else target, "target"
            break
        if i == last:
            exit_px, why = c, "zeit"
    gross = (exit_px - fill) / risk
    net = gross - COST * 2 * fill / risk
    return {"fill_i": fill_i, "exit_i": i, "days": i - fill_i, "R": net, "why": why}


# ---------------------------------------------------------------- stocks

def stock_trades(b, etf, label_at, variants=("muster", "gruen")):
    """All trades of one stock for the pattern rule and for the 'any green candle in the zone' comparison.
    A stock holds one position at a time per variant: signals are skipped while a trade is pending or open."""
    c = b["c"]
    if len(c) < START + 40:
        return []
    e200 = sectors.ema_series(c, 200)
    rsi_arr = sectors.rsi_series(c)
    out = []
    busy = {v: -1 for v in variants}
    for s in range(START, len(c) - 2):
        e = e200[s]
        if not e:
            continue
        dist = c[s] / e - 1
        if not -0.12 <= dist <= 0.03:
            continue
        a = sectors.atr(b, 14, s)
        lab = label_at(etf, b["dates"][s])
        cands = []
        if "muster" in variants and s > busy["muster"]:
            st, _ = sectors.long_setup(b, e, end=s, rsi_arr=rsi_arr, quick=True)
            if st and min(x["age"] for x in st["patterns"]) == 0 and max(x["age"] for x in st["patterns"]) == 0:
                best = max(st["patterns"], key=lambda x: {"morning_star": 3, "marubozu": 3, "hammer": 2, "inside_bar": 1}[x["name"]])
                cands.append(("muster", st["plan"], best["name"], st["score"]))
        if "gruen" in variants and s > busy["gruen"] and c[s] > b["o"][s]:
            hi, lo = b["h"][s], b["l"][s]
            plan = {"entry": round(hi + 0.01, 2), "stop": round(lo - 0.1 * a, 2)}
            if plan["entry"] > plan["stop"]:
                cands.append(("gruen", plan, "gruene Kerze", 0))
        for var, plan, pname, score in cands:
            tr = simulate(b, s, plan)
            busy[var] = (tr["exit_i"] if tr else s + ENTRY_DAYS)
            if tr:
                out.append(dict(tr, variant=var, pattern=pname, score=score, etf=etf, date=b["dates"][s],
                                year=b["dates"][s][:4], sector=lab))
    return out


def stats(trades):
    if not trades:
        return {"n": 0}
    R = [t["R"] for t in trades]
    wins, loss = [r for r in R if r > 0], [r for r in R if r <= 0]
    sd = statistics.pstdev(R) if len(R) > 1 else 0.0
    return {"n": len(R), "win": len(wins) / len(R), "avg_R": statistics.mean(R), "median_R": statistics.median(R),
            "pf": (sum(wins) / -sum(loss)) if loss and sum(loss) < 0 else None,
            "se": sd / math.sqrt(len(R)), "days": statistics.mean(t["days"] for t in trades),
            "stops": sum(1 for t in trades if t["why"] == "stop") / len(R),
            "targets": sum(1 for t in trades if t["why"] == "target") / len(R)}


# ---------------------------------------------------------------- sectors

def sector_label_history(daily, step=3):
    """{etf: ([dates], [labels])}: the comeback label every `step` bars, computed from the data up to that day."""
    bench = daily.bars(sectors.BENCH)
    bpos = {d: i for i, d in enumerate(bench["dates"])}
    spy_cache = {}
    hist = {}
    for etf, name in sectors.SECTORS:
        try:
            b = daily.bars(etf)
        except sectors.AppError:
            continue
        dates, labels = [], []
        for i in range(START, len(b["c"]), step):
            d = b["dates"][i]
            if d not in bpos:
                continue
            j = bpos[d]
            if j not in spy_cache:
                spy_cache[j] = (prefix(bench, j + 1), sectors.chart_state(prefix(bench, j + 1)))
            bp, spy0 = spy_cache[j]
            st = sectors.sector_row(etf, name, prefix(b, i + 1), bp, spy0, with_rrg=False)
            dates.append(d)
            labels.append(st["comeback"]["label"])
        hist[etf] = (dates, labels)
    return hist, bench


def forward_excess(daily, hist, bench, horizon=20):
    """Average return of a sector ETF minus SPY over the next `horizon` bars, by comeback label on the signal day."""
    bpos = {d: i for i, d in enumerate(bench["dates"])}
    groups = {"dreht": [], "keine": []}
    for etf, (dates, labels) in hist.items():
        b = daily.bars(etf)
        pos = {d: i for i, d in enumerate(b["dates"])}
        for d, lab in zip(dates, labels):
            i, j = pos[d], bpos[d]
            if i + horizon >= len(b["c"]) or j + horizon >= len(bench["c"]):
                continue
            ex = (b["c"][i + horizon] / b["c"][i] - 1) - (bench["c"][j + horizon] / bench["c"][j] - 1)
            groups["dreht" if lab in ("Wende", "Kandidat", "Beobachten") else "keine"].append(ex)
    res = {}
    for k, v in groups.items():
        res[k] = {"n": len(v), "avg_excess": statistics.mean(v) if v else None,
                  "se": statistics.pstdev(v) / math.sqrt(len(v)) if len(v) > 1 else None,
                  "hit": sum(1 for x in v if x > 0) / len(v) if v else None}
    return res


# ---------------------------------------------------------------- run

def run(out_path, cache=None, universe=40, progress=print):
    d = engine.Data(cache_dir=cache)
    daily = sectors.Daily(d, ttl=86400, pause=0.15, rng="5y")
    progress("sector label history ...")
    hist, bench = sector_label_history(daily)
    fwd = forward_excess(daily, hist, bench)

    def label_at(etf, date):
        ds, ls = hist.get(etf, ([], []))
        k = bisect.bisect_right(ds, date) - 1
        return ls[k] if k >= 0 else "keine"

    trades, errors, scanned = [], [], 0
    for etf, _ in sectors.SECTORS:
        h = sectors.load_holdings(d, etf)["holdings"][:universe]
        for x in h:
            try:
                b = daily.bars(x["ticker"])
            except sectors.AppError as e:
                errors.append(x["ticker"])
                continue
            scanned += 1
            for t in stock_trades(b, etf, label_at):
                t["ticker"] = x["ticker"]
                trades.append(t)
        progress("%s done, %d stocks, %d trades so far" % (etf, scanned, len(trades)))
    dreht = ("Wende", "Kandidat", "Beobachten")
    pat = [t for t in trades if t["variant"] == "muster"]
    grn = [t for t in trades if t["variant"] == "gruen"]
    res = {
        "stocks_scanned": scanned, "errors": errors, "from": bench["dates"][START], "to": bench["dates"][-1],
        "muster": stats(pat), "gruen": stats(grn),
        "by_pattern": {p: stats([t for t in pat if t["pattern"] == p]) for p in sorted({t["pattern"] for t in pat})},
        "muster_sector_dreht": stats([t for t in pat if t["sector"] in dreht]),
        "muster_sector_sonst": stats([t for t in pat if t["sector"] not in dreht]),
        "gruen_sector_dreht": stats([t for t in grn if t["sector"] in dreht]),
        "by_year": {y: {"muster": stats([t for t in pat if t["year"] == y]), "gruen": stats([t for t in grn if t["year"] == y])}
                    for y in sorted({t["year"] for t in trades})},
        "score_hoch": stats([t for t in pat if t["score"] >= 4]), "score_tief": stats([t for t in pat if t["score"] < 4]),
        "sector_forward_20d": fwd,
        "flaws": ["Überlebens-Verzerrung: es sind die heutigen 40 größten Werte je Sektor-ETF.",
                  "Trades verschiedener Aktien überlappen zeitlich, die echte Stichprobe ist kleiner als die Trade-Zahl.",
                  "Stops und Ziele nur auf Tageshoch und Tagestief geprüft, Stop zuerst wenn beide berührt werden.",
                  "Kosten 5 Basispunkte je Seite, keine Steuern, keine Leerverkaufs- oder Liquiditätsgrenzen."],
    }
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show(r):
    f = lambda s: "n=%d" % s["n"] if s["n"] == 0 else "n=%d  Trefferquote %.0f%%  Ø R %+.3f (±%.3f)  Median R %+.2f  PF %s  Stop %.0f%%  Ziel %.0f%%  Ø Tage %.1f" % (
        s["n"], 100 * s["win"], s["avg_R"], 1.96 * s["se"], s["median_R"], "%.2f" % s["pf"] if s["pf"] else "-", 100 * s["stops"], 100 * s["targets"], s["days"])
    print("Zeitraum", r["from"], "bis", r["to"], "| Aktien:", r["stocks_scanned"])
    print("MUSTER (Kerze am 200er)  ", f(r["muster"]))
    print("VERGLEICH (irgendeine grüne Kerze in der Zone)", f(r["gruen"]))
    for k, v in r["by_pattern"].items():
        print("  Muster %-14s" % k, f(v))
    print("Muster + Sektor dreht    ", f(r["muster_sector_dreht"]))
    print("Muster, Sektor sonst     ", f(r["muster_sector_sonst"]))
    print("Grün + Sektor dreht      ", f(r["gruen_sector_dreht"]))
    print("Punkte >= 4              ", f(r["score_hoch"]))
    print("Punkte < 4               ", f(r["score_tief"]))
    for y, v in r["by_year"].items():
        print("  Jahr", y, "Muster", f(v["muster"])[:60], "| grün", f(v["gruen"])[:60])
    for k, v in r["sector_forward_20d"].items():
        if v["n"]:
            print("Sektor %-6s n=%d  Ø Mehrrendite gegen SPY nach 20 Tagen %+.2f%% (±%.2f)  Trefferquote %.0f%%" % (k, v["n"], 100 * v["avg_excess"], 196 * v["se"], 100 * v["hit"]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: research.py OUT_JSON [CACHE_DIR]")
    show(run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, progress=lambda m: print(m, flush=True)))
