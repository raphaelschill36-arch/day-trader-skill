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




# ---------------------------------------------------------------- the sector ETF itself

ETF_EXITS = {"2R/20T": {"target_r": 2.0, "trail": False, "hold": 20}, "Nachziehstop/60T": {"target_r": None, "trail": True, "hold": 60}}


def etf_trade(b, s, spec):
    """Buy the ETF at the open after signal day s. Stop = 2 x the average daily move (never under 1 %), then either
    a 2R target and a time stop, or a trailing stop (highest close minus the stop distance) and a longer time stop.
    Stops and targets are checked on daily lows and highs, stop first; a gap fills at the open."""
    n = len(b["c"])
    if s + 2 >= n:
        return None
    fill = b["o"][s + 1]
    dist = max(fill * 2 * sectors.vol14(b["c"][:s + 1]) / 100.0, fill * 0.01)
    stop, top = fill - dist, fill
    target = fill + spec["target_r"] * dist if spec["target_r"] else None
    last = min(n - 1, s + 1 + spec["hold"])
    exit_px = why = None
    for i in range(s + 1, last + 1):
        o, h, l, c = b["o"][i], b["h"][i], b["l"][i], b["c"][i]
        if l <= stop:
            exit_px, why = (min(o, stop) if i > s + 1 else stop), "stop"
            break
        if target and h >= target:
            exit_px, why = (max(o, target) if i > s + 1 else target), "target"
            break
        top = max(top, c)
        if spec["trail"]:
            stop = max(stop, top - dist)
        if i == last:
            exit_px, why = c, "zeit"
    net = (exit_px - fill) / dist - COST * 2 * fill / dist
    return {"entry_i": s + 1, "exit_i": i, "days": i - s - 1, "R": net, "ret": exit_px / fill - 1 - 2 * COST, "why": why, "risk_pct": dist / fill}


def etf_signals(daily, hist):
    """{etf: {date_index: label}} for every bar, from the daily comeback history."""
    out = {}
    for etf, (dates, labels) in hist.items():
        b = daily.bars(etf)
        pos = {d: i for i, d in enumerate(b["dates"])}
        out[etf] = {pos[d]: lab for d, lab in zip(dates, labels) if d in pos}
    return out


def etf_trades_for(daily, sig, ok, exit_name):
    """Trades for every ETF day whose signal is in `ok` (None = every day: the baseline). One position per ETF."""
    spec = ETF_EXITS[exit_name]
    trades = []
    for etf, labs in sig.items():
        b = daily.bars(etf)
        busy = -1
        for s in sorted(labs):
            if s <= busy or (ok is not None and labs[s] not in ok):
                continue
            tr = etf_trade(b, s, spec)
            if tr:
                busy = tr["exit_i"]
                trades.append(dict(tr, etf=etf, date=b["dates"][s], year=b["dates"][s][:4], label=labs[s]))
    return trades


def etf_trades(daily, sig, mode, exit_name):
    """mode: 'wende' (Wende, Kandidat), 'alle' (also Beobachten), 'zufall' (every day: the baseline)."""
    ok = {"wende": ("Wende", "Kandidat"), "alle": ("Wende", "Kandidat", "Beobachten")}.get(mode)
    return etf_trades_for(daily, sig, ok, exit_name)


def portfolio(daily, trades, bench, risk_pct=0.01, max_pos=2):
    """Account curve: at most max_pos ETFs at a time, each risking risk_pct of the account at the stop distance.
    When more signals compete on a day the one listed first (earlier in the sorted order) is taken. Compared
    with SPY bought and held over the same days."""
    ev = sorted(trades, key=lambda t: (t["date"], t["etf"]))
    bpos = {d: i for i, d in enumerate(bench["dates"])}
    first = bpos[ev[0]["date"]] if ev else 0
    cal = bench["dates"][first:]
    eq, open_, k = 1.0, [], 0
    curve, in_mkt = [], 0
    series = {e: daily.bars(e) for e in {t["etf"] for t in trades}}
    for di, d in enumerate(cal):
        # closed trades book their result on the exit day
        for t in list(open_):
            if series[t["etf"]]["dates"][t["exit_i"]] <= d:
                eq *= 1 + risk_pct * t["R"] if t["risk_pct"] else 1
                open_.remove(t)
        while k < len(ev) and ev[k]["date"] <= d:
            t = ev[k]
            k += 1
            if len(open_) < max_pos and not any(o["etf"] == t["etf"] for o in open_) and \
                    series[t["etf"]]["dates"][t["entry_i"]] >= d:
                open_.append(t)
        in_mkt += 1 if open_ else 0
        curve.append(eq)
    years = len(cal) / 252.0
    peak, dd = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        dd = max(dd, 1 - v / peak)
    spy = bench["c"][first:]
    spy_peak, spy_dd = spy[0], 0.0
    for v in spy:
        spy_peak = max(spy_peak, v)
        spy_dd = max(spy_dd, 1 - v / spy_peak)
    return {"years": years, "cagr": curve[-1] ** (1 / years) - 1 if years > 0 else None, "max_dd": dd, "in_market": in_mkt / len(cal),
            "spy_cagr": (spy[-1] / spy[0]) ** (1 / years) - 1, "spy_max_dd": spy_dd, "end": curve[-1]}


def week_key(date):
    import datetime
    y, w, _ = datetime.date.fromisoformat(date).isocalendar()
    return (y, w)


def fast_quadrant(sec_final, spy_final, keys, cur_rs, n=10, m=5):
    """Same numbers as sectors.rrg on the cut-off history, without rebuilding the weekly series every day.
    sec_final / spy_final: {week: close of that week's last bar}; keys: the weeks up to and including today's
    (today's week is still open: its relative strength is cur_rs). Returns (ratio, momentum) or None."""
    rs = [sec_final[k] / spy_final[k] for k in keys[:-1]] + [cur_rs]
    if len(rs) < n + m:
        return None
    ratio = [100.0 * rs[i] / (sum(rs[i - n + 1:i + 1]) / n) for i in range(len(rs) - m, len(rs))]
    return ratio[-1], 100.0 * ratio[-1] / (sum(ratio) / m)


def sector_histories(daily):
    """Every bar from START on: ({etf: {bar: comeback label}}, {etf: {bar: trend signal}}, benchmark bars).
    Both use only the data up to that bar. The trend signal is sectors.etf_signal ('stark', 'mittel', 'keins')."""
    bench = daily.bars(sectors.BENCH)
    bpos = {d: i for i, d in enumerate(bench["dates"])}
    spy_final, spy_keys = {}, []
    for i, d in enumerate(bench["dates"]):
        spy_final[week_key(d)] = bench["c"][i]
    spy_cache = {}
    comeback_h, trend_h = {}, {}
    for etf, name in sectors.SECTORS:
        try:
            b = daily.bars(etf)
        except sectors.AppError:
            continue
        sec_final = {}
        for i, d in enumerate(b["dates"]):
            sec_final[week_key(d)] = b["c"][i]
        cl, tr = {}, {}
        for i in range(START, len(b["c"])):
            d = b["dates"][i]
            if d not in bpos:
                continue
            j = bpos[d]
            if j not in spy_cache:
                bp = prefix(bench, j + 1)
                spy_cache[j] = (bp, sectors.chart_state(bp))
            bp, spy0 = spy_cache[j]
            st = sectors.sector_row(etf, name, prefix(b, i + 1), bp, spy0, with_rrg=False)
            cl[i] = st["comeback"]["label"]
            keys = sorted(k for k in sec_final if k <= week_key(d) and k in spy_final)
            fq = fast_quadrant(sec_final, spy_final, keys, b["c"][i] / bench["c"][j]) if keys else None
            if fq:
                st["rrg"] = {"quadrant": sectors.quadrant(*fq)}
                tr[i] = sectors.etf_signal(st)["signal"]
        comeback_h[etf], trend_h[etf] = cl, tr
    return comeback_h, trend_h, bench


def trend_run(out_path, cache=None, progress=print):
    d = engine.Data(cache_dir=cache)
    daily = sectors.Daily(d, ttl=86400, pause=0.15, rng="10y")
    progress("histories (comeback and trend signal, every day, 10 years) ...")
    comeback_h, trend_h, bench = sector_histories(daily)
    res = {"from": bench["dates"][START], "to": bench["dates"][-1], "variants": {}, "signal_days": {}}
    all_days = sum(len(v) for v in trend_h.values())
    for lab in ("stark", "mittel", "keins"):
        res["signal_days"][lab] = sum(1 for v in trend_h.values() for x in v.values() if x == lab) / all_days
    for exit_name in ETF_EXITS:
        for name, ok in (("Trend stark", ("stark",)), ("Trend stark oder mittel", ("stark", "mittel")), ("Zufall", None)):
            tr = etf_trades_for(daily, trend_h, ok, exit_name)
            res["variants"]["%s | %s" % (name, exit_name)] = {
                "stats": stats(tr), "ret_avg": statistics.mean(t["ret"] for t in tr) if tr else None,
                "by_year": {y: stats([t for t in tr if t["year"] == y]) for y in sorted({t["year"] for t in tr})},
                "portfolio": portfolio(daily, tr, bench) if tr else None}
            progress("%s | %s: %d trades" % (name, exit_name, len(tr)))
    # the full trade plan of the page (staged exits, breakeven, half off at 2R, pace turns negative)
    for m in ("stark", "mittel"):
        r = sectors.rotation_backtest(daily, 50.0, 10000.0, min_signal=m)
        r.pop("trades", None)
        r.pop("equity", None)
        r.pop("dates", None)
        res["plan_" + m] = r
        progress("plan test %s: %d trades" % (m, r["summary"]["count"]))
    # forward excess return of an ETF after a trend signal
    bpos = {d_: i for i, d_ in enumerate(bench["dates"])}
    fwd = {}
    for h in (10, 20, 40, 60):
        g = {"stark": [], "mittel": [], "keins": []}
        for etf, sg in trend_h.items():
            b = daily.bars(etf)
            for i, lab in sg.items():
                j = bpos.get(b["dates"][i])
                if j is None or i + h >= len(b["c"]) or j + h >= len(bench["c"]):
                    continue
                g[lab].append((b["c"][i + h] / b["c"][i] - 1) - (bench["c"][j + h] / bench["c"][j] - 1))
        fwd[str(h)] = {k: {"n": len(v), "avg_excess": statistics.mean(v) if v else None,
                           "se": statistics.pstdev(v) / math.sqrt(len(v)) if len(v) > 1 else None,
                           "hit": sum(1 for x in v if x > 0) / len(v) if v else None} for k, v in g.items()}
    res["forward"] = fwd
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show_trend(r):
    show_etf(dict(r, forward=r["forward"]))
    print("Anteil der ETF-Tage:", {k: "%.0f%%" % (100 * v) for k, v in r["signal_days"].items()})
    for m in ("stark", "mittel"):
        s = r["plan_" + m]["summary"]
        print("Voller Plan, Signal %s: %d Trades, Trefferquote %.0f%%, Ø R %+.2f, Gewinn %+.0f$ auf 10.000$ (%+.1f%%), größter Rückgang %.0f$ | SPY halten %+.1f%%" % (
            m, s["count"], 100 * s["win_rate"], s["avg_R"], s["net"], 100 * s["return"], s["max_drawdown"], 100 * s["spy_return"]))


def etf_run(out_path, cache=None, progress=print):
    d = engine.Data(cache_dir=cache)
    daily = sectors.Daily(d, ttl=86400, pause=0.15, rng="10y")
    progress("sector label history (every day, 10 years) ...")
    hist, bench = sector_label_history(daily, step=1)
    sig = etf_signals(daily, hist)
    res = {"from": bench["dates"][START], "to": bench["dates"][-1], "variants": {}}
    for exit_name in ETF_EXITS:
        for mode in ("wende", "alle", "zufall"):
            tr = etf_trades(daily, sig, mode, exit_name)
            res["variants"]["%s | %s" % (mode, exit_name)] = {
                "stats": stats(tr), "ret_avg": statistics.mean(t["ret"] for t in tr) if tr else None,
                "by_year": {y: stats([t for t in tr if t["year"] == y]) for y in sorted({t["year"] for t in tr})},
                "portfolio": portfolio(daily, tr, bench) if tr else None}
            progress("%s | %s: %d trades" % (mode, exit_name, len(tr)))
    # forward excess return by label over several horizons
    res["forward"] = {str(h): forward_excess(daily, hist, bench, h) for h in (10, 20, 40, 60)}
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show_etf(r):
    f = lambda s: "n=%d" % s["n"] if s["n"] == 0 else "n=%4d  Treffer %2.0f%%  Ø R %+.3f (±%.3f)  Median R %+.2f  PF %s  Stop %2.0f%%  Ø Tage %4.1f" % (
        s["n"], 100 * s["win"], s["avg_R"], 1.96 * s["se"], s["median_R"], "%.2f" % s["pf"] if s["pf"] else "-", 100 * s["stops"], s["days"])
    print("Zeitraum", r["from"], "bis", r["to"])
    for k, v in r["variants"].items():
        print("%-26s" % k, f(v["stats"]), "| Ø Rendite/Trade %+.2f%%" % (100 * v["ret_avg"]) if v["ret_avg"] is not None else "")
        p = v["portfolio"]
        if p:
            print("%-26s   Konto: %+.1f%% pro Jahr, größter Rückgang %.0f%%, investiert %.0f%% der Zeit | SPY halten: %+.1f%% pro Jahr, größter Rückgang %.0f%%" % (
                "", 100 * p["cagr"], 100 * p["max_dd"], 100 * p["in_market"], 100 * p["spy_cagr"], 100 * p["spy_max_dd"]))
    for k in r["variants"]:
        v = r["variants"][k]["by_year"]
        print(k, " | ".join("%s %+.2f (n=%d)" % (y, s["avg_R"], s["n"]) for y, s in v.items()))
    for h, g in r["forward"].items():
        print("Vorwärts %s Tage:" % h, "  ".join("%s n=%d Ø Mehrrendite %+.2f%% (±%.2f) Treffer %.0f%%" % (kk, vv["n"], 100 * vv["avg_excess"], 196 * (vv["se"] or 0), 100 * vv["hit"]) for kk, vv in g.items() if vv["n"]))


# ---------------------------------------------------------------- slow sector momentum against SPY buy and hold

def month_ends(dates):
    """Index of the last trading day of every month."""
    out = []
    for i in range(len(dates) - 1):
        if dates[i][:7] != dates[i + 1][:7]:
            out.append(i)
    return out


def momentum_months(series, cal, lookback, skip, n_top, cost=COST):
    """Monthly returns of 'hold the n_top sectors with the best past return'.
    series: {etf: {date: adjusted close}} (dividends included); cal: the common trading calendar (SPY's).
    On each month's last trading day the sectors are ranked on the return of the last `lookback` months
    (skipping the most recent `skip` months when skip > 0); the equal-weight basket is bought at the NEXT day's
    close and held to the next month's equivalent close. Costs: `cost` per unit of weight traded.
    Returns [(date of the month-end, return of the month)] and the sector lists."""
    ends = month_ends(cal)
    out, picks, prev = [], [], {}
    lb, sk = lookback * 21, skip * 21
    for a, b in zip(ends, ends[1:]):
        if a - lb < 0 or b + 1 >= len(cal):
            continue
        ranked = []
        for etf, px in series.items():
            now, then = px.get(cal[a - sk]), px.get(cal[a - lb])
            if now and then:
                ranked.append((now / then - 1, etf))
        if len(ranked) < n_top + 2:
            continue
        top = [e for _, e in sorted(ranked, reverse=True)[:n_top]]
        w = {e: 1.0 / len(top) for e in top}
        gross = 0.0
        for e, we in w.items():
            gross += we * (series[e][cal[b + 1]] / series[e][cal[a + 1]] - 1)
        turnover = sum(abs(w.get(e, 0) - prev.get(e, 0)) for e in set(w) | set(prev))
        out.append((cal[b], gross - cost * turnover))
        picks.append((cal[a], top))
        prev = w
    return out, picks


def benchmark_months(series, cal, equal_weight=False, cost=COST):
    ends = month_ends(cal)
    out, prev = [], {}
    for a, b in zip(ends, ends[1:]):
        if b + 1 >= len(cal):
            continue
        names = [e for e in series if series[e].get(cal[a + 1]) and series[e].get(cal[b + 1])] if equal_weight else ["SPY"]
        names = names or ["SPY"]
        w = {e: 1.0 / len(names) for e in names}
        gross = sum(we * (series[e][cal[b + 1]] / series[e][cal[a + 1]] - 1) for e, we in w.items())
        turnover = sum(abs(w.get(e, 0) - prev.get(e, 0)) for e in set(w) | set(prev)) if equal_weight else 0.0
        out.append((cal[b], gross - cost * turnover))
        prev = w
    return out


def curve_stats(months):
    r = [x for _, x in months]
    if len(r) < 12:
        return None
    eq, curve = 1.0, []
    for x in r:
        eq *= 1 + x
        curve.append(eq)
    years = len(r) / 12.0
    peak, dd = 1.0, 0.0
    for v in curve:
        peak = max(peak, v)
        dd = max(dd, 1 - v / peak)
    sd = statistics.pstdev(r)
    by_year = {}
    for d, x in months:
        by_year[d[:4]] = by_year.get(d[:4], 1.0) * (1 + x)
    return {"months": len(r), "cagr": curve[-1] ** (1 / years) - 1, "vol": sd * math.sqrt(12), "sharpe": statistics.mean(r) / sd * math.sqrt(12) if sd else None,
            "max_dd": dd, "total": curve[-1] - 1, "by_year": {y: v - 1 for y, v in by_year.items()}}


def active_stats(months, bench):
    """Monthly return minus the benchmark's, over the months both have."""
    bm = dict(bench)
    ex = [x - bm[d] for d, x in months if d in bm]
    if len(ex) < 12:
        return None
    sd = statistics.pstdev(ex)
    return {"n": len(ex), "avg_month": statistics.mean(ex), "ann": statistics.mean(ex) * 12, "t": statistics.mean(ex) / (sd / math.sqrt(len(ex))) if sd else None,
            "beat": sum(1 for x in ex if x > 0) / len(ex)}


def momentum_run(out_path, cache=None, progress=print):
    d = engine.Data(cache_dir=cache)
    daily = sectors.Daily(d, ttl=86400, pause=0.15, rng="10y")
    spy = daily.bars("SPY")
    cal = spy["dates"]
    series = {"SPY": dict(zip(spy["dates"], spy["adj"]))}
    sec = {}
    for etf, _ in sectors.SECTORS:
        b = daily.bars(etf)
        sec[etf] = dict(zip(b["dates"], b["adj"]))
    series.update(sec)
    only_sec = dict(sec)
    res = {"calendar": [cal[0], cal[-1]], "variants": {}}
    spy_m = benchmark_months(series, cal)
    ew_m = benchmark_months(only_sec, cal, equal_weight=True)
    res["SPY halten"] = curve_stats(spy_m)
    res["Alle 11 Sektoren gleich gewichtet"] = curve_stats(ew_m)
    first_signal = {}
    for lb, sk, name in ((3, 0, "3 Monate"), (6, 0, "6 Monate"), (12, 0, "12 Monate"), (12, 1, "12 Monate ohne letzten")):
        for n in (1, 2, 3, 4, 5):
            months, picks = momentum_months(only_sec, cal, lb, sk, n)
            key = "%s | Top %d" % (name, n)
            common = [(dd, x) for dd, x in months if dd >= months[0][0]]
            spy_c = [(dd, x) for dd, x in spy_m if dd >= months[0][0]]
            res["variants"][key] = {"stats": curve_stats(months), "vs_spy": active_stats(months, spy_m), "vs_ew": active_stats(months, ew_m),
                                    "spy_same_period": curve_stats(spy_c), "from": months[0][0],
                                    "last_picks": picks[-1][1], "halves": {
                                        "erste Hälfte": [curve_stats(months[:len(months) // 2]), curve_stats(spy_c[:len(months) // 2])],
                                        "zweite Hälfte": [curve_stats(months[len(months) // 2:]), curve_stats(spy_c[len(months) // 2:])]}}
            progress(key)
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show_momentum(r):
    p = lambda s: "%+5.1f%%/J  Schwankung %4.1f%%  Sharpe %4.2f  größter Rückgang %3.0f%%  gesamt %+5.0f%%" % (
        100 * s["cagr"], 100 * s["vol"], s["sharpe"], 100 * s["max_dd"], 100 * s["total"])
    print("Kalender", r["calendar"])
    print("%-34s" % "SPY halten", p(r["SPY halten"]))
    print("%-34s" % "11 Sektoren gleich gewichtet", p(r["Alle 11 Sektoren gleich gewichtet"]))
    for k, v in r["variants"].items():
        s, a, e = v["stats"], v["vs_spy"], v["vs_ew"]
        print("%-34s" % k, p(s), "| gg. SPY %+.1f%%/J (t=%.1f, schlägt SPY in %.0f%% der Monate)" % (100 * a["ann"], a["t"], 100 * a["beat"]), "| gg. 11 gleich gew. %+.1f%%/J (t=%.1f)" % (100 * e["ann"], e["t"]), "| ab", v["from"])
    k = "6 Monate | Top 3"
    for h, (m, sp) in r["variants"][k]["halves"].items():
        print("Hälften", k, h, "Momentum %+.1f%%/J | SPY %+.1f%%/J" % (100 * m["cagr"], 100 * sp["cagr"]))
    for k in ("6 Monate | Top 3", "12 Monate | Top 3"):
        print("Kalenderjahre", k, " ".join("%s %+.0f%%" % (y, 100 * x) for y, x in r["variants"][k]["stats"]["by_year"].items()))
    print("Kalenderjahre SPY ", " ".join("%s %+.0f%%" % (y, 100 * x) for y, x in r["SPY halten"]["by_year"].items()))


# ---------------------------------------------------------------- "make 10 to 20 percent, then get out"

TARGETS, STOPS, HOLD_MAX = (0.10, 0.15, 0.20), (0.05, 0.08, 0.12), 120


def pct_trade(b, s, target, stop, hold=HOLD_MAX):
    """Buy at the open after signal bar s. Sell at +target (limit), at -stop (stop, filled at the open on a gap),
    or at the close after `hold` bars. The stop wins when one bar touches both. Costs: COST per side."""
    n = len(b["c"])
    if s + 2 >= n:
        return None
    fill = b["o"][s + 1]
    tp, sl = fill * (1 + target), fill * (1 - stop)
    last = min(n - 1, s + 1 + hold)
    for i in range(s + 1, last + 1):
        o, h, l, c = b["o"][i], b["h"][i], b["l"][i], b["c"][i]
        if l <= sl:
            px, why = (min(o, sl) if i > s + 1 else sl), "stop"
            break
        if h >= tp:
            px, why = (max(o, tp) if i > s + 1 else tp), "target"
            break
        if i == last:
            px, why = c, "zeit"
    return {"exit_i": i, "days": i - s - 1, "ret": px / fill - 1 - 2 * COST, "why": why}


def target_stats(trades, target, stop):
    n = len(trades)
    if not n:
        return {"n": 0}
    hit = [t for t in trades if t["why"] == "target"]
    p = len(hit) / n
    be = stop / (target + stop)
    rets = [t["ret"] for t in trades]
    return {"n": n, "p_target": p, "p_stop": sum(1 for t in trades if t["why"] == "stop") / n, "p_time": sum(1 for t in trades if t["why"] == "zeit") / n,
            "days_target": statistics.mean(t["days"] for t in hit) if hit else None, "avg_ret": statistics.mean(rets), "median_ret": statistics.median(rets),
            "break_even": be, "edge": p - be, "se": math.sqrt(p * (1 - p) / n)}


def run_signals(b, signal_days, target, stop):
    """One position at a time per signal list: skip signals while the last trade is still open."""
    out, busy = [], -1
    for s in signal_days:
        if s <= busy:
            continue
        tr = pct_trade(b, s, target, stop)
        if tr:
            busy = tr["exit_i"]
            out.append(tr)
    return out


def stock_signal_days(b, e200, rsi_arr):
    """Signal bars per variant for one stock (no overlap handling yet). 'muster' is the long setup of the page with
    its pattern completed on that bar; 'zone_gruen' any green candle in the 200 zone; 'zone' any bar in the zone;
    'zufall' every bar."""
    c = b["c"]
    days = {"muster": [], "zone_gruen": [], "zone": [], "zufall": []}
    for s in range(START, len(c) - 2):
        days["zufall"].append(s)
        e = e200[s]
        if not e or not -0.12 <= c[s] / e - 1 <= 0.03:
            continue
        days["zone"].append(s)
        if c[s] > b["o"][s]:
            days["zone_gruen"].append(s)
        st, _ = sectors.long_setup(b, e, end=s, rsi_arr=rsi_arr, quick=True)
        if st and max(x["age"] for x in st["patterns"]) == 0:
            days["muster"].append(s)
    return days


def target_run(out_path, cache=None, progress=print):
    d = engine.Data(cache_dir=cache)
    stocks = sectors.Daily(d, ttl=86400, pause=0.15, rng="5y")
    res = {"targets": TARGETS, "stops": STOPS, "hold": HOLD_MAX, "stocks": {}, "etf": {}}
    per_stock = []
    for etf, _ in sectors.SECTORS:
        for x in sectors.load_holdings(d, etf)["holdings"][:40]:
            try:
                b = stocks.bars(x["ticker"])
            except sectors.AppError:
                continue
            if len(b["c"]) < START + 40:
                continue
            e200 = sectors.ema_series(b["c"], 200)
            per_stock.append((b, stock_signal_days(b, e200, sectors.rsi_series(b["c"]))))
        progress("%s signals collected (%d stocks)" % (etf, len(per_stock)))
    for var in ("muster", "zone_gruen", "zone", "zufall"):
        for tg in TARGETS:
            for sp in STOPS:
                tr = [t for b, sd in per_stock for t in run_signals(b, sd[var], tg, sp)]
                res["stocks"]["%s|%d|%d" % (var, round(tg * 100), round(sp * 100))] = target_stats(tr, tg, sp)
        progress("stocks %s done" % var)
    # ETFs
    etfs = sectors.Daily(d, ttl=86400, pause=0.15, rng="10y")
    comeback_h, trend_h, bench = sector_histories(etfs)
    sets = {"zufall": None, "wende": ("Wende", "Kandidat"), "trend": ("stark",)}
    for var, ok in sets.items():
        hist = comeback_h if var == "wende" else trend_h
        for tg in TARGETS:
            for sp in STOPS:
                tr = []
                for etf, labs in hist.items():
                    b = etfs.bars(etf)
                    days = [i for i in sorted(labs) if ok is None or labs[i] in ok]
                    tr += run_signals(b, days, tg, sp)
                res["etf"]["%s|%d|%d" % (var, round(tg * 100), round(sp * 100))] = target_stats(tr, tg, sp)
        progress("etf %s done" % var)
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show_target(r):
    def line(k, v):
        if not v["n"]:
            return "%-18s n=0" % k
        return "%-18s n=%5d  Ziel erreicht %4.1f%% (nötig %4.1f%%, Abstand %+5.1f%% ±%.1f)  Stop %4.1f%%  Zeit %4.1f%%  Ø Tage bis Ziel %s  Ø Ergebnis %+5.2f%% pro Trade" % (
            k, v["n"], 100 * v["p_target"], 100 * v["break_even"], 100 * v["edge"], 196 * v["se"], 100 * v["p_stop"], 100 * v["p_time"],
            "%.0f" % v["days_target"] if v["days_target"] else "-", 100 * v["avg_ret"])
    for part, name in (("stocks", "AKTIEN"), ("etf", "SEKTOR-ETFs")):
        print("====", name)
        for tg in (10, 15, 20):
            for sp in (5, 8, 12):
                print("-- Ziel +%d%%, Stop -%d%%" % (tg, sp))
                for k, v in r[part].items():
                    var, a, b_ = k.split("|")
                    if int(a) == tg and int(b_) == sp:
                        print("  ", line(var, v))


def odds_table(res):
    """The measured outcome odds for the page's calculator, from a result of target_run.
    Per source and (target, stop): chance of the target, of the stop, of neither, the average result of the
    trades that ran out of time (solved from the measured average), and the days to the target."""
    out = {"meta": {"from": "2022-12", "note": "Gemessen auf Tageskerzen, Einstieg am nächsten Morgen, Verkauf bei Ziel oder Stop oder nach 120 Handelstagen, "
                    "Kosten 5 Basispunkte je Seite. Aktien: die heutigen 40 größten Werte je Sektor-ETF in einem Bullenmarkt (Überlebens-Verzerrung): "
                    "die Quoten sind eher zu gut als zu schlecht."}}
    for src, part, var in (("stocks_zufall", "stocks", "zufall"), ("stocks_muster", "stocks", "muster"), ("etf_zufall", "etf", "zufall")):
        tab = {}
        for key, s in res[part].items():
            v, tg, sp = key.split("|")
            if v != var or not s.get("n"):
                continue
            t, st_ = int(tg) / 100.0, int(sp) / 100.0
            time_ret = (s["avg_ret"] - s["p_target"] * (t - 2 * COST) - s["p_stop"] * (-st_ - 2 * COST)) / s["p_time"] if s["p_time"] else 0.0
            tab["%s|%s" % (tg, sp)] = {"p_target": s["p_target"], "p_stop": s["p_stop"], "p_time": s["p_time"], "time_ret": time_ret,
                                       "days_target": s["days_target"], "n": s["n"]}
        out[src] = tab
    return out


# ---------------------------------------------------------------- the two-step idea: sector turns up, then double bottom / hammer / RSI at the 200

def turning_days(sec, spy):
    """{date: True/False}: has the sector's first momentum turned up on that day (sectors.momentum_turn rules)?
    Uses only the bars up to each day."""
    c = sec["c"]
    e9 = sectors.ema_series(c, 9)
    spos = {d: i for i, d in enumerate(spy["dates"])}
    out = {}
    for i in range(START, len(c)):
        j = spos.get(sec["dates"][i])
        if j is None or j < 5 or e9[i] is None or e9[i - 3] is None:
            continue
        rs_now, rs_then = c[i] / spy["c"][j], c[i - 5] / spy["c"][j - 5]
        out[sec["dates"][i]] = bool(c[i] > e9[i] and e9[i] > e9[i - 3] and c[i] / c[i - 5] - 1 > 0 and rs_now / rs_then - 1 > 0)
    return out


def user_signal_days(b, e200, rsi_arr):
    """Signal bars per group for one stock: the user's setup components that completed on that bar, and the
    baseline 'any bar at the 200'. Groups: alle, doppelter_boden, hammer, rsi (above 20 or 30), rsi20, zone."""
    c = b["c"]
    days = {k: [] for k in ("alle", "doppelter_boden", "hammer", "rsi", "rsi20", "zone")}
    for s in range(START, len(c) - 2):
        e = e200[s]
        if not e or not sectors.USER_ZONE[0] <= c[s] / e - 1 <= sectors.USER_ZONE[1]:
            continue
        days["zone"].append(s)
        st, _ = sectors.user_setup(b, e, end=s, rsi_arr=rsi_arr)
        if not st:
            continue
        names = {x["name"] for x in st["patterns"] if x["age"] == 0}
        if not names:
            continue
        days["alle"].append(s)
        if "double_bottom" in names:
            days["doppelter_boden"].append(s)
        if "hammer" in names:
            days["hammer"].append(s)
        if names & {"rsi20", "rsi30"}:
            days["rsi"].append(s)
        if "rsi20" in names:
            days["rsi20"].append(s)
    return days


def user_run(out_path, cache=None, progress=print):
    d = engine.Data(cache_dir=cache)
    daily = sectors.Daily(d, ttl=86400, pause=0.15, rng="5y")
    spy = daily.bars("SPY")
    turn = {etf: turning_days(daily.bars(etf), spy) for etf, _ in sectors.SECTORS}
    progress("sector turn days: %s" % {e: "%.0f%%" % (100 * sum(v.values()) / max(1, len(v))) for e, v in turn.items()})
    per = []
    for etf, _ in sectors.SECTORS:
        for x in sectors.load_holdings(d, etf)["holdings"][:40]:
            try:
                b = daily.bars(x["ticker"])
            except sectors.AppError:
                continue
            if len(b["c"]) < START + 60:
                continue
            e200 = sectors.ema_series(b["c"], 200)
            per.append((etf, b, user_signal_days(b, e200, sectors.rsi_series(b["c"]))))
        progress("%s collected (%d stocks)" % (etf, len(per)))
    gates = {"alle Sektoren": None, "Sektor dreht hoch": True, "Sektor dreht nicht": False}
    res = {"stocks": len(per), "results": {}}
    for tg, sp in ((0.10, 0.08), (0.15, 0.08), (0.20, 0.08)):
        for grp in ("alle", "doppelter_boden", "hammer", "rsi", "rsi20", "zone"):
            for gname, gv in gates.items():
                tr = []
                for etf, b, sd in per:
                    days = [s for s in sd[grp] if gv is None or turn[etf].get(b["dates"][s], False) == gv]
                    tr += run_signals(b, days, tg, sp)
                res["results"]["%s|%s|%d|%d" % (grp, gname, round(tg * 100), round(sp * 100))] = target_stats(tr, tg, sp)
        progress("target %d%% done" % round(tg * 100))
    json.dump(res, open(out_path, "w"), indent=1)
    return res


def show_user(r):
    print("Aktien:", r["stocks"])
    for tg in (10, 15, 20):
        print("==== Ziel +%d %%, Stop -8 %%" % tg)
        for grp in ("alle", "doppelter_boden", "hammer", "rsi", "rsi20", "zone"):
            for gname in ("alle Sektoren", "Sektor dreht hoch", "Sektor dreht nicht"):
                v = r["results"]["%s|%s|%d|8" % (grp, gname, tg)]
                if not v["n"]:
                    print("  %-16s %-20s n=0" % (grp, gname))
                    continue
                print("  %-16s %-20s n=%5d  Ziel %4.1f%% (nötig %4.1f%%, Abstand %+5.1f ±%.1f)  Stop %4.1f%%  Ø Ergebnis %+5.2f%%" % (
                    grp, gname, v["n"], 100 * v["p_target"], 100 * v["break_even"], 100 * v["edge"], 196 * v["se"], 100 * v["p_stop"], 100 * v["avg_ret"]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: research.py [etf] OUT_JSON [CACHE_DIR]")
    args = sys.argv[1:]
    if args[0] == "user":
        show_user(user_run(args[1], args[2] if len(args) > 2 else None, progress=lambda m: print(m, flush=True)))
    elif args[0] == "odds":
        json.dump(odds_table(json.load(open(args[1]))), open(args[2], "w"), indent=1)
    elif args[0] == "target":
        show_target(target_run(args[1], args[2] if len(args) > 2 else None, progress=lambda m: print(m, flush=True)))
    elif args[0] == "momentum":
        show_momentum(momentum_run(args[1], args[2] if len(args) > 2 else None, progress=lambda m: print(m, flush=True)))
    elif args[0] == "trend":
        show_trend(trend_run(args[1], args[2] if len(args) > 2 else None, progress=lambda m: print(m, flush=True)))
    elif args[0] == "etf":
        show_etf(etf_run(args[1], args[2] if len(args) > 2 else None, progress=lambda m: print(m, flush=True)))
    else:
        show(run(args[0], args[1] if len(args) > 1 else None, progress=lambda m: print(m, flush=True)))
